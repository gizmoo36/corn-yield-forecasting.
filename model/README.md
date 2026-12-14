# Fit and evaluate the yield model

## Published dual-baseline runner

[`corn_yield_dual_figures.py`](corn_yield_dual_figures.py) runs both historical rules, five binary test masks and the feature study. Use [the paired setup](../SETUP.md#published-comparison) and [results guide](../results/dualfig_6bca7e675c58dd12/). The checklist below covers the older standalone comparisons.

## Input checklist

From the repository root, run `python resources/restore.py inputs` to restore the 71 study CSVs for the two main scripts. See the [export manifest](../resources/exports/manifest.csv) for file hashes.

Keep one consistent set of CSVs under `data/inputs` or supply `--input-dir`. The model scans subfolders and ZIPs. Keep results, unrelated ZIPs and older conflicting exports outside this directory.

| Expected file | Study coverage |
| --- | --- |
| `Corn_MODIS_same_year_YYYY.csv` | 2008–2025, one per year. `Corn_MODIS_YYYY_FINAL_CDL.csv` is an accepted alias. |
| `Corn_MODIS_YYYY_PREVIOUS_CDL.csv` | 2021–2025, one per evaluation year |
| `Corn_MODIS_YYYY_STUDY_MONTH.csv` | 2021–2025, JUNE, JULY and AUGUST |
| `Corn_MODIS_YYYY_CLEAN_REBUILT_MONTH.csv` | 2022–2025, JUNE, JULY and AUGUST |
| `CornBelt_PRISM_Weather_YYYY.csv` | 2008–2025, wide tables with fields such as `ppt_DOY_241` |
| `corn_yield_with_2025_MICHIGAN_ADDED.csv` | One USDA NASS survey export, annual county corn grain yields in bu/ac |
| `CornBelt_SoilGrids_AWC.csv` | FIPS or GEOID, `AWC_0_100_mm_crop` and `AWC_0_100_mm_all` |
| `CornBelt_SoilGrids_SOC_CEC.csv` | FIPS or GEOID and exactly 20 `CEC_*` columns |

Use the original NASS field names, including State ANSI and County ANSI. The model checks MODIS years, dates and any timing fields supplied. Keep missing observations blank. Do not scale vegetation twice.

## Choose a model

| Script | Holdouts | Checkpoints | Intended use |
| --- | --- | --- | --- |
| `train.py` | 2021–2025 | Six dates from 193 through 273 | Main crop-mask comparison |
| `full_season.py` | 2022–2025 | 14 dates from 65 through 273 | Early CDL-only baseline followed by ICDL comparisons and an optional figure dossier |

Both use 200 trees and seed 42 by default. The original models retain their feature definitions, including the calendar year. For a full run, use a fresh output folder and a dedicated work directory. The model may rebuild its staged data inside the work directory.

```sh
python model/train.py --check-inputs-only
python model/train.py --work-dir outputs/work --output-dir outputs/main
python dashboard/build.py --results outputs/main
```

For all 14 dates, use `python model/full_season.py --work-dir outputs/work_full --output-dir outputs/full`. Add `--no-dossier` to skip the reference-based figures. The two designs have different holdouts and early-season coverage, so compare only matching cells.

Inspect `training_audit.csv`, `input_modis_audit.csv`, `run_config.json`, `county_predictions.csv`, `model_comparison_metrics.csv` and `feature_importance/feature_importance.csv`. The paired control tables compare ICDLs with the previous CDL. Keep the seed, cohort size and evaluation year with each reported metric.

## Optional analysis

The following commands show a three-seed example. Use a consistent set of years and checkpoints and one fresh seed directory per experiment. Three seeds illustrate the workflow only.

```sh
python model/run_seeds.py --seeds 42 43 44
python model/analysis/aggregate_seeds.py --seeds-dir outputs/seeds --output-dir outputs/seed_summary
python model/analysis/run_stat_tests.py --pred-file outputs/seeds/seed_42/county_predictions.csv --output-dir outputs/statistics
python model/analysis/run_oat_sweep.py --model model/train.py --input-dir data/inputs --work-dir outputs/oat_work --out-root outputs/oat --baseline-trees 200 --sweep trees --levels -25 -10 10 25 --scenario STUDY --dry-run
python model/analysis/plot_analysis.py --demo --outdir outputs/synthetic_figures
```

Remove `--dry-run` to fit sensitivity variants. The gallery demo uses synthetic data. Review the assumptions and scenario labels of the original V5 plotting routines before using them with current results. Seed variability and variation across counties answer different questions.

## Historical V5 experiments

`experiments/` isolates the older dual-training comparison and ablations from `final_model`. These scripts use 500 trees and additionally need prior-year CDL exports throughout the historical training period. Use a separate `data/v5_inputs` directory. Review the planned subset with `python model/experiments/run_ablation.py --dry-run`. Remove that flag to run the five variants, or add `--full` to select all V5 years and dates. The main workflow does not need these experiments.
