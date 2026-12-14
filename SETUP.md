# Local setup

## Clone and test

Use Python 3.12. The GitHub name ends with a period, so the clone command gives the local folder a Windows-friendly name.

```powershell
git clone https://github.com/gizmoo36/corn-yield-forecasting..git corn-yield-forecasting
Set-Location corn-yield-forecasting
conda create -n corn-yield python=3.12 -y
conda activate corn-yield
python -m pip install -r requirements.txt
python model/test_workflow.py
python dashboard/build.py --demo
Start-Process outputs/example.html
```

The dashboard demo uses the standard library. It works without Earth Engine, local forecasts or a GPU.

## Published comparison

To view the saved results, run `python docs/restore.py` and open `outputs/corn_yield_dual_figures.html`. To train both baselines after installing the dependencies above:

```powershell
python resources/restore.py dual
python model/corn_yield_dual_figures.py --input-dir data/inputs --rank-seeds 10 --jobs -1 --check-inputs-only
python -u model/corn_yield_dual_figures.py --input-dir data/inputs --rank-seeds 10 --jobs -1
```

The check covers required MODIS sources and metadata; fitting also validates yield, weather and soil inputs. Use the same command and unchanged inputs to resume. For a lower CPU load, choose `--jobs 2` from the start. Omitting `--rank-seeds 10` reduces the feature study to seed 42. The main forecast ensemble still uses ten seeds.

To regenerate the dashboard from a completed local run, keep its ranking and checkpoint folders and use `python model/corn_yield_dual_figures.py --input-dir data/inputs --dashboard-only`. The saved results in this repository are for analysis, not a local training checkpoint.

## Prepare data for the earlier scripts

Run `python resources/restore.py inputs` at the project root. For the original source archive as well, use `python resources/restore.py all`. The restore command places 71 CSVs under `data/inputs/`. For an existing checkout with the original three tables, you can run `python resources/restore.py exports` to add just the 68 MODIS and PRISM tables. Keep the reference archive outside the input tree. The model recursively searches for CSVs and ZIPs and may encounter conflicting files if old runs are mixed with training data.

For an existing data directory, supply its path directly. For example, use this PowerShell command to check the MODIS files for a single forecast.

```powershell
python model/train.py --input-dir "D:\corn_yield\model_inputs" --test-years 2024 --doys 241 --check-inputs-only
```

Follow the [extraction guide](modis_extraction/README.md) to regenerate MODIS or PRISM exports. The [ICDL instructions](icdl_creation/README.md) cover the additional geospatial dependencies, Earth Engine access and grid template needed to produce new masks. Store credentials locally. Run the [model commands](README.md) from this directory once the [input checklist](model/README.md) is complete.
