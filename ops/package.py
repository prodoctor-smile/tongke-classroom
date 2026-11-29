"""Assemble the formal backend, native browser modules and local operations tools."""
import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
MODULES = ("auth", "capture", "classrooms", "core", "files", "learning", "transcripts")
DOCUMENTS = (
    "docs/API_CONTRACT.md", "docs/TECHNICAL_PLAN.md", "docs/release/local-deployment.md",
    "backend/capture/INTEGRATION.md",
)


def files():
    for name in MODULES:
        module = ROOT / "backend" / name
        yield from (path for path in module.glob("*.py")
                    if not path.name.startswith("test_") and path.name != "fixtures.py")
        yield from (module / "migrations").glob("*.sql")
    for name in ("index.html", "styles.css", "serve.py"):
        yield ROOT / "web" / name
    yield from (ROOT / "web/src").glob("*.js")
    yield from (ROOT / "ops").glob("*.py")
    yield ROOT / "ops/local.example.json"
    yield from (ROOT / name for name in DOCUMENTS)


def build(destination):
    destination = Path(destination).resolve()
    entries = {path.relative_to(ROOT).as_posix(): path.read_bytes() for path in files()}
    manifest = "".join(f"{sha256(data).hexdigest()}  {name}\n"
                       for name, data in sorted(entries.items()))
    entries["SHA256SUMS.txt"] = manifest.encode("utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "x") as archive:
        for name, data in sorted(entries.items()):
            entry = ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with destination.open("rb") as archive:
        return sha256(archive.read()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        digest = build(args.destination)
    except OSError as error:
        parser.exit(1, f"{error}\n")
    print(f"{digest}  {args.destination.resolve()}")


if __name__ == "__main__":
    main()
