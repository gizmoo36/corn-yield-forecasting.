"""Run the primary model once per seed with shared input staging."""
import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--input-dir", default="data/inputs")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/seeds"))
    parser.add_argument("--work-dir", default="outputs/work")
    parser.add_argument("--test-years", type=int, nargs="+")
    parser.add_argument("--doys", type=int, nargs="+")
    parser.add_argument("--jobs", type=int, default=-1)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if len(set(args.seeds)) != len(args.seeds) or min(args.seeds) < 0:
        parser.error("Use distinct, nonnegative seed values.")
    for seed in args.seeds:
        out = args.output_dir / f"seed_{seed}"
        cmd = [sys.executable, str(Path(__file__).with_name("train.py")),
               "--input-dir", args.input_dir, "--work-dir", args.work_dir,
               "--output-dir", str(out), "--seed", str(seed), "--trees", "200",
               "--jobs", str(args.jobs)]
        for flag, values in [("--test-years", args.test_years), ("--doys", args.doys)]:
            if values:
                cmd += [flag, *map(str, values)]
        print(subprocess.list2cmdline(cmd), flush=True)
        if not args.dry_run:
            subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
