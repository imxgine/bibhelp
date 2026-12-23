"""Read, normalize, search, and safely write BibTeX bibliographies."""

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import os
import stat
import tempfile

from bibtexparser.bparser import BibTexParser
from bibtexparser.bwriter import BibTexWriter
from bibtexparser.customization import author, editor, page_double_hyphen
from pyparsing import ParseFatalException


# These contain identifiers or structural metadata, rather than prose.
PROTECTED_FIELDS = {"id", "entrytype", "crossref", "xref", "related", "entryset", "xdata"}


def customizations(record, uppercase_journals=False):
    record = author(record)
    record = editor(record)
    record = page_double_hyphen(record)
    if uppercase_journals and "journal" in record:
        record["journal"] = record["journal"].upper()
    return record


def _serialize_people(entry):
    """Convert normalized people fields in a copied entry back to BibTeX."""
    if isinstance(entry.get("author"), list):
        entry["author"] = " and ".join(entry["author"])
    if isinstance(entry.get("editor"), list):
        entry["editor"] = " and ".join(person["name"] for person in entry["editor"])


def _reject_malformed_declaration(source, location, tokens):
    # bibtexparser 1.3 otherwise silently treats malformed @entries as comments.
    # Only implicit comments are checked; explicit @comment content is allowed.
    if tokens[0].lstrip().startswith("@"):
        raise ParseFatalException(source, location, "Malformed BibTeX declaration")


def read_bibfile(filename, uppercase_journals=False):
    with Path(filename).expanduser().open(encoding="utf-8-sig") as source:
        return parse_bibtext(source.read(), uppercase_journals)


def parse_bibtext(contents, uppercase_journals=False):
    """Parse text from a file or upload without writing it to disk."""
    parser = BibTexParser(common_strings=True, ignore_nonstandard_types=False)
    parser._expr.implicit_comment.addParseAction(_reject_malformed_declaration)
    database = parser.parse(contents.lstrip("\ufeff"))
    original_entries = deepcopy(database.entries)
    for entry in database.entries:
        customizations(entry, uppercase_journals)
    comparable_entries = deepcopy(database.entries)
    for entry in comparable_entries:
        _serialize_people(entry)
    database.normalization_changed = comparable_entries != original_entries
    return database


def serialize_bibtext(database):
    """Produce download/file contents without changing the loaded database."""
    local_database = deepcopy(database)
    for entry in local_database.entries:
        _serialize_people(entry)
    writer = BibTexWriter()
    writer.order_entries_by = ("ENTRYTYPE", "author", "year")
    return writer.write(local_database)


def write_bibfile(filename, database):
    """Serialize a deep copy, then atomically replace the destination."""
    contents = serialize_bibtext(database)

    destination = Path(filename).expanduser().resolve()
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=destination.parent,
            prefix=".bibhelp-", suffix=".tmp", delete=False,
        ) as output:
            temporary_path = Path(output.name)
            output.write(contents)
            output.flush()
            os.fsync(output.fileno())
        if destination.exists():
            os.chmod(temporary_path, stat.S_IMODE(destination.stat().st_mode))
        os.replace(temporary_path, destination)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def print_database(database, limit=None):
    print(f"Total Entries = {len(database.entries)}")
    entries = database.entries if limit is None else database.entries[:limit]
    for index, entry in enumerate(entries, 1):
        print(f"Entry {index}")
        for key, value in entry.items():
            print(f"  {key} = {value}")


def find_entry_by_author(database, author_name, case_sensitive=False):
    needle = author_name if case_sensitive else author_name.casefold()
    matches = []
    for entry in database.entries:
        names = entry.get("author", [])
        if isinstance(names, str):
            names = [names]
        if any(needle in (name if case_sensitive else name.casefold()) for name in names):
            matches.append(entry)
    return matches


@dataclass
class Replacement:
    entry_id: str
    field: str
    before: object
    after: object
    occurrences: int


def _replace_value(value, old, new):
    if isinstance(value, str):
        return value.replace(old, new), value.count(old) if old != new else 0
    if isinstance(value, list):
        results = [_replace_value(item, old, new) for item in value]
        return [item for item, _ in results], sum(count for _, count in results)
    if isinstance(value, dict) and "name" in value:
        updated = deepcopy(value)
        updated["name"], count = _replace_value(value["name"], old, new)
        if count and "ID" in updated:
            updated["ID"] = updated["name"].replace(",", "").replace(" ", "").replace(".", "")
        return updated, count
    return value, 0


def preview_replacements(database, old, new, field=None):
    """Return an edited copy and a preview, leaving the original untouched."""
    if not old:
        raise ValueError("The text to replace cannot be empty.")
    field = field.lower() if field else None
    if field in PROTECTED_FIELDS:
        raise ValueError("Citation identifiers, references, and entry types cannot be replaced.")
    candidate = deepcopy(database)
    changes = []
    for entry in candidate.entries:
        for key, value in entry.items():
            if key.lower() in PROTECTED_FIELDS or (field and key.lower() != field):
                continue
            updated, count = _replace_value(value, old, new)
            if count:
                changes.append(Replacement(entry["ID"], key, value, updated, count))
                entry[key] = updated
    return candidate, changes
