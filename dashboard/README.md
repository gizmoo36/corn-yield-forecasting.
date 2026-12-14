# Offline county explorer

For the [published dashboard](https://gizmoo36.github.io/corn-yield-forecasting./), run `python docs/restore.py` at the repository root, then open `outputs/corn_yield_dual_figures.html`. To regenerate it from training, use [the dual runner](../SETUP.md#published-comparison). The examples below are separate.

Run one command from the project root, then open the resulting HTML in a browser. Each file embeds its own maps and predictions. No server, credentials or internet connection are needed to view it.

```sh
python dashboard/build.py --demo
python dashboard/build.py --results outputs/main --output outputs/main.html
python dashboard/build.py --results outputs/seeds --output outputs/ensemble.html
```

The example in `outputs/example.html` uses archived final-CDL forecasts from the target comparison. It has 14 dates per year across 2022–2025. The second and third commands use your results. Select a state, year, day and mask. Click a county or use the county menu. The map shows predicted yield, observed yield, signed error or absolute error. The comparison table uses the intersection of available counties. The summary and download use the selected scenario.

The builder accepts `county_predictions.csv`, its containing folder or a directory of `seed_*` runs. It reads FIPS, year, doy, training_mask, testing_mask, predicted_yield and yield_bu_acre. Supply completed runs with identical settings except the seed. It averages predictions across runs and computes metrics on those means. Missing counties are gray. The error convention is prediction minus observed yield.

`dossier/` supports the separate full-season PDF. The reference ZIP contains boundaries and archived experiments used by the plotter. Its internal README identifies which figures use earlier results. Keep that ZIP in place for the offline map.
