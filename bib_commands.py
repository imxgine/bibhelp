"""Command parsing and session state for the bibhelp prompt."""

import argparse
from pathlib import Path
import tempfile

from bibtexparser.bibdatabase import BibDatabase, UndefinedString
from pyparsing import ParseBaseException

from util import find_entry_by_author, preview_replacements, print_database
from util import read_bibfile, write_bibfile


HELP = """Available bibhelp commands:
  read <filename> [--uppercase-journals]  Load and normalize a bibliography.
  write <filename>                       Save; confirm before overwriting.
  print [-n <limit>]                      Display entries.
  find_by_author <name> [--case-sensitive] Search author names.
  replace <old> <new> [--field <field>] [--preview]
                                         Preview replacements, then confirm.
  pwd                                    Show the current directory.
  ls                                     List files in the current directory.
  help                                   Show this help.
  exit                                   Quit; warn about unsaved changes.

Quote filenames and phrases containing spaces, or use {braces} for phrases.
Replacement is case-sensitive; citation IDs, types, and references are protected.
Journal capitalization is preserved unless --uppercase-journals is supplied.
"""


def split_command(line):
    """Split whitespace, quotes, and legacy {phrases}, preserving LaTeX slashes."""
    tokens, current = [], []
    quote = None
    depth = 0
    started = False
    index = 0
    while index < len(line):
        character = line[index]
        if depth:
            if character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
            if depth:
                current.append(character)
        elif quote:
            if character == quote:
                quote = None
            elif character == "\\" and index + 1 < len(line) and line[index + 1] == quote:
                index += 1
                current.append(line[index])
            else:
                current.append(character)
        elif character.isspace():
            if started:
                tokens.append("".join(current))
                current = []
                started = False
        elif not started and character in ("'", '"'):
            quote = character
            started = True
        elif not started and character == "{":
            depth = 1
            started = True
        else:
            current.append(character)
            started = True
        index += 1
    if quote or depth:
        raise ValueError("Unclosed quote or brace in command.")
    if started:
        tokens.append("".join(current))
    return tokens


class CommandParser(argparse.ArgumentParser):
    def __init__(self, command):
        super().__init__(prog=command, add_help=False)

    def error(self, message):
        raise ValueError(f"{message}\n{self.format_usage().strip()}")


class BibHelp:
    def __init__(self):
        self.database = BibDatabase()
        self.dirty = False

    @staticmethod
    def confirm(message):
        return input(f"{message} [y/N] ").strip().casefold() in {"y", "yes"}

    def execute(self, line):
        """Execute one command. Return False only after a confirmed exit."""
        try:
            tokens = split_command(line)
            if not tokens:
                return True
            command, *arguments = tokens
            handlers = {
                "read": self.read, "write": self.write, "print": self.print_entries,
                "find_by_author": self.find_by_author, "replace": self.replace,
            }
            if command in handlers:
                handlers[command](arguments)
            elif command in {"help", "pwd", "ls", "exit"}:
                CommandParser(command).parse_args(arguments)
                if command == "help":
                    print(HELP)
                elif command == "pwd":
                    print(Path.cwd())
                elif command == "ls":
                    for path in sorted(Path.cwd().iterdir()):
                        if path.is_file():
                            print(path.name)
                elif not self.dirty or self.confirm("Discard unsaved changes and exit?"):
                    return False
            else:
                print(f"Unknown command: {command}. Type 'help' for available commands.")
        except (OSError, ValueError, ParseBaseException, UndefinedString) as error:
            print(f"Error: {error}")
        return True

    def read(self, arguments):
        parser = CommandParser("read")
        parser.add_argument("filename")
        parser.add_argument("--uppercase-journals", action="store_true")
        args = parser.parse_args(arguments)
        # Read into a separate database before asking to discard existing work.
        candidate = read_bibfile(args.filename, args.uppercase_journals)
        if self.dirty and not self.confirm("Discard unsaved changes and load this file?"):
            print("Read cancelled.")
            return
        self.database = candidate
        self.dirty = candidate.normalization_changed
        print(f"Loaded {len(candidate.entries)} entries from {args.filename}.")
        if self.dirty:
            print("Formatting was normalized in memory. Use 'write' to save it.")

    def write(self, arguments):
        parser = CommandParser("write")
        parser.add_argument("filename")
        args = parser.parse_args(arguments)
        destination = Path(args.filename).expanduser()
        if destination.exists() and not self.confirm(f"Overwrite {destination}?"):
            print("Write cancelled.")
            return
        write_bibfile(destination, self.database)
        self.dirty = False
        print(f"Saved {len(self.database.entries)} entries to {destination}.")

    def print_entries(self, arguments):
        parser = CommandParser("print")
        parser.add_argument("-n", type=int)
        args = parser.parse_args(arguments)
        if args.n is not None and args.n < 0:
            parser.error("limit must be zero or greater")
        print_database(self.database, args.n)

    def find_by_author(self, arguments):
        parser = CommandParser("find_by_author")
        parser.add_argument("name", nargs="+")
        parser.add_argument("--case-sensitive", action="store_true")
        args = parser.parse_args(arguments)
        name = " ".join(args.name).strip()
        if not name:
            parser.error("author name cannot be empty")
        entries = find_entry_by_author(self.database, name, args.case_sensitive)
        print(f"Publications by author {name}: {len(entries)}")
        for entry in entries:
            print(entry)

    def replace(self, arguments):
        parser = CommandParser("replace")
        parser.add_argument("old")
        parser.add_argument("new")
        parser.add_argument("--field")
        parser.add_argument("--preview", action="store_true")
        args = parser.parse_args(arguments)
        candidate, changes = preview_replacements(self.database, args.old, args.new, args.field)
        if not changes:
            print("No matching text found; nothing changed.")
            return
        for change in changes:
            print(f"{change.entry_id} / {change.field}: {change.before!r} -> {change.after!r}")
        count = sum(change.occurrences for change in changes)
        print(f"{count} occurrence(s) across {len(changes)} field(s).")
        if args.preview:
            print("Preview only; nothing changed.")
        elif self.confirm("Apply these replacements?"):
            self.database = candidate
            self.dirty = True
            print(f"Replaced {count} occurrence(s). Use 'write' to save.")
        else:
            print("Replacement cancelled.")

    def save_recovery(self):
        """Preserve unsaved data if input ends, including during confirmation."""
        with tempfile.NamedTemporaryFile(
            prefix="bibhelp-recovery-", suffix=".bib", dir=Path.cwd(), delete=False,
        ) as recovery:
            path = Path(recovery.name)
        try:
            write_bibfile(path, self.database)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        self.dirty = False
        return path
