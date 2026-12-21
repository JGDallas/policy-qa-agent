"""Users, roles and the audiences each role may read.

Usage:
    make token USER=amira ROLE=front_desk      # prints a new token, then the entry to add
    uv run python -m policyqa.access --user amira --role clinical

The service stores only each token's sha256 hash (in the ACCESS_TOKENS setting), never the
token itself. A person keeps the token and sends it as `Authorization: Bearer <token>`.
"""

import argparse
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass

# Every value here must be one of policyqa.ingest.fetch.AUDIENCES.
ROLE_AUDIENCES: dict[str, tuple[str, ...]] = {
    "front_desk": ("all",),
    "clinical": ("all", "clinical"),
    "manager": ("all", "clinical", "management"),
}

# The role the evals read as: it sees every document, so scores stay comparable with week 3.
EVAL_ROLE = "manager"

_HASH = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class User:
    id: str
    role: str

    @property
    def audiences(self) -> tuple[str, ...]:
        return ROLE_AUDIENCES[self.role]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def parse_access_tokens(raw: str) -> dict[str, User]:
    """Read the ACCESS_TOKENS setting: {"<sha256 hex>": {"user": "<id>", "role": "<role>"}}.

    Error messages never repeat the setting's text, so a bad value cannot leak into a log.
    """
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise ValueError("ACCESS_TOKENS is not valid JSON") from None
    if not isinstance(data, dict):
        raise ValueError("ACCESS_TOKENS must be a JSON object keyed by token hash")
    users: dict[str, User] = {}
    for number, (key, entry) in enumerate(data.items(), start=1):
        if not _HASH.fullmatch(key):
            raise ValueError(f"ACCESS_TOKENS entry {number}: key is not 64 lowercase hex digits")
        if not isinstance(entry, dict):
            raise ValueError(f"ACCESS_TOKENS entry {number}: value must be an object")
        user_id = entry.get("user")
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError(f"ACCESS_TOKENS entry {number}: missing user")
        role = entry.get("role")
        if not isinstance(role, str) or role not in ROLE_AUDIENCES:
            raise ValueError(
                f"ACCESS_TOKENS entry {number}: role must be one of {', '.join(ROLE_AUDIENCES)}"
            )
        users[key] = User(user_id, role)
    return users


def user_for_header(header: str | None, users: dict[str, User]) -> User | None:
    """The user a `Bearer <token>` header names, or None for anything else."""
    if not header:
        return None
    scheme, separator, token = header.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token or token != token.strip():
        return None
    if any(c.isspace() for c in token):
        return None
    digest = hash_token(token)
    found = None
    for stored, user in users.items():  # no early exit: every hash is compared
        if hmac.compare_digest(stored, digest):
            found = user
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Make an access token for a user.")
    parser.add_argument("--user", required=True, help="who the token is for")
    parser.add_argument("--role", required=True, choices=list(ROLE_AUDIENCES))
    args = parser.parse_args(argv)
    token = new_token()
    entry = {hash_token(token): {"user": args.user, "role": args.role}}
    print(token)
    print(json.dumps(entry))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
