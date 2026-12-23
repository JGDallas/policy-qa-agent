"""An organisation's own policy files: a folder on this machine instead of web addresses.

    my-policies/
        all/          everyone who may ask
        clinical/     clinical staff and managers
        management/   managers only

Set OWN_DOCUMENTS_DIR to the folder and run `make ingest` after any change. A file's name is its
title. Moving a file to another of the three folders changes who may be answered from it, and
deleting it removes it from the library. Nothing is copied into the repository; the passages the
model reads do go to the model provider, like those of any other document.
"""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from policyqa.ingest.fetch import AUDIENCES, ManifestEntry

FORMATS = {".pdf": "pdf", ".html": "html", ".htm": "html"}
PUBLISHER = "Our own policies"


@dataclass(frozen=True)
class Problem:
    """A file that is not loaded, and what to do about it."""

    path: str
    reason: str


def _is_left_behind(relative: Path) -> bool:
    """Files that the Mac (.DS_Store) and an open Word document (~$name) leave in a folder."""
    return any(part.startswith((".", "~$")) for part in relative.parts)


def _document_id(title: str) -> str:
    plain = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")
    return f"own-{slug}" if slug else ""


def own_documents(folder: Path) -> tuple[list[ManifestEntry], list[Problem]]:
    """Every file in the folder as an entry to load, or as a problem to report.

    Who may read a policy is never guessed. A file outside the three folders is a problem, not a
    policy for everyone, and of two files with the same name neither is loaded.
    """
    # An unplugged drive must not look like "every policy was deleted". It leaves no folder or, on
    # some systems, an empty one.
    if not folder.is_dir():
        raise ValueError(f"OWN_DOCUMENTS_DIR is set, but {folder} is not a folder")
    if not any(inside.name.lower() in AUDIENCES for inside in folder.iterdir() if inside.is_dir()):
        raise ValueError(f"{folder} has no folder all, clinical or management in it")
    by_id: dict[str, list[ManifestEntry]] = defaultdict(list)
    problems: list[Problem] = []
    for file in sorted(f for f in folder.rglob("*") if f.is_file()):
        relative = file.relative_to(folder)
        if _is_left_behind(relative):
            continue
        path, audience = relative.as_posix(), relative.parts[0].lower()
        title = " ".join(unicodedata.normalize("NFC", file.stem).replace("_", " ").split())
        if audience not in AUDIENCES:
            problems.append(Problem(path, "Put it in the folder all, clinical or management."))
        elif file.suffix.lower() not in FORMATS:
            problems.append(Problem(path, "Only PDF and HTML files are read. Save it as a PDF."))
        elif not (doc_id := _document_id(title)):
            problems.append(Problem(path, "Give the file a name with letters or numbers in it."))
        else:
            by_id[doc_id].append(
                ManifestEntry(
                    id=doc_id,
                    title=title,
                    publisher=PUBLISHER,
                    url=path,
                    format=FORMATS[file.suffix.lower()],
                    audience=audience,
                    file=file,
                )
            )
    entries = []
    for same in by_id.values():
        if len(same) == 1:
            entries += same
        for entry in same if len(same) > 1 else ():
            others = ", ".join(e.url for e in same if e is not entry)
            problems.append(Problem(entry.url, f"It has the same name as {others}. Keep one."))
    return entries, problems
