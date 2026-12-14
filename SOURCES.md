# Sources and changes

The [dual-baseline run](results/dualfig_6bca7e675c58dd12/) comes from the project’s completed 2022–2025 model run. The exact Python runner includes archived maps for the dashboard, historical experiments and corrected 2023 rebuilt ICDL county exports. The HTML and runner checksums are in the run record. The 33 additional holdout files in `resources/dual/` are compressed copies of the original inputs, verified against the run manifest.

This is a curated working copy of [vvandavasi-source/corn-yield-prediction-ml](https://github.com/vvandavasi-source/corn-yield-prediction-ml). The original BSE 509 team includes V. Vandavasi, L. Reeder and G. Tellez-Giron. Original contributions retain their attribution. No new license has been applied.

| Source | Material retained |
| --- | --- |
| [main, ff309b2](https://github.com/vvandavasi-source/corn-yield-prediction-ml/tree/ff309b249a765d77a630e8a173397c3969563c96) | 2021–2025 model, 2022–2025 full-season model from `icdl_files`, state mosaic builder, mask benchmark, annual MODIS and PRISM exporters |
| [final_model, e1004a2](https://github.com/vvandavasi-source/corn-yield-prediction-ml/tree/e1004a248954b89392d8fdc5c9fdfd185f14f962) | Seed aggregation, county statistics, sensitivity sweeps, plotting, V5 model, ablation engine and summary |
| Project author's saved files | Multi-year ICDL creator, complete 2021–2025 monthly exporter, dossier figure builder and its reference ZIP |

The [file manifest](sources.csv) lists original paths and SHA-256 checksums of the imported files and their working copies. `personal` identifies the author's supplemental files. The annual collector and weather program were distributed as Python filenames containing JavaScript. They now have `.js` extensions. Project IDs are configurable. The combined monthly exporter fills gaps in the older 2024-focused version.

The two main model scripts use project-relative default inputs and the full-season script locates its figure tools in `dashboard/dossier`. Existing model settings are preserved. The primary seed comparison uses same-year training on both sides. The statistics script selects this training protocol before matching counties. The default sensitivity reference is 200 trees. The standalone legacy V5 experiments retain their separate 500-tree protocol. New Python drivers handle seed runs and replace the two machine-specific PowerShell ablation drivers.

The offline explorer is a new implementation. Its `example.csv.gz` comes from `corn_yield_figures_and_code/saved_results/yield_target/predictions.csv.gz` inside the [original figure archive](https://github.com/vvandavasi-source/corn-yield-prediction-ml/blob/ff309b249a765d77a630e8a173397c3969563c96/icdl_files/corn_yield_figures_and_code.zip). County names are derived from the project's NASS survey export. FIPS is shown when the lookup lacks a name. The map uses U.S. Census Bureau 2023 cartographic boundaries in the dossier reference bundle. Original dashboard files are excluded.

## Data sources

- [USDA NASS Quick Stats](https://quickstats.nass.usda.gov/) for county corn grain yields
- [USDA NASS Cropland Data Layer](https://www.nass.usda.gov/Research_and_Science/Cropland/) and project-supplied monthly in-season masks
- [Earth Engine MOD13Q1](https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MOD13Q1) and [MOD09A1](https://developers.google.com/earth-engine/datasets/catalog/MODIS_061_MOD09A1)
- [PRISM Climate Group](https://prism.oregonstate.edu/) and [SoilGrids](https://soilgrids.org/)
- [U.S. Census Bureau county boundaries](https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_county_500k.zip)

The [resources](resources/README.md) include project copies of USDA NASS county survey yields, both SoilGrids exports and the project author's `corn_exports_68.zip` in numbered parts. The [export manifest](resources/exports/manifest.csv) lists file hashes, year, family and county counts for the 50 MODIS and 18 PRISM tables. Regenerating imagery products requires asset access and a validated raster grid. Keep a record of the precise asset versions and exported input hashes used for each experiment.
