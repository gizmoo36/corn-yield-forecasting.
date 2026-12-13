# Data and source archives

Run these commands from the repository root after a full clone or ZIP download. Python 3.12 and its standard library are sufficient. The restore script joins the binary parts, verifies each archive against its SHA-256 digest and skips identical files. If your local copy differs, the script stops before replacing it.

| Command | Contents |
| --- | --- |
| `python resources/restore.py inputs` | USDA NASS survey data for 2008–2025 and two SoilGrids tables in `data/inputs/` |
| `python resources/restore.py reference` | 63 original files from four branch snapshots, plus an inventory and README in `work/corn-yield-reference/` |
| `python resources/restore.py all` | Both sets of files |
| `python resources/restore.py all --check` | Archive integrity checks only |

The original dashboard, generator and dashboard summary were excluded. Historical scripts may have computer-specific paths and older assumptions. Keep the reference files outside the model input directory. The [model checklist](../model/README.md) describes additional annual MODIS, monthly ICDL MODIS and PRISM inputs. Raster imagery, Earth Engine project credentials and the grid template are external.

The [inventory](inventory.csv) records the original Git revision and file hash for every branch entry, including the three exclusions.
