"""Regression tests for data preservation and interactive editing."""

from contextlib import redirect_stdout
from copy import deepcopy
import importlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from bib_commands import BibHelp, split_command
from util import find_entry_by_author, preview_replacements, read_bibfile, write_bibfile


SAMPLE = """@article{old-key,
  title = {old old title},
  author = {Ada Smith and Bob Jones},
  editor = {Ed Old},
  journal = {Mixed Case Journal},
  pages = {1-9},
  year = {2022},
  crossref = {old-parent}
}
"""
ROOT = Path(__file__).resolve().parents[1]


class BibHelpTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.source = self.directory / "input references.bib"
        self.source.write_text(SAMPLE, encoding="utf-8")
        self.app = BibHelp()
        self.app.database = read_bibfile(self.source)

    def command(self, line, answer=None):
        output = io.StringIO()
        with redirect_stdout(output), patch("builtins.input") as prompt:
            if answer is None:
                prompt.side_effect = AssertionError("Unexpected confirmation")
            else:
                prompt.return_value = answer
            keep_running = self.app.execute(line)
        return keep_running, output.getvalue()

    def test_save_preserves_memory_and_round_trips(self):
        database = self.app.database
        before = deepcopy(database.__dict__)
        destination = self.directory / "output.bib"
        write_bibfile(destination, database)
        self.assertEqual(database.__dict__, before)
        reloaded = read_bibfile(destination)
        self.assertEqual(reloaded.entries, database.entries)
        self.assertFalse(reloaded.normalization_changed)

    def test_failed_atomic_write_preserves_file_memory_and_cleans_temporary(self):
        before = deepcopy(self.app.database.__dict__)
        with patch("util.os.replace", side_effect=OSError("Disk error")):
            with self.assertRaises(OSError):
                write_bibfile(self.source, self.app.database)
        self.assertEqual(self.source.read_text(encoding="utf-8"), SAMPLE)
        self.assertEqual(self.app.database.__dict__, before)
        self.assertEqual(list(self.directory.glob(".bibhelp-*")), [])

    def test_read_normalizes_and_preserves_journal_case_by_default(self):
        entry = self.app.database.entries[0]
        self.assertEqual(entry["author"], ["Smith, Ada", "Jones, Bob"])
        self.assertEqual(entry["pages"], "1--9")
        self.assertEqual(entry["journal"], "Mixed Case Journal")
        self.assertTrue(self.app.database.normalization_changed)
        uppercase = read_bibfile(self.source, uppercase_journals=True)
        self.assertEqual(uppercase.entries[0]["journal"], "MIXED CASE JOURNAL")

    def test_failed_reads_preserve_current_database_and_dirty_state(self):
        invalid = self.directory / "invalid.bib"
        malformed_inputs = [
            "@article{broken, title={unfinished}",
            SAMPLE + "\n@book{broken, title={unfinished}",
            "@article{bad, journal=undefined_macro}",
        ]
        database = self.app.database
        self.app.dirty = True
        paths = [self.directory / "missing.bib"]
        for index, text in enumerate(malformed_inputs):
            path = invalid.with_name(f"invalid{index}.bib")
            path.write_text(text, encoding="utf-8")
            paths.append(path)
        invalid.write_bytes(b"\xff")
        paths.append(invalid)
        for path in paths:
            with self.subTest(path=path):
                running, output = self.command(f'read "{path}"')
                self.assertTrue(running)
                self.assertIn("Error:", output)
                self.assertNotIn("Loaded", output)
                self.assertIs(self.app.database, database)
                self.assertTrue(self.app.dirty)

    def test_read_cancel_and_confirm(self):
        database = self.app.database
        self.app.dirty = True
        self.command(f'read "{self.source}"', answer="")
        self.assertIs(self.app.database, database)
        self.assertTrue(self.app.dirty)
        self.command(f'read "{self.source}" --uppercase-journals', answer="yes")
        self.assertIsNot(self.app.database, database)
        self.assertEqual(self.app.database.entries[0]["journal"], "MIXED CASE JOURNAL")
        self.assertTrue(self.app.dirty)

    def test_write_cancel_confirm_and_failed_write_keep_correct_dirty_state(self):
        self.app.dirty = True
        self.command(f'write "{self.source}"', answer="n")
        self.assertEqual(self.source.read_text(encoding="utf-8"), SAMPLE)
        self.assertTrue(self.app.dirty)
        with patch("util.os.replace", side_effect=OSError("Disk error")):
            _, output = self.command(f'write "{self.source}"', answer="y")
        self.assertIn("Error:", output)
        self.assertTrue(self.app.dirty)
        self.assertEqual(self.source.read_text(encoding="utf-8"), SAMPLE)
        self.command(f'write "{self.source}"', answer="y")
        self.assertFalse(self.app.dirty)

    def test_exit_requires_confirmation_only_when_dirty(self):
        self.assertFalse(self.command("exit")[0])
        self.app.dirty = True
        self.assertTrue(self.command("exit", answer="")[0])
        self.assertTrue(self.command("exit", answer="no")[0])
        self.assertFalse(self.command("exit", answer="YES")[0])

    def test_preview_counts_occurrences_and_protects_identifiers(self):
        before = deepcopy(self.app.database.entries)
        candidate, changes = preview_replacements(self.app.database, "old", "new")
        self.assertEqual(self.app.database.entries, before)
        entry = candidate.entries[0]
        self.assertEqual(entry["title"], "new new title")
        self.assertEqual(entry["ID"], "old-key")
        self.assertEqual(entry["crossref"], "old-parent")
        self.assertEqual(entry["ENTRYTYPE"], "article")
        self.assertEqual(sum(change.occurrences for change in changes), 2)
        for field in ("ID", "entrytype", "crossref"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                preview_replacements(self.app.database, "old", "new", field)

    def test_field_replacement_includes_editor_and_keeps_derived_id_consistent(self):
        candidate, changes = preview_replacements(self.app.database, "Old", "New", "editor")
        self.assertEqual(candidate.entries[0]["editor"], [{"name": "New, Ed", "ID": "NewEd"}])
        self.assertEqual(candidate.entries[0]["title"], "old old title")
        self.assertEqual(len(changes), 1)
        candidate, _ = preview_replacements(self.app.database, "Smith", "Brown", "author")
        self.assertEqual(candidate.entries[0]["author"][0], "Brown, Ada")

    def test_replace_preview_cancel_apply_and_delete(self):
        database = self.app.database
        self.command("replace old new --field title --preview")
        self.assertIs(self.app.database, database)
        self.assertFalse(self.app.dirty)
        self.command("replace old new --field title", answer="n")
        self.assertIs(self.app.database, database)
        self.command("replace old new --field title", answer="y")
        self.assertEqual(self.app.database.entries[0]["title"], "new new title")
        self.assertTrue(self.app.dirty)
        self.command('replace "new " "" --field title', answer="y")
        self.assertEqual(self.app.database.entries[0]["title"], "title")

    def test_search_case_modes_and_no_debug_output(self):
        self.assertEqual(len(find_entry_by_author(self.app.database, "smith")), 1)
        self.assertEqual(find_entry_by_author(self.app.database, "smith", case_sensitive=True), [])
        _, output = self.command("find_by_author smith")
        self.assertIn("Publications by author smith: 1", output)
        self.assertEqual(len(output.splitlines()), 2)
        _, output = self.command("find_by_author smith --case-sensitive")
        self.assertIn("Publications by author smith: 0", output)

    def test_command_parser_accepts_whitespace_quotes_braces_and_latex(self):
        self.assertEqual(split_command('  read\t"my file.bib"  '), ["read", "my file.bib"])
        self.assertEqual(split_command("replace {old phrase} {new {nested} phrase}"),
                         ["replace", "old phrase", "new {nested} phrase"])
        self.assertEqual(split_command(r'replace "\LaTeX" "\TeX"'),
                         ["replace", r"\LaTeX", r"\TeX"])
        self.assertEqual(split_command("replace {O'Neil} {O'Brien}"),
                         ["replace", "O'Neil", "O'Brien"])
        self.assertEqual(split_command('replace old ""'), ["replace", "old", ""])

    def test_invalid_commands_report_errors_without_exiting(self):
        for line in ('read', 'write', 'print -n -1', 'print -n nope', 'exit extra',
                     'replace "" new', 'replace old', 'read "unclosed',
                     'replace {unclosed new', 'find_by_author ""'):
            with self.subTest(line=line):
                running, output = self.command(line)
                self.assertTrue(running)
                self.assertIn("Error:", output)

    def test_nonstandard_entries_and_explicit_comments_are_retained(self):
        self.source.write_text('@comment{Text about @article{broken}\n'
                               '@online{site, title={A website}}\n', encoding="utf-8")
        database = read_bibfile(self.source)
        self.assertEqual(database.entries[0]["ENTRYTYPE"], "online")
        self.assertIn("@article{broken", database.comments[0])

    def test_import_does_not_start_prompt_or_shadow_standard_cmd(self):
        with patch("builtins.input", side_effect=AssertionError("Unexpected prompt")):
            importlib.reload(importlib.import_module("bibhelp"))
        import cmd
        self.assertTrue(hasattr(cmd, "Cmd"))

    def test_real_cli_load_replace_write_and_exit(self):
        destination = self.directory / "output references.bib"
        commands = (f'read "{self.source}"\n'
                    'replace old new --field title\ny\n'
                    f'write "{destination}"\nexit\n')
        result = self.run_cli(commands)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Replaced 2 occurrence(s)", result.stdout)
        self.assertEqual(read_bibfile(destination).entries[0]["title"], "new new title")
        self.assertEqual(self.source.read_text(encoding="utf-8"), SAMPLE)

    def test_eof_recovers_unsaved_work_even_during_confirmation(self):
        result = self.run_cli(f'read "{self.source}"\nexit\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        files = list(self.directory.glob("bibhelp-recovery-*.bib"))
        self.assertEqual(len(files), 1)
        self.assertEqual(read_bibfile(files[0]).entries, self.app.database.entries)
        self.assertIn(str(files[0]), result.stdout)

    def test_keyboard_interrupt_cancels_command_and_keeps_prompt_running(self):
        from bibhelp import main
        with patch("builtins.input", side_effect=[KeyboardInterrupt, "exit"]), redirect_stdout(io.StringIO()):
            self.assertEqual(main(), 0)

    def run_cli(self, commands):
        environment = os.environ.copy()
        # Keep dependency paths absolute when the subprocess changes directory.
        environment["PYTHONPATH"] = os.pathsep.join(str(Path(path).resolve()) for path in sys.path if path)
        return subprocess.run(
            [sys.executable, str(ROOT / "bibhelp.py")], input=commands,
            text=True, capture_output=True, cwd=self.directory, env=environment, timeout=10,
        )


if __name__ == "__main__":
    unittest.main()
