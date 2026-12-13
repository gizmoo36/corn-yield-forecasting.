"""Offline checks for both model input readers and dashboard seed aggregation."""
import csv
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("atlas", ROOT / "dashboard/build.py")
atlas = importlib.util.module_from_spec(spec)
spec.loader.exec_module(atlas)


class Workflow(unittest.TestCase):
    def test_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            inputs = root / "inputs"
            inputs.mkdir()
            names = [f"same_year_{y}" for y in range(2021, 2025)]
            names += ["2024_PREVIOUS_CDL", "2024_STUDY_JULY", "2024_CLEAN_REBUILT_JULY"]
            for name in names:
                year = name[-4:] if name.startswith("same") else name[:4]
                (inputs / f"Corn_MODIS_{name}.csv").write_text(
                    "GEOID,year,date,NDVI,EVI_scaled,EVI2,NDMI,NDWI,NIRv,GCI\n"
                    f"19001,{year},{year}-08-28,0.6,0.5,0.4,0.3,0.2,0.1,2\n")
            for model in ("train", "full_season"):
                cmd = [sys.executable, str(ROOT / "model" / f"{model}.py"),
                       "--input-dir", str(inputs), "--check-inputs-only",
                       "--test-years", "2024", "--doys", "241"]
                result = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_seed_aggregation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for seed in (42, 43):
                run = root / f"seed_{seed}"
                run.mkdir()
                file = run / "county_predictions.csv"
                with file.open("w", newline="") as out:
                    w = csv.writer(out)
                    w.writerow("year doy FIPS training_mask testing_mask yield_bu_acre predicted_yield".split())
                    w.writerow([2024, 241, "19001", "SAME_YEAR_CDL", "STUDY", 184, seed + 140])
            self.assertEqual(atlas.read_predictions(root)[2024][241]["STUDY"]["19001"], [184, 182.5])
            with file.open("a") as out:
                out.write("2024,241,19001,SAME_YEAR_CDL,STUDY,184,183\n")
            with self.assertRaises(ValueError):
                atlas.read_predictions(root)


if __name__ == "__main__":
    unittest.main()
