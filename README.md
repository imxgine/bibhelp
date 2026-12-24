**[Open the website →](https://bibparse.streamlit.app/)**

Upload a .bib file, search references, preview text replacements,
and download your edited bibliography. No installation required.

# bibhelp

A web and terminal tool for loading, searching, editing, and saving BibTeX bibliographies.
The full installation requires Python 3.11 or newer (tested with Python 3.13).

## Setup and run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Open the local address printed by Streamlit (normally http://localhost:8501).
The web app lets you:

- Upload a `.bib` file, or try the included fictional sample bibliography.
- Browse a table, inspect individual references, and search authors.
- Preview replacements in all editable fields or one selected field, then apply
  or cancel. Editing the replacement inputs invalidates an older preview.
- Undo the last replacement and download an edited `.bib` file.

Each browser session has its own bibliography. Uploaded files and generated
downloads stay in server memory; the application does not write them to disk or
share them through a global cache. This is server-side processing, not browser-only
processing. Sessions are temporary: download your edits before refreshing,
closing the tab, or leaving the app idle. Replacing the current bibliography
requires an acknowledgment. Clicking download does not prove that the browser
saved the file, so it does not remove this acknowledgment.

Uploads are limited to 5 MB and 5,000 entries. Replacement applies to the whole
bibliography even when author search hides some entries. Journal uppercasing is
optional. Reference keys, types, and cross-references cannot be replaced.

## Deploy the website for free

1. Create a **separate GitHub repository for this project**. For the web app, include
   `app.py`, `web_session.py`, `util.py`, `requirements.txt`,
   `.streamlit/config.toml`, and `examples/demo.bib`. Include this README, and add
   the other Python files and tests if you also want to share the terminal tool.
   Virtual environments and uploaded bibliographies are not deployment files.
2. Sign into [Streamlit Community Cloud](https://share.streamlit.io/) with GitHub.
3. Choose **Create app**, select your repository and branch, and use `app.py` as
   the entry point. Choose Python 3.13 in the advanced settings.
4. Deploy and share the provided `*.streamlit.app` URL. Later commits to the
   selected branch update the app. No application secrets or database are needed.

See the [official deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy).
Free hosting has resource limits and may put inactive apps to sleep. Session data
is not persistent across server restarts. This repository prepares the app for
hosting; running it locally does not publish it online.

## Terminal version

With the virtual environment activated, run `python bibhelp.py`.
At the `BH>` prompt:

```text
read example_small.bib
print -n 3
find_by_author karatsuba
replace {old phrase} {new phrase} --field title --preview
replace {old phrase} {new phrase} --field title
write "edited references.bib"
exit
```

The second replacement previews the changes and asks before applying them. A preview
alone never modifies data. Use `help` to see all commands. Commands accept extra
whitespace, single/double quoted arguments, and the original `{phrase}` syntax.
Use `""` as the replacement to delete text. Backslashes in LaTeX are preserved;
inside quotes, a backslash before the matching quote escapes that quote.

## Behavior and safeguards

- `read` replaces the loaded bibliography only after a successful read. It asks
  before discarding unsaved changes. Errors leave the current data intact.
- Loading normalizes author/editor names and page ranges. Journal capitalization
  stays unchanged unless you run `read file.bib --uppercase-journals`. Changes to
  normalized field values are marked unsaved. The parser also lowercases entry
  types and field names, and expands string macros such as month abbreviations.
  Nonstandard entry types are retained. This is not a byte-for-byte formatting editor.
- Author search ignores case by default; add `--case-sensitive` for exact casing.
- Replacement is case-sensitive and counts individual text occurrences. It includes
  author and editor names. `--field title` restricts it to one field; omitting the
  option searches all editable entry fields. Citation IDs, entry types, and reference
  fields (`crossref`, `xref`, `related`, `entryset`, `xdata`) are protected. Comments,
  preambles, and string definitions are not edited by the replacement command.
- `write` asks before overwriting an existing file. It serializes a deep copy,
  sorts entries by type/author/year, and replaces the destination atomically, so
  a failed write does not truncate the previous file or modify the loaded data.
- `exit` asks before discarding unsaved changes. Confirmation defaults to **No**.
  Ctrl+C cancels the current command. If input closes (Ctrl+D or the end of piped
  input), unsaved changes go to a uniquely named `bibhelp-recovery-*.bib` file in
  the current directory; the program prints its path. If recovery cannot be
  written, it reports the error and exits with a nonzero status.

## Tests

```sh
python -m unittest discover -s tests -v
```

`app.py` contains the web interface and `web_session.py` holds per-visitor editing
state. `bibhelp.py` contains the terminal entry point, `bib_commands.py` manages
terminal commands, and `util.py` implements shared bibliography operations.
The tests include Streamlit upload/search/preview/apply/undo flows, separate
sessions, invalid uploads, exports, and the terminal regression tests.
Importing the modules does
not start the prompt. The old `cmd.py` was renamed to avoid shadowing Python's
standard-library `cmd` module.
