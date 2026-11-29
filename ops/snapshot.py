"""Back up or restore SQLite and the private file tree while Tongke is stopped."""
import argparse
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3

from .data_dir import new_data_dir


DATABASE_NAME = "tongke.sqlite3"


def snapshot(source, target):
    source, target = Path(source).resolve(), Path(target).resolve()
    if source.is_relative_to(target) or target.is_relative_to(source):
        raise ValueError("Source and destination must be disjoint directories")
    database = source / DATABASE_NAME
    if not database.is_file():
        raise FileNotFoundError(database)
    uri = database.as_uri() + "?mode=ro"
    with new_data_dir(target) as staging:
        with closing(sqlite3.connect(uri, uri=True)) as original, closing(
            sqlite3.connect(staging / DATABASE_NAME)
        ) as copy:
            original.backup(copy)
            if copy.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Database integrity check failed")
        files = source / "files"
        if files.exists():
            shutil.copytree(files, staging / "files")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        snapshot(args.source, args.destination)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"{args.action}: {error}\n")
    print(f"{args.action}: {args.destination.resolve()}")


if __name__ == "__main__":
    main()
