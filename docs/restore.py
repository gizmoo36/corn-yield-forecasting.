"""Restore the self-contained dual-baseline 10-seed dashboard with the Python standard library."""
import gzip
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHA256 = '06c33a1c7bd92726da351fa6e5a0f595eb9dffc57c08e506dc95eb7843b8d962'


def main():
    packed = b''.join((HERE / f'dashboard.part{i:02d}').read_bytes() for i in range(14))
    html = gzip.decompress(packed)
    if sha256(html).hexdigest() != SHA256:
        raise ValueError('Dashboard checksum mismatch. Restore the matching parts.')
    dest = HERE.parent / 'outputs' / 'corn_yield_dual_figures.html'
    dest.parent.mkdir(exist_ok=True)
    if dest.exists() and sha256(dest.read_bytes()).hexdigest() != SHA256:
        raise FileExistsError(f'Move the different file at {dest} before restoring.')
    dest.write_bytes(html)
    print(dest)


if __name__ == '__main__':
    main()
