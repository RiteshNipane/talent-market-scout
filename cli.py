"""Compatibility entry point for existing demo commands."""

from talent_scout.cli import drive, main, save_run

__all__ = ["drive", "main", "save_run"]

if __name__ == "__main__":
    main()
