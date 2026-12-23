"""The clinic's own files: which folder a file is in decides who may be answered from it."""

import pytest

from policyqa.ingest.own import own_documents


@pytest.fixture
def folder(tmp_path):
    """A documents folder, and a way to put a file in it."""
    root = tmp_path / "my-policies"
    root.mkdir()

    def put(path: str, text: str = "x"):
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        return file

    return root, put


def test_the_folder_decides_the_audience_and_the_file_name_is_the_title(folder):
    root, put = folder
    hygiene = put("all/Hand Hygiene.pdf")
    put("clinical/Controlled_Substances (2026).PDF")
    put("management/Discipline.html")
    entries, problems = own_documents(root)
    assert problems == []
    assert [(e.id, e.title, e.format, e.audience) for e in entries] == [
        ("own-hand-hygiene", "Hand Hygiene", "pdf", "all"),
        ("own-controlled-substances-2026", "Controlled Substances (2026)", "pdf", "clinical"),
        ("own-discipline", "Discipline", "html", "management"),
    ]
    assert entries[0].file == hygiene
    assert entries[0].url == "all/Hand Hygiene.pdf"  # where staff find it; not a web address


def test_folders_inside_the_three_folders_are_read_too(folder):
    root, put = folder
    put("Management/HR/2026/Leave.pdf")
    entries, problems = own_documents(root)
    assert problems == []
    assert [(e.id, e.audience, e.url) for e in entries] == [
        ("own-leave", "management", "Management/HR/2026/Leave.pdf")
    ]


@pytest.mark.parametrize("path", ["Discipline.pdf", "managers only/Discipline.pdf"])
def test_a_file_outside_the_three_folders_is_a_problem_and_never_shown_to_everyone(folder, path):
    root, put = folder
    put("all/Hand Hygiene.pdf")
    put(path)
    entries, problems = own_documents(root)
    assert [e.id for e in entries] == ["own-hand-hygiene"]
    assert [p.path for p in problems] == [path]
    assert "all, clinical or management" in problems[0].reason


def test_a_word_file_is_a_problem_that_says_what_to_do(folder):
    root, put = folder
    put("all/Dress Code.docx")
    entries, problems = own_documents(root)
    assert entries == []
    assert [p.path for p in problems] == ["all/Dress Code.docx"]
    assert "Save it as a PDF" in problems[0].reason


def test_two_files_with_one_name_are_both_left_out(folder):
    """One may be the copy somebody forgot in all/ when the policy became managers only."""
    root, put = folder
    put("all/Leave.pdf")
    put("management/leave.pdf")
    put("all/Dress Code.pdf")
    entries, problems = own_documents(root)
    assert [e.id for e in entries] == ["own-dress-code"]
    assert [p.path for p in problems] == ["all/Leave.pdf", "management/leave.pdf"]
    assert "management/leave.pdf" in problems[0].reason and "all/Leave.pdf" in problems[1].reason


def test_files_that_office_programs_and_the_mac_leave_behind_are_ignored(folder):
    root, put = folder
    put(".DS_Store")
    put("all/.DS_Store")
    put("all/~$Dress Code.docx")
    put(".trash/Old.pdf")
    assert own_documents(root) == ([], [])


def test_accents_and_a_name_with_no_letters(folder):
    root, put = folder
    put("all/Política de Higiene.pdf")
    put("all/---.pdf")
    entries, problems = own_documents(root)
    assert [(e.id, e.title) for e in entries] == [
        ("own-politica-de-higiene", "Política de Higiene")
    ]
    assert [p.path for p in problems] == ["all/---.pdf"]


def test_a_folder_that_is_not_there_stops_the_run(tmp_path):
    """An unplugged drive must not look like "every policy was deleted"."""
    with pytest.raises(ValueError, match="OWN_DOCUMENTS_DIR"):
        own_documents(tmp_path / "gone")


@pytest.mark.parametrize("left", [None, "Read me.pdf", "old/Leave.pdf"])
def test_a_folder_without_any_of_the_three_stops_the_run(folder, left):
    """Some systems leave an empty folder where a drive was, and that must not look like it too."""
    root, put = folder
    if left:
        put(left)
    with pytest.raises(ValueError, match="all, clinical or management"):
        own_documents(root)


def test_the_last_policy_can_still_be_removed(folder):
    root, _ = folder
    (root / "All").mkdir()
    assert own_documents(root) == ([], [])
