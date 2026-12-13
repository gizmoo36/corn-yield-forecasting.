# Export county inputs

These are JavaScript programs for the [Earth Engine Code Editor](https://code.earthengine.google.com/). Run them separately. Use the console to check asset access, then start the export tasks in **Tasks**. Download model CSVs from Drive to `data/inputs`. Keep audit tables in a separate location.

| File | Configuration | Exports |
| --- | --- | --- |
| [cdl.js](cdl.js) | Starts with 2025. Edit `CUSTOM_CDL` for the intended 2025 map. Set `YEARS` to the full 2008–2025 list in the file for production. | Annual same-year history and previous-year controls for 2021–2025 |
| [icdl.js](icdl.js) | Replace `ASSET_ROOT`, check `OUR_ASSETS` and `PUBLISHED_ASSETS`, codes and mask availability. Keep `EXPORT_ANNUAL_CDL = false` and `HISTORY_YEARS = []` when using `cdl.js`. | 15 published and 12 rebuilt monthly CSVs plus audits |
| [prism.js](prism.js) | Check `START_YEAR` and `END_YEAR`, initially 2008–2025. | One county weather table per year, using 16-day trailing windows |

The monthly script assumes the published 2022 product uses archived 10 m tiles. Other published years use 30 m CropSmart inputs. Confirm tile coverage, especially the 2022 July and August entries. The saved 2023 rebuilt names differ from the later `_CLEAN_REBUILT` convention. Verify those names and coverage against your actual assets before comparing years. No rebuilt 2021 layer is expected.

The MODIS scripts use MOD13Q1 and MOD09A1, seven vegetation indices and 14 checkpoints from DOY 65 to 273. Keep the same completed-period rule, scaling and release-lag assumption across exports. Zero lag is an assumption. These historical products do not establish the date on which a real-time forecaster could access each observation.

The [model checklist](../model/README.md) also requires inputs from USDA NASS and SoilGrids. These scripts do not export those tables.
