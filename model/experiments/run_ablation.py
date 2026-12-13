"""Portable version of final_model's two V5 ablation drivers."""
import argparse
from pathlib import Path
import subprocess
import sys


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input-dir", default="data/v5_inputs")
    p.add_argument("--output-dir", type=Path, default=Path("outputs/v5/ablation"))
    p.add_argument("--full", action="store_true", help="Use every V5 year and checkpoint")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    here = Path(__file__).resolve().parent
    root = a.output_dir
    scope = [] if a.full else ["--test-years", "2022", "2024", "--doys", "225", "257"]
    commands = []
    for variant in ("none", "weather", "soil", "anomaly", "veg_only"):
        commands.append([sys.executable, str(here / "corn_yield_model_V5_ABLATION.py"),
                         "--input-dir", a.input_dir, "--work-dir", str(root / "work"),
                         "--output-dir", str(root / variant), "--seed", "42",
                         "--trees", "500", "--ablate", variant, *scope])
    commands.append([sys.executable, str(here / "ablation_summary.py"),
                     "--ablation-dir", str(root), "--outdir", str(root / "figs")])
    if root.exists() and any(root.iterdir()) and not a.dry_run:
        p.error("Choose a fresh --output-dir for this experiment.")
    for cmd in commands:
        print(subprocess.list2cmdline(cmd), flush=True)
        if not a.dry_run:
            subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
