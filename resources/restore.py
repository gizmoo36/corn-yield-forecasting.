"""Restore verified project archives using the Python standard library."""
import argparse
import hashlib
import io
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DIGESTS = {
    "inputs": "0fb31ff95257966421f5d3702cf262782f920abc0361f57e04e61c57695c8699",
    "reference": "b2f4d45260108bae73f7f2607c61ad11a25bff437e1f7fdbe7753762ed1c804f",
}


def restore(group, check_only=False):
    payload = b"".join(p.read_bytes() for p in sorted((HERE / group).glob("part-*")))
    if hashlib.sha256(payload).hexdigest() != DIGESTS[group]:
        raise SystemExit(f"Missing or changed {group} parts. Download all parts again.")
    base = ROOT if group == "inputs" else ROOT / "work"
    with ZipFile(io.BytesIO(payload)) as archive:
        if archive.testzip() is not None:
            raise SystemExit(f"Damaged {group} archive.")
        print(f"Verified {group} archive with {len(archive.namelist())} entries.")
        if check_only:
            return
        pending = []
        for entry in archive.infolist():
            path = base / entry.filename
            if not path.resolve().is_relative_to(base.resolve()):
                raise SystemExit(f"Invalid path in archive: {entry.filename}")
            if path.exists():
                if path.read_bytes() != archive.read(entry):
                    raise SystemExit(f"Keeping your existing file. Resolve the conflict at {path}")
            else:
                pending.append((entry, path))
        for entry, path in pending:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as target:
                target.write(archive.read(entry))
        print(f"Restored {len(pending)} files under {base}. Identical files were skipped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=["inputs", "reference", "all"], nargs="?", default="inputs")
    parser.add_argument("--check", action="store_true", help="Verify checksums without writing files")
    args = parser.parse_args()
    for group in DIGESTS if args.group == "all" else [args.group]:
        restore(group, args.check)
