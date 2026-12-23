import json
from datetime import UTC, datetime

import pytest
from conftest import FakeEmbedder

from policyqa.access import (
    ROLE_AUDIENCES,
    User,
    hash_token,
    main,
    new_token,
    parse_access_tokens,
    user_for_header,
)
from policyqa.ingest.chunk import Chunk
from policyqa.ingest.fetch import AUDIENCES, ManifestEntry
from policyqa.ingest.load import load_document
from policyqa.retrieval.retrieve import MODES, RetrievalDeps, retrieve

TOKEN = new_token()
DIGEST = hash_token(TOKEN)
USERS = {DIGEST: User("amira", "front_desk")}


def raw(entries: dict) -> str:
    return json.dumps(entries)


def test_roles_are_exactly_these() -> None:
    assert ROLE_AUDIENCES == {
        "front_desk": ("all",),
        "clinical": ("all", "clinical"),
        "manager": ("all", "clinical", "management"),
    }


def test_every_role_audience_is_one_the_manifest_allows() -> None:
    assert {a for audiences in ROLE_AUDIENCES.values() for a in audiences} <= set(AUDIENCES)


def test_a_user_reads_the_audiences_of_its_role() -> None:
    assert User("x", "clinical").audiences == ("all", "clinical")


def test_hash_token_is_sha256_hex() -> None:
    assert hash_token("abc") == ("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")


def test_new_tokens_differ_and_are_long() -> None:
    assert new_token() != new_token()
    assert len(new_token()) >= 43


def test_parse_accepts_a_good_entry_and_an_empty_string() -> None:
    assert parse_access_tokens(raw({DIGEST: {"user": "amira", "role": "clinical"}})) == {
        DIGEST: User("amira", "clinical")
    }
    assert parse_access_tokens("") == {}
    assert parse_access_tokens("  \n") == {}


@pytest.mark.parametrize(
    "bad",
    [
        "{not json",
        "[]",
        raw({"abc": {"user": "a", "role": "manager"}}),
        raw({DIGEST.upper(): {"user": "a", "role": "manager"}}),
        raw({DIGEST[:-1]: {"user": "a", "role": "manager"}}),
        raw({DIGEST: {"role": "manager"}}),
        raw({DIGEST: {"user": "", "role": "manager"}}),
        raw({DIGEST: {"user": "a"}}),
        raw({DIGEST: {"user": "a", "role": "janitor"}}),
        raw({DIGEST: "manager"}),
    ],
    ids=[
        "bad-json",
        "not-an-object",
        "short-key",
        "uppercase-key",
        "63-chars",
        "missing-user",
        "empty-user",
        "missing-role",
        "unknown-role",
        "entry-not-object",
    ],
)
def test_parse_rejects_each_bad_case_without_echoing_it(bad: str) -> None:
    with pytest.raises(ValueError) as caught:
        parse_access_tokens(bad)

    assert DIGEST not in str(caught.value)
    assert "janitor" not in str(caught.value)


@pytest.mark.parametrize(
    "header",
    [None, "", "Bearer", "Bearer ", "Basic abc", "Bearer  two-spaces", "Bearer unknown-token"],
)
def test_header_without_a_known_token_is_none(header: str | None) -> None:
    assert user_for_header(header, USERS) is None


def test_a_good_token_finds_its_user_in_any_scheme_case() -> None:
    assert user_for_header(f"Bearer {TOKEN}", USERS) == User("amira", "front_desk")
    assert user_for_header(f"bearer {TOKEN}", USERS) == User("amira", "front_desk")


def test_a_token_with_trailing_whitespace_or_a_tab_is_refused() -> None:
    assert user_for_header(f"Bearer {TOKEN} ", USERS) is None
    assert user_for_header(f"Bearer\t{TOKEN}", USERS) is None
    assert user_for_header(f"Bearer {TOKEN}", {}) is None


def test_the_cli_prints_the_token_then_an_entry_that_parses_back(capsys) -> None:
    assert main(["--user", "amira", "--role", "manager"]) == 0

    token, entry = capsys.readouterr().out.splitlines()
    users = parse_access_tokens(entry)
    assert user_for_header(f"Bearer {token}", users) == User("amira", "manager")
    assert token not in entry


def test_the_cli_refuses_an_unknown_role() -> None:
    with pytest.raises(SystemExit):
        main(["--user", "amira", "--role", "janitor"])


# --- Review focus 2: a front-desk user never gets a clinical or management passage. ---

EMBEDDER = FakeEmbedder()
NOW = datetime(2026, 1, 1, tzinfo=UTC)
TEXT = "Staff must wash hands with alcohol rub before visiting the pharmacy storeroom."


class FakeReranker:
    def scores(self, query: str, texts: list[str]) -> list[float]:
        return [float(len(t)) for t in texts]


@pytest.fixture
def three_audiences(conn):
    for audience in AUDIENCES:
        entry = ManifestEntry(
            f"acc-{audience}",
            f"Storeroom {audience}",
            "Test Org",
            f"https://example.org/acc-{audience}",
            "html",
            audience=audience,
        )
        chunk = Chunk(0, "Rules", "Rules", 1, TEXT)
        load_document(conn, entry, "sha", NOW, [chunk], EMBEDDER.embed_passages([TEXT]))


@pytest.mark.parametrize("mode", MODES)
def test_front_desk_never_gets_a_clinical_or_management_passage(conn, three_audiences, mode):
    deps = RetrievalDeps(EMBEDDER, reranker=FakeReranker(), rewriter=lambda q: TEXT)

    found = retrieve(
        conn,
        deps,
        TEXT,
        mode,
        k=1000,
        audiences=ROLE_AUDIENCES["front_desk"],
        candidates=1000,
        follow=True,
        whole_policies=1000,
    )

    ids = {p.document_id for p in found}
    assert "acc-all" in ids
    assert not ids & {"acc-clinical", "acc-management"}
    audiences = {
        row[0]
        for row in conn.execute(
            "select distinct audience from documents where id = any(%s)", (list(ids),)
        )
    }
    assert audiences == {"all"}


@pytest.mark.parametrize("mode", MODES)
def test_each_role_gets_exactly_its_own_audiences(conn, three_audiences, mode):
    deps = RetrievalDeps(EMBEDDER, reranker=FakeReranker(), rewriter=lambda q: TEXT)
    expected = {
        "front_desk": {"acc-all"},
        "clinical": {"acc-all", "acc-clinical"},
        "manager": {"acc-all", "acc-clinical", "acc-management"},
    }

    for role, audiences in ROLE_AUDIENCES.items():
        found = retrieve(conn, deps, TEXT, mode, k=1000, audiences=audiences, candidates=1000)
        assert {p.document_id for p in found if p.document_id.startswith("acc-")} == expected[role]
