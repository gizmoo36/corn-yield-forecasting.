# Create in-season corn masks

The production script uses six historical CDL years for trusted labels and Sentinel-2 L2A observations through each month end. A 100-tree random forest estimates crop classes. The exported corn masks use 1 for corn, 0 for other valid pixels and 255 for NoData.

## One year on a desktop

Run commands at the repository root. The dry run prints dates and output paths without downloading imagery.

```sh
python icdl_creation/create.py --years 2024 --dry-run
python -m pip install -r icdl_creation/requirements.txt
earthengine authenticate
python icdl_creation/create.py --years 2024 --root-dir data/icdl --project-id YOUR_PROJECT --grid-template data/grid/template.tif --block-size 512 --cache-block-size 1024 --rf-jobs -1 --gdal-cache-mb 1024
python icdl_creation/mosaic.py --root data/icdl --year 2024
```

Replace `YOUR_PROJECT` with an Earth Engine project you can use. An existing, validated single-band uint8 GeoTIFF on the project's 30 m EPSG 5070 grid supplies the pixel alignment. It is external to the code. Check the grid origin before using another template. If the benchmark CDL is unavailable, the creator supports `--no-benchmark` and custom `--cdl-asset YEAR=ASSET_ID` values.

Use `--years 2022 2023 2024 2025` to build all years. Rerun unchanged settings to resume. Review each year's generation ledger and failed tiles. Run `mosaic.py` once per year after all 36 state-month rasters are ready. Gaps remain NoData. Inspect the mosaic summary, then ingest the three TIFFs from `data/icdl/Our_ICDL_2024_CornBelt/cornbelt_monthly_mosaics_2024/` as Earth Engine image assets, preserving the class values. Point [the monthly exporter](../modis_extraction/icdl.js) at the exact ingested IDs.

## Optional map agreement checks

```sh
python icdl_creation/compare.py self-test
python icdl_creation/compare.py config --preset latest-extraction --years 2022 2023 2024 2025 --out data/benchmark.json
python icdl_creation/compare.py export --config data/benchmark.json --project YOUR_PROJECT --preflight-only
```

Edit the generated JSON before preflight. Replace project placeholders, check the 2023 asset IDs against the monthly exporter, verify each product's NoData and corn codes and confirm the reference CDL. Remove `--preflight-only` to submit Earth Engine tasks. Download only those CMAP files to a clean directory and run `python icdl_creation/compare.py summarize --csv-dir data/benchmark_csvs --years 2022 2023 2024 2025`. Use the common valid area when comparing masks and report coverage separately. CDL agreement is a reference comparison.
