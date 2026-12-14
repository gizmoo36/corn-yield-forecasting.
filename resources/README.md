# Data and source archives

**Dual-baseline dashboard:** `python resources/restore.py dual` restores the original 71 CSVs plus 33 verified CornTest bundles. Three additional 2023 rebuilt ICDL exports are embedded in the runner. The monthly files can contain multiple aggregation methods; this study reads binary rows only. The `all` option also includes the new bundles.

Run these commands from the repository root after a full clone or ZIP download. Python 3.12 and its standard library are sufficient. The restore script joins the binary parts, verifies each archive against its SHA-256 digest and skips identical files. If your local copy differs, the script stops before replacing it.

| Command | Contents |
| --- | --- |
| `python resources/restore.py inputs` | All 71 main-model CSVs in `data/inputs/`, including NASS yields, two SoilGrids tables, MODIS and PRISM |
| `python resources/restore.py exports` | Just the 50 MODIS and 18 PRISM CSVs in `data/inputs/` |
| `python resources/restore.py reference` | 63 original files from four branch snapshots, plus an inventory and README in `work/corn-yield-reference/` |
| `python resources/restore.py all` | Both sets of files |
| `python resources/restore.py all --check` | Archive integrity checks only |

## Model inputs

The [export manifest](exports/manifest.csv) records SHA-256 hashes and row counts for each CSV in `corn_exports_68.zip`. The files under `exports/part-*` are consecutive pieces of that ZIP. The restore script reconstructs it in memory and verifies the original archive before writing any of its CSVs.

| Export family | Years | Files |
| --- | --- | --- |
| Same-year CDL | 2008–2025 | 18 |
| Previous-year CDL | 2021–2025 | 5 |
| Published ICDL | 2021–2025, June through August | 15 |
| Rebuilt ICDL | 2022–2025, June through August | 12 |
| PRISM | 2008–2025 | 18 |

For MODIS, `counties_with_values` counts counties with at least one nonmissing vegetation index at any checkpoint. For PRISM it counts counties with at least one nonmissing weather measurement. A county ID alone does not establish spatial coverage, yield eligibility or availability at a particular checkpoint. Review the 2023 rebuilt masks before interpreting those comparisons.

## Source snapshots

The original dashboard, generator and dashboard summary were excluded. Historical scripts may have computer-specific paths and older assumptions. Keep the reference files outside the model input directory. The [model checklist](../model/README.md) describes the restored inputs. The historical V5 dual-training experiment additionally needs earlier previous-year CDL files. Raster imagery, Earth Engine project credentials and the grid template are external.

The [inventory](inventory.csv) records the original Git revision and file hash for every branch entry, including the three exclusions.
