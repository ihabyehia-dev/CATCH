"""Allow python -m catch to behave like the catch console script."""

from catch.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
