# Corn Belt yield forecasting

**[Open the interactive dashboard](https://gizmoo36.github.io/corn-yield-forecasting./)** · [Download offline HTML (104 MiB)](https://gizmoo36.github.io/corn-yield-forecasting./?download=1) · [Results and CSVs](results/dualfig_6bca7e675c58dd12/) · [Model code](model/corn_yield_dual_figures.py)

Explore county corn yield forecasts across 12 states, 2022–2025. Choose a year, forecast date and test mask. Switch **Yield baseline** to compare two independently trained XGBoost models:

- **Strict 3-of-5 mean** averages the reported yields in the previous five calendar years, requiring at least three reports.
- **Expanding linear trend** fits a line to all prior reports since 2008, requiring at least three. Neither rule fills missing years.

Use **Coverage & baselines** to see where the trend adds forecasts. **Rule figures** compares state coverage, 19 feature sets and seasonal accuracy. Select shared counties for a paired comparison. The main scorecards instead use each rule’s own scored set. **Saved experiments** are earlier studies.

### Reproduce the published run

From the repository root with Python 3.12, run:

```sh
python -m pip install -r requirements.txt
python resources/restore.py dual
python model/corn_yield_dual_figures.py --input-dir data/inputs --rank-seeds 10 --jobs -1
```

The runner writes `model/corn_yield_dual_figures.html` and a copy with the tables under `data/yield_model_results/dualfig_*/`. Both the forecast ensemble and the feature study use seeds 42–51 with 200 trees per fit. The command uses all available XGBoost threads. See [setup and recovery](SETUP.md).

To open the saved study without training, run `python docs/restore.py` and open `outputs/corn_yield_dual_figures.html`. The 14 compressed parts in `docs/` restore the original HTML with a SHA-256 check. The [earlier mean-only version](https://github.com/gizmoo36/corn-yield-forecasting./tree/39becaf029d29f597a0053d192debb6bd1534721) remains available.

### Study design

Training uses historical final CDL observations before the holdout year. Each model predicts the deviation from its county baseline, then adds that baseline back. The predictors include calendar year, county yield history, MODIS vegetation and anomalies, PRISM weather and soil variables. At each forecast date, one fit per seed per rule serves every available binary test mask.

The three annual masks (previous year, two years prior, and final CDL in hindsight) cover 14 dates from DOY 65 to 273. Our ICDL and published ICDL enter at DOY 193. June maps serve DOYs 193 and 209, July maps 225 and 241, and August maps 257 and 273. The runner verifies the three embedded 2023 rebuilt ICDL archives before fitting. PRISM is retrospective; the timing checks do not establish historical release dates.

## Earlier workflows

The examples below use the earlier scripts and separate demo data. Use the commands above for the published dual-baseline dashboard.

### Try the demo

Start with the [Windows setup guide](SETUP.md) or run this command from the repository root with Python 3.12. The example needs only the Python standard library and opens offline in a browser.

```sh
python dashboard/build.py --demo
```

Open `outputs/example.html`. The example uses saved 2022–2025 predictions to compare direct yield, trend plus anomaly and trend alone. All three used the final CDL as a hindsight reference. To compare masks, supply your model results instead.

### Workflow

| Stage | Start here | Result |
| --- | --- | --- |
| 1. [ICDL creation](icdl_creation/README.md) | `icdl_creation/create.py` and `mosaic.py` | June, July and August corn masks at 30 m |
| 2. [Earth Engine extraction](modis_extraction/README.md) | `cdl.js`, `icdl.js` and `prism.js` | County vegetation and weather CSVs |
| 3. [Yield model](model/README.md) | `model/train.py` | Forecasts, metrics, feature importance and audits |
| 4. [Dashboard](dashboard/README.md) | `dashboard/build.py` | One offline HTML file with maps and county comparisons |

The repository includes the study inputs. Start at stage 3 to reproduce the main analysis. Stages 1 and 2 are for rebuilding masks or generating new exports.

## Restore data and original scripts

Run `python resources/restore.py inputs` to put all 71 main-model CSVs in `data/inputs/`. These include 50 MODIS exports, 18 PRISM weather tables, one NASS yield table and two SoilGrids tables. Use `python resources/restore.py all` to include the original branch snapshots under `work/corn-yield-reference/`. See [resources](resources/README.md) for the [export manifest](resources/exports/manifest.csv) and restore options.

### Run a first comparison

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

## Project history

This collection builds on [the original team repository](https://github.com/vvandavasi-source/corn-yield-prediction-ml) by the Kernel Kollectors, V. Vandavasi, L. Reeder and G. Tellez-Giron. See [source notes](SOURCES.md) for the branch revisions, supplemental files, datasets and changes. Local work folders, Earth Engine credentials and raster imagery stay outside version control.
