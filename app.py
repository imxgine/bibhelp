"""Run with: python -m streamlit run app.py"""

from pathlib import Path

import streamlit as st
from bibtexparser.bibdatabase import UndefinedString
from pyparsing import ParseBaseException

from util import PROTECTED_FIELDS, find_entry_by_author
from web_session import WebSession, display_value, entry_rows


LOAD_ERRORS = (ValueError, ParseBaseException, UndefinedString, RecursionError)


def load_bibliography(session, filename, content, uppercase=False):
    try:
        session.load(filename, content, uppercase)
    except LOAD_ERRORS as error:
        st.error(f"Could not load this file: {error}")
        return
    for key in ("author_query", "find_text", "replace_text", "replace_field", "entry_detail"):
        st.session_state.pop(key, None)
    session.notices.append(f"Loaded {len(session.database.entries):,} references.")
    st.rerun()


def render_sidebar(session):
    with st.sidebar:
        st.title("bibhelp")
        st.caption("A small workspace for your references.")
        st.subheader("Open a bibliography")
        uploaded = st.file_uploader("Choose a .bib file", type=["bib"], key="upload", max_upload_size=5)
        uppercase = st.checkbox("Uppercase journal names", key="uppercase", value=False)
        st.caption("Author names and page ranges are normalized on load.")
        confirmed = True
        if session.database is not None:
            confirmed = st.checkbox(
                "Replace my current bibliography. I've downloaded anything I want to keep.",
                key=f"confirm_load_{session.load_id}",
            )
        if st.button("Load bibliography", key="load", type="primary", width="stretch",
                     disabled=uploaded is None or not confirmed):
            load_bibliography(session, uploaded.name, uploaded.getvalue(), uppercase)
        if session.database is None:
            st.divider()
            st.caption("Just looking around?")
            if st.button("Try a sample", key="sample", width="stretch"):
                sample = Path(__file__).parent / "examples" / "demo.bib"
                load_bibliography(session, sample.name, sample.read_bytes(), uppercase)
        st.divider()
        st.caption(
            "Files are processed on the server in your session's memory. "
            "The app does not save uploaded files to disk. Download your work "
            "before refreshing or closing this page; sessions are temporary."
        )


def render_editor(session):
    st.subheader("Find & replace")
    st.caption("Preview every change before applying it. Matching is case-sensitive.")
    old = st.text_input("Find", key="find_text", placeholder="Text to replace")
    new = st.text_input("Replace with", key="replace_text", placeholder="Leave empty to delete matching text")
    fields = sorted({key for entry in session.database.entries for key in entry
                     if key.lower() not in PROTECTED_FIELDS})
    selected = st.selectbox("Look in", ["All editable fields"] + fields, key="replace_field")
    field_name = None if selected == "All editable fields" else selected
    signature = (old, new, field_name, session.revision)
    if session.pending is not None and session.pending[0] != signature:
        session.pending = None
    st.caption("Citation keys, entry types, and cross-references are protected. Changes apply to the whole bibliography, including references hidden by search.")
    if st.button("Preview changes", key="preview", disabled=not old, width="stretch"):
        try:
            changes = session.preview(old, new, field_name)
        except ValueError as error:
            st.error(str(error))
        else:
            if not changes:
                st.info("No changes found. Try different text or a different field.")
    if session.pending is not None:
        changes = session.pending[2]
        count = sum(change.occurrences for change in changes)
        st.write(f"**{count:,} occurrences across {len(changes):,} fields**")
        st.dataframe([
            {"Citation key": change.entry_id, "Field": change.field,
             "Before": display_value(change.before), "After": display_value(change.after)}
            for change in changes[:200]
        ], hide_index=True, width="stretch")
        if len(changes) > 200:
            st.caption(f"Showing the first 200 changed fields. Applying will update all {len(changes):,} fields.")
        apply_column, cancel_column = st.columns(2)
        if apply_column.button("Apply changes", key="apply", type="primary", width="stretch"):
            count = session.apply(old, new, field_name)
            session.notices.append(f"Replaced {count:,} occurrences. Download the updated file when you're ready.")
            st.rerun()
        if cancel_column.button("Cancel preview", key="cancel_preview", width="stretch"):
            session.pending = None
            st.rerun()
    if st.button("Undo last replacement", key="undo", disabled=session.undo_state is None, width="stretch"):
        session.undo()
        session.notices.append("Last replacement undone.")
        st.rerun()


def render_library(session):
    st.subheader("Your references")
    query = st.text_input("Search authors", key="author_query", placeholder="Try a first or last name")
    case_sensitive = st.checkbox("Match author capitalization", key="author_case")
    entries = (find_entry_by_author(session.database, query.strip(), case_sensitive)
               if query.strip() else session.database.entries)
    st.caption(f"Showing {len(entries):,} of {len(session.database.entries):,} references")
    if not entries:
        st.info("No authors match your search.")
        return
    st.dataframe(entry_rows(entries), hide_index=True, width="stretch", height=400)
    with st.expander("Inspect a reference"):
        index = st.selectbox("Reference", range(len(entries)), key="entry_detail",
                             format_func=lambda index: f"{entries[index]['ID']} — {entries[index].get('title', 'Untitled')}")
        st.dataframe([
            {"Field": key, "Value": display_value(value)}
            for key, value in entries[index].items()
        ], hide_index=True, width="stretch")


def main():
    st.set_page_config(page_title="bibhelp · Bibliography editor", page_icon="📚", layout="wide")
    if "bibliography" not in st.session_state:
        st.session_state.bibliography = WebSession()
    session = st.session_state.bibliography
    render_sidebar(session)
    st.title("Bring your bibliography into order.")
    st.write("Browse references, tidy up text, and take your updated BibTeX file with you.")
    for message in session.notices:
        st.success(message)
    session.notices.clear()
    if session.database is None:
        st.info("Upload a .bib file in the sidebar, or choose “Try a sample” to explore.")
        columns = st.columns(3)
        for column, title, description in zip(columns,
                ["01 · Open", "02 · Refine", "03 · Download"],
                ["Load up to 5 MB or 5,000 references.",
                 "Search authors and preview text replacements.",
                 "Save an edited copy for your next paper."]):
            with column.container(border=True):
                st.subheader(title)
                st.write(description)
        return
    summary, download = st.columns([3, 1])
    with summary:
        st.text(session.filename)
        st.caption(f"{len(session.database.entries):,} references · " +
                   ("Edited or normalized in this session" if session.modified else "Ready to edit"))
    with download:
        filename, contents = session.download()
        st.download_button("Download .bib", data=contents, file_name=filename,
                           mime="application/x-bibtex", key="download", type="primary",
                           on_click="ignore", width="stretch")
    st.divider()
    library, editor = st.columns([3, 2], gap="large")
    with library:
        render_library(session)
    with editor:
        render_editor(session)


if __name__ == "__main__":
    main()
