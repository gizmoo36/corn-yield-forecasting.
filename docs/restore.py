"""Restore the self-contained 10-seed dashboard with the Python standard library."""
import gzip
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHA256 = 'e65377eacaf2cc214a5e78eace5f09cd6db597d3c73566bcec93857ec7be9b95'


def main():
    packed = b''.join((HERE / f'dashboard.part{i:02d}').read_bytes() for i in range(7))
    html = gzip.decompress(packed)
    if sha256(html).hexdigest() != SHA256:
        raise ValueError('Dashboard checksum mismatch. Restore the seven matching parts.')
    dest = HERE.parent / 'outputs' / 'corn_yield_10seed_binary.html'
    dest.parent.mkdir(exist_ok=True)
    if dest.exists() and sha256(dest.read_bytes()).hexdigest() != SHA256:
        raise FileExistsError(f'Move the different file at {dest} before restoring.')
    dest.write_bytes(html)
    print(dest)


if __name__ == '__main__':
    main()
