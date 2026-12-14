# Mean versus expanding trend · 2022–2025

[Explore county forecasts](https://gizmoo36.github.io/corn-yield-forecasting./) · [Download the offline dashboard](https://gizmoo36.github.io/corn-yield-forecasting./?download=1) · [Reproduce the run](../../SETUP.md#published-comparison)

At DOY 273 with Our ICDL, the expanding trend made 104–128 more forecasts per year. Among counties scored under both rules, the strict mean had lower RMSE in 2022 and 2023, and the trend had lower RMSE in 2024 and 2025. The additional counties are excluded from those paired scores.

| Year | Mean forecasts | Trend forecasts | Extra with reported yield | Shared scored | Mean R² | Trend R² | Mean RMSE | Trend RMSE |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022 | 861 | 989 | 70 | 781 | 0.886 | 0.870 | 13.51 | 14.40 |
| 2023 | 880 | 993 | 59 | 751 | 0.851 | 0.848 | 13.53 | 13.64 |
| 2024 | 887 | 991 | 31 | 667 | 0.841 | 0.849 | 13.69 | 13.34 |
| 2025 | 890 | 994 | 23 | 624 | 0.810 | 0.825 | 13.02 | 12.51 |

RMSE is in bu/acre. Each model trains on its own eligible county-years. Differences therefore reflect training coverage as well as the historical rule. Counties must have a reported yield and forecasts from all scheduled masks to be scored. The dashboard’s “Download counties” button exports the selected forecasts, observations, errors and individual seed predictions.

## Tables

- [Paired ensemble scores and coverage](baseline_comparison.csv): each year, checkpoint and test mask. Deltas are trend minus mean. [Individual seed scores](paired_seed_scores.csv) use the same shared counties.
- [State history coverage](state_history_coverage.csv): the denominator is all mapped counties in each state. Eligibility alone does not guarantee a forecast.
- [Feature ranking](feature_study_ranking.csv) and [date-level scores](feature_study_by_date.csv): 19 labeled feature sets and ten seeds. Each year and mask uses counties scored on all available study dates (161, 193, 225, 257, 273; ICDLs start at 193). The ranking averages year–date scores equally. Use `shared` to match both rules or `own` for each rule’s eligible evaluation set. History-free variants predict yield directly. The two equivalent no-soil specifications share a fit.
- [Mean](mean/) and [trend](trend/): metrics, validation reports, training audits, predictor gain, seed scores and input provenance. Audit paths have been shortened to filenames. The three rebuilt 2023 ICDL exports are verified against the archives embedded in the [runner](../../model/corn_yield_dual_figures.py).
- [Run settings and checksums](run.json): the precise dashboard and model source versions. Working files, checkpoints, and duplicate copies of the input data are omitted.

Final CDL is a hindsight reference. Weather is retrospective. Coverage and forecast performance do not establish crop classification accuracy or historical release timing.
