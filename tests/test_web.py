"""Exercise uploads, session isolation, previews, undo, and the Streamlit UI."""

from copy import deepcopy
from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest

from util import parse_bibtext
from web_session import MAX_UPLOAD_BYTES, WebSession


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT / "examples" / "demo.bib").read_bytes()


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.session = WebSession()
        self.session.load("sample.bib", SAMPLE)

    def test_invalid_uploads_preserve_work_and_preview(self):
        self.session.preview("urban", "city")
        database = self.session.database
        pending = self.session.pending
        for name, content in [
            ("bad.bib", b"@article{broken, title={unfinished}"),
            ("empty.bib", b""),
            ("encoding.bib", b"\xff"),
            ("wrong.txt", SAMPLE),
            ("huge.bib", b" " * (MAX_UPLOAD_BYTES + 1)),
        ]:
            with self.subTest(name=name):
                with self.assertRaises(Exception):
                    self.session.load(name, content)
                self.assertIs(self.session.database, database)
                self.assertIs(self.session.pending, pending)

    def test_oversized_entry_count_rejected(self):
        content = "\n".join(f"@misc{{item{i}, title={{Title}}}}" for i in range(5001)).encode()
        original = self.session.database
        with self.assertRaisesRegex(ValueError, "5,000"):
            self.session.load("many.bib", content)
        self.assertIs(self.session.database, original)

    def test_preview_is_nonmutating_and_rejects_stale_apply(self):
        before = deepcopy(self.session.database.entries)
        self.session.preview("urban", "city", "title")
        self.assertEqual(self.session.database.entries, before)
        with self.assertRaises(ValueError):
            self.session.apply("urban", "garden", "title")
        self.assertEqual(self.session.database.entries, before)
        self.assertEqual(self.session.apply("urban", "city", "title"), 2)
        self.assertIn("city", self.session.database.entries[1]["title"])
        self.session.undo()
        self.assertEqual(self.session.database.entries, before)
        self.assertIsNone(self.session.pending)
        self.assertIsNone(self.session.undo_state)

    def test_reload_clears_preview_and_undo(self):
        self.session.preview("urban", "city")
        self.session.apply("urban", "city")
        self.session.preview("city", "town")
        self.session.load("new.bib", SAMPLE)
        self.assertIsNone(self.session.pending)
        self.assertIsNone(self.session.undo_state)

    def test_download_round_trips_and_preserves_memory(self):
        self.session.preview("urban", "city")
        self.session.apply("urban", "city")
        before = deepcopy(self.session.database.__dict__)
        name, content = self.session.download()
        self.assertEqual(name, "sample-edited.bib")
        reloaded = parse_bibtext(content.decode())
        self.assertEqual(sorted(reloaded.entries, key=lambda e: e["ID"]),
                         sorted(before["entries"], key=lambda e: e["ID"]))
        self.assertEqual(self.session.database.__dict__, before)

    def test_sessions_do_not_share_edits(self):
        other = WebSession()
        other.load("sample.bib", SAMPLE)
        before = deepcopy(other.database.entries)
        self.session.preview("urban", "city")
        self.session.apply("urban", "city")
        self.assertEqual(other.database.entries, before)
        self.assertIsNone(other.pending)


class WebAppTests(unittest.TestCase):
    def app(self):
        app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
        self.assertEqual(list(app.exception), [])
        return app

    def loaded_app(self):
        app = self.app()
        app.button(key="sample").click().run()
        self.assertEqual(list(app.exception), [])
        return app

    def test_upload_search_and_download_controls(self):
        app = self.app()
        self.assertTrue(app.button(key="load").disabled)
        app.file_uploader(key="upload").upload("my refs.bib", SAMPLE).run()
        app.button(key="load").click().run()
        self.assertEqual(list(app.exception), [])
        self.assertEqual(len(app.dataframe[0].value), 3)
        self.assertEqual(app.session_state["bibliography"].filename, "my refs.bib")
        app.text_input(key="author_query").set_value("rivera").run()
        self.assertEqual(len(app.dataframe[0].value), 2)
        app.checkbox(key="author_case").check().run()
        self.assertEqual(len(app.dataframe), 0)
        self.assertTrue(any("No authors" in message.value for message in app.info))
        self.assertEqual(app.download_button(key="download").label, "Download .bib")
        self.assertEqual(list(app.exception), [])

    def test_preview_apply_cancel_and_undo(self):
        app = self.loaded_app()
        before = deepcopy(app.session_state["bibliography"].database.entries)
        app.text_input(key="find_text").set_value("urban")
        app.text_input(key="replace_text").set_value("city")
        app.selectbox(key="replace_field").select("title").run()
        app.button(key="preview").click().run()
        self.assertEqual(app.session_state["bibliography"].database.entries, before)
        app.button(key="cancel_preview").click().run()
        self.assertIsNone(app.session_state["bibliography"].pending)
        app.button(key="preview").click().run()
        app.button(key="apply").click().run()
        self.assertIn("city", app.session_state["bibliography"].database.entries[1]["title"])
        self.assertFalse(app.button(key="undo").disabled)
        app.button(key="undo").click().run()
        self.assertEqual(app.session_state["bibliography"].database.entries, before)
        self.assertTrue(app.button(key="undo").disabled)
        self.assertEqual(list(app.exception), [])

    def test_editing_preview_inputs_invalidates_previous_preview(self):
        app = self.loaded_app()
        app.text_input(key="find_text").set_value("urban")
        app.text_input(key="replace_text").set_value("city").run()
        app.button(key="preview").click().run()
        app.text_input(key="replace_text").set_value("town").run()
        self.assertIsNone(app.session_state["bibliography"].pending)
        self.assertNotIn("apply", [button.key for button in app.button])

    def test_replacing_loaded_file_requires_acknowledgment_and_errors_preserve_work(self):
        app = self.loaded_app()
        before = deepcopy(app.session_state["bibliography"].database.entries)
        app.file_uploader(key="upload").upload("broken.bib", b"@article{unfinished").run()
        self.assertTrue(app.button(key="load").disabled)
        app.checkbox(key="confirm_load_1").check().run()
        app.button(key="load").click().run()
        self.assertTrue(app.error)
        self.assertEqual(app.session_state["bibliography"].database.entries, before)
        app.file_uploader(key="upload").upload("good.bib", SAMPLE).run()
        app.checkbox(key="uppercase").check().run()
        app.button(key="load").click().run()
        self.assertEqual(app.session_state["bibliography"].database.entries[0]["journal"],
                         "JOURNAL OF URBAN ECOLOGY")
        self.assertFalse(app.checkbox(key="confirm_load_2").value)
        self.assertEqual(list(app.exception), [])

    def test_reference_selection_stays_valid_when_search_changes(self):
        app = self.loaded_app()
        app.selectbox(key="entry_detail").select(2).run()
        app.text_input(key="author_query").set_value("Chen").run()
        self.assertEqual(list(app.exception), [])
        self.assertLess(app.selectbox(key="entry_detail").value, 2)


if __name__ == "__main__":
    unittest.main()
