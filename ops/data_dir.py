"""Publish a fully prepared data directory without modifying an existing instance."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def new_data_dir(target):
    target = Path(target).resolve()
    if target.exists():
        raise FileExistsError(f"Destination already exists: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".tongke-staging-", dir=target.parent) as temporary:
        staging = Path(temporary) / "data"
        staging.mkdir()
        yield staging
        if target.exists():
            raise FileExistsError(f"Destination already exists: {target}")
        staging.rename(target)
