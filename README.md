# Corn Belt yield forecasting

How does the choice of corn mask change county yield forecasts during the growing season? This project tests earlier CDL maps, monthly in-season crop maps and final CDL maps on matched counties across 12 U.S. Corn Belt states. Yield is measured in bushels per acre.

**[Launch interactive dashboard](https://gizmoo36.github.io/corn-yield-forecasting./)** · [Download the offline HTML (49 MiB)](https://gizmoo36.github.io/corn-yield-forecasting./?download=1)

Explore county forecasts for 2022–2025. Pick a year and forecast date, then hover over a county to see its yield error in bushels per acre. Choose **Model comparisons** to compare the five binary corn masks from day 193 onward, or **Seed comparison** to inspect the ten individual runs.

This dashboard shows a saved 10-seed ensemble (200 trees per seed). Each county needs at least three reported yields in the prior five years. Scores use counties with reported yields and forecasts for every mask available on that date. Final CDL is a hindsight benchmark. The example below is a separate study.

For an offline copy from a local checkout, run `python docs/restore.py` from the repository root and open `outputs/corn_yield_10seed_binary.html`. The seven compressed files under `docs/` contain the complete dashboard.

## Try the project

Start with the [Windows setup guide](SETUP.md) or run this command from the repository root with Python 3.12. The example needs only the Python standard library and opens offline in a browser.

```sh
python dashboard/build.py --demo
```

Open `outputs/example.html`. The example uses saved 2022–2025 predictions to compare direct yield, trend plus anomaly and trend alone. All three used the final CDL as a hindsight reference. To compare masks, supply your model results instead.

## Workflow

| Stage | Start here | Result |
| --- | --- | --- |
| 1. [ICDL creation](icdl_creation/README.md) | `icdl_creation/create.py` and `mosaic.py` | June, July and August corn masks at 30 m |
| 2. [Earth Engine extraction](modis_extraction/README.md) | `cdl.js`, `icdl.js` and `prism.js` | County vegetation and weather CSVs |
| 3. [Yield model](model/README.md) | `model/train.py` | Forecasts, metrics, feature importance and audits |
| 4. [Dashboard](dashboard/README.md) | `dashboard/build.py` | One offline HTML file with maps and county comparisons |

The repository includes the study inputs. Start at stage 3 to reproduce the main analysis. Stages 1 and 2 are for rebuilding masks or generating new exports.

## Restore data and original scripts

Run `python resources/restore.py inputs` to put all 71 main-model CSVs in `data/inputs/`. These include 50 MODIS exports, 18 PRISM weather tables, one NASS yield table and two SoilGrids tables. Use `python resources/restore.py all` to include the original branch snapshots under `work/corn-yield-reference/`. See [resources](resources/README.md) for the [export manifest](resources/exports/manifest.csv) and restore options.

## Run a first comparison

Install the model dependencies in a clean environment. See [the input checklist](model/README.md) before running the two model commands. All paths can point to existing data outside this repository.

```sh
python -m pip install -r requirements.txt
python model/test_workflow.py
python resources/restore.py inputs
python model/train.py --input-dir data/inputs --test-years 2024 --doys 241 --check-inputs-only
python model/train.py --input-dir data/inputs --test-years 2024 --doys 241 --trees 200 --seed 42 --work-dir outputs/work --output-dir outputs/quick
python dashboard/build.py --results outputs/quick
```

Open `outputs/atlas.html`. The check inspects MODIS inputs and timing metadata. Fitting also needs NASS yields, PRISM weather and both SoilGrids tables. A successful file check alone cannot establish spatial coverage or historical publication dates.

## Study design

The main model fits a 200-tree XGBoost regressor to yield deviations from a county trend. It uses historical final CDL observations from years before each holdout. Adding the county trend back produces the yield forecast. Each checkpoint uses one fitted model for all test masks.

| Test mask | Interpretation |
| --- | --- |
| `PREVIOUS_CDL` | Previous growing season's corn map, used as the control |
| `STUDY` | Published monthly ICDL, 2021–2025 |
| `CLEAN_REBUILT` | Rebuilt monthly ICDL, 2022–2025 |
| `FINAL_CDL` | Same-season final map, available in hindsight |

June masks enter on days 193 and 209, July masks on days 225 and 241, and August masks on days 257 and 273. These are forecast days of year, distinct from the month of the mask. Use matched years and counties for comparisons. Verify the **2023 rebuilt ICDL coverage** before drawing conclusions. PRISM is retrospective and actual historical release times remain unverified.

## Project history

This collection builds on [the original team repository](https://github.com/vvandavasi-source/corn-yield-prediction-ml) by the Kernel Kollectors, V. Vandavasi, L. Reeder and G. Tellez-Giron. See [source notes](SOURCES.md) for the branch revisions, supplemental files, datasets and changes. Generated runs, Earth Engine credentials and raster imagery stay outside version control.
