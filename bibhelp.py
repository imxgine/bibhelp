"""Interactive entry point for bibhelp."""

from bib_commands import BibHelp


def main():
    app = BibHelp()
    print("bibhelp edits BibTeX bibliographies. Type 'help' to start.")
    while True:
        try:
            if not app.execute(input("BH> ")):
                return 0
        except KeyboardInterrupt:
            print("\nCommand interrupted. Use 'exit' to quit.")
        except EOFError:
            print()
            if app.dirty:
                try:
                    recovery = app.save_recovery()
                except OSError as error:
                    print(f"Could not save unsaved changes: {error}")
                    return 1
                print(f"Input closed. Unsaved changes saved to {recovery}")
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
