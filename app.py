"""Entry point of the installed Nabra.exe (PyInstaller bundles this file): Nabra itself, or with --settings its
settings window. Run from the code, start nabra.py and settings.py directly instead."""
import sys

if __name__ == "__main__":
    if "--settings" in sys.argv:
        import settings
        settings.main()
    else:
        import nabra
        nabra.main()
