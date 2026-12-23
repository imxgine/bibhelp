"""Per-visitor editing state; uploads and exports stay in memory."""

from dataclasses import dataclass, field
from pathlib import PurePosixPath

from util import parse_bibtext, preview_replacements, serialize_bibtext


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ENTRIES = 5000


@dataclass
class WebSession:
    database: object = None
    filename: str = ""
    modified: bool = False
    revision: int = 0
    load_id: int = 0
    pending: object = None
    undo_state: object = None
    notices: list = field(default_factory=list)

    def load(self, filename, content, uppercase_journals=False):
        if len(content) > MAX_UPLOAD_BYTES:
            raise ValueError("Choose a file smaller than 5 MB.")
        if not filename.lower().endswith(".bib"):
            raise ValueError("Choose a BibTeX file with a .bib extension.")
        candidate = parse_bibtext(content.decode("utf-8-sig"), uppercase_journals)
        if not candidate.entries:
            raise ValueError("No bibliography entries found. Your current bibliography is unchanged.")
        if len(candidate.entries) > MAX_ENTRIES:
            raise ValueError("Please split this bibliography into files of at most 5,000 entries.")
        # Only replace the current work after all validation succeeds.
        self.database = candidate
        self.filename = PurePosixPath(filename.replace("\\", "/")).name
        self.modified = candidate.normalization_changed
        self.revision += 1
        self.load_id += 1
        self.pending = None
        self.undo_state = None

    def preview(self, old, new, field_name=None):
        self.pending = None
        candidate, changes = preview_replacements(self.database, old, new, field_name)
        if changes:
            self.pending = ((old, new, field_name, self.revision), candidate, changes)
        return changes

    def apply(self, old, new, field_name=None):
        if self.pending is None or self.pending[0] != (old, new, field_name, self.revision):
            raise ValueError("Preview your current replacement before applying it.")
        _, candidate, changes = self.pending
        self.undo_state = (self.database, self.modified)
        self.database = candidate
        self.modified = True
        self.revision += 1
        self.pending = None
        return sum(change.occurrences for change in changes)

    def undo(self):
        if self.undo_state is None:
            return
        self.database, self.modified = self.undo_state
        self.undo_state = None
        self.pending = None
        self.revision += 1

    def download(self):
        filename = f"{PurePosixPath(self.filename).stem}-edited.bib"
        return filename, serialize_bibtext(self.database).encode("utf-8")


def display_value(value):
    if isinstance(value, list):
        return " and ".join(display_value(item) for item in value)
    if isinstance(value, dict):
        return str(value.get("name", value))
    return str(value)


def entry_rows(entries):
    return [
        {"Citation key": entry["ID"], "Title": entry.get("title", ""),
         "Authors": display_value(entry.get("author", "")),
         "Year": entry.get("year", ""), "Type": entry["ENTRYTYPE"],
         "Journal": entry.get("journal", "")}
        for entry in entries
    ]
