"""Restore verified project archives using the Python standard library."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DIGESTS = {
    "inputs": "0fb31ff95257966421f5d3702cf262782f920abc0361f57e04e61c57695c8699",
    "exports": "f5f7facb459f95a406581a3e62878cdaba6d042d63338f73904f0a04eff8355f",
    "reference": "b2f4d45260108bae73f7f2607c61ad11a25bff437e1f7fdbe7753762ed1c804f",
}
GROUPS = {
    "inputs": ("inputs", "exports"),
    "exports": ("exports",),
    "reference": ("reference",),
    "dual": ("inputs", "exports", "dual"),
    "all": (*DIGESTS, "dual"),
}


def restore_dual(check_only):
    """Add only the holdout bundles required by the paired dashboard run."""
    folder = HERE / "dual"
    files = json.loads((folder / "sha256.json").read_text(encoding="utf-8"))
    base = ROOT / "data" / "inputs"
    if len(files) != 33:
        raise SystemExit("Expected 33 external test bundles.")
    for name, expected in files.items():
        path = base / name
        if path.resolve().parent != base.resolve() or not name.startswith("CornTest_"):
            raise SystemExit(f"Invalid holdout filename: {name}")
        data = gzip.decompress((folder / (name + ".gz")).read_bytes())
        if hashlib.sha256(data).hexdigest() != expected:
            raise SystemExit(f"Holdout checksum mismatch: {name}")
        if not check_only:
            if path.exists():
                if path.read_bytes() != data:
                    raise SystemExit(f"Keeping your existing file. Resolve the conflict at {path}")
            else:
                with path.open("xb") as target:
                    target.write(data)
    print(f"Verified {len(files)} dual-model holdouts. The runner supplies the three 2023 rebuilt masks.")


def restore(group, check_only=False):
    if group == "dual":
        return restore_dual(check_only)
    parts = sorted((HERE / group).glob("part-*"))
    payload = b"".join(p.read_bytes() for p in parts)
    if hashlib.sha256(payload).hexdigest() != DIGESTS[group]:
        raise SystemExit(f"Missing or changed {group} parts. Download all parts again.")
    base = {"inputs": ROOT, "exports": ROOT / "data/inputs", "reference": ROOT / "work"}[group]
    with ZipFile(io.BytesIO(payload)) as archive:
        if archive.testzip() is not None:
            raise SystemExit(f"Damaged {group} archive.")
        entries = archive.infolist()
        if group == "inputs":
            # The original three-table package includes an obsolete setup note.
            entries = [item for item in entries if item.filename != "data/INPUTS.md"]
        print(f"Verified {group} archive with {len(entries)} files.")
        if check_only:
            return
        pending = []
        for entry in entries:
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
        print(f"Restored {len(pending)} {group} files. Identical files were skipped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=GROUPS, nargs="?", default="inputs",
                        help="dual restores the 71 original CSVs and 33 additional holdouts for the dashboard. inputs restores just the original set.")
    parser.add_argument("--check", action="store_true", help="Verify archive checksums without writing files")
    args = parser.parse_args()
    for group in GROUPS[args.group]:
        restore(group, args.check)
