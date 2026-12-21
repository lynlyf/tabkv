"""Module entrypoint enabling `python -m tabkv`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
