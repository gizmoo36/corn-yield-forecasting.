#!/usr/bin/env python
r"""
CORN BELT CLEAN 30 m ICDL — 2022–2025 FINAL PRODUCTION

Standalone adaptation of the supplied 2022 on-demand/resume runner.
Default years: (2022, 2023, 2024, 2025). Run years serially, and resume by rerunning the command.

Scientific method retained:
  * IA, IL, IN, NE, MN, MO, KS, SD, ND, OH, WI, MI.
  * Six previous CDL years: stable classes or strict corn/soy alternation.
  * Target-year Sentinel-2 L2A, May 1 through August 31 (inclusive).
  * Cloud <10%, nodata <10%; one best scene per tile/calendar date.
  * Frozen manifests; 30 m EPSG:5070 with the existing grid phase.
  * Blue, Green, Red, NIR, SWIR1, SWIR2, NDVI, NDWI, chronological order.
  * Up to 1000 samples/class; 100-tree multiclass RF; seed 42.
  * June/July/August use only scenes on/before their own month-end cutoff.
  * Output uint8: corn=1, non-corn=0, NoData=255.
  * Final target-year CDL is loaded only for post-production benchmarking.

Production changes:
  * Every year has separate manifests, labels, models, masks and resume ledger.
  * Desktop defaults restore 1536-pixel prediction blocks and all CPU workers.
  * Training samples default to whole-scene reads, one date at a time.
  * Windowed training reads remain available for computers with limited RAM.
  * State mosaics retain windowed I/O.
  * State mosaics always rebuild from valid tiles into an atomic temporary file.
  * Resume validates tile dimensions/CRS/grid/nodata and remembers terminal skips.
  * A run metadata JSON records dates, settings, input hashes and package versions.
  * Technical failures stay retryable and appear in year/production summaries.
  * Existing legacy outputs are reused after grid checks; their provenance is
    recorded as inherited rather than asserted to be verified by this script.

From the project root:
    python icdl_creation/create.py --years 2024 --dry-run
    See icdl_creation/README.md for the grid and production commands.
    --grid-template PATH      Validated 30 m EPSG:5070 grid anchor.
    --project-id PROJECT      Earth Engine project; or set EE_PROJECT.
    --block-size 128          Smaller prediction blocks if RAM is tight.
    --rf-jobs 1               Reduce concurrent RF workers.
    --gdal-threads 1          Reduce GDAL threads; desktop default ALL_CPUS.
    --training-read-mode windowed  Use less RAM when sampling training pixels.
    --no-benchmark            Produce masks without final-CDL evaluation.
    --cdl-asset 2025=ASSET_ID  Override one CDL year with your own EE asset.
    --keep-temp               Retain temporary Sentinel scenes.
    --no-models               Do not save fitted RF models.

Dependencies (use the existing corn-yield environment):
    earthengine-api pystac-client requests rasterio affine numpy pandas
    geopandas shapely pyproj scikit-learn joblib

An existing grid template is required; its pixel values are never features.
The historical CDL years must exist in Earth Engine. If the final CDL is
unavailable, masks still finish and the missing benchmark is reported explicitly.
This script does not fetch or compare the published ICDL product.
"""

import argparse
import gc
import hashlib
import importlib.metadata
import io
import json
import os
import re
import shutil
import sys
import time
import traceback
import warnings
import zipfile
from collections import OrderedDict, defaultdict
from contextlib import ExitStack
from datetime import date, datetime, timezone
from pathlib import Path

DEFAULT_YEARS = (2022, 2023, 2024, 2025)
ROOT_DIR_DEFAULT = "data/icdl"
PROJECT_ID_DEFAULT = os.environ.get("EE_PROJECT")

STATE_FIPS = {
    "IA": "19", "IL": "17", "IN": "18", "NE": "31",
    "MN": "27", "MO": "29", "KS": "20", "SD": "46",
    "ND": "38", "OH": "39", "WI": "55", "MI": "26",
}
MAX_CLOUD_PCT = 10.0
MAX_NODATA_PCT = 10.0
MIN_TILE_OVERLAP_KM2 = 1.0
RAW_ASSETS = {
    "Blue": "blue", "Green": "green", "Red": "red",
    "NIR": "nir", "SWIR1": "swir16", "SWIR2": "swir22",
}
REQUIRED_ASSETS = list(RAW_ASSETS.values()) + ["scl"]
BAND_NAMES = list(RAW_ASSETS.keys()) + ["SCL"]
VARIABLE_ORDER = ["Blue", "Green", "Red", "NIR", "SWIR1", "SWIR2", "NDVI", "NDWI"]
N_TREES = 100
MAX_SAMPLES_PER_CLASS = 1000
RANDOM_SEED = 42
MIN_TRAIN_POINTS = 50
MIN_TRAIN_CLASSES = 2
MIN_CORN_POINTS = 5
MIN_DATES_PER_CHECKPOINT = 1
MAX_SCENE_ATTEMPTS = 3
MAX_EE_ATTEMPTS = 5
CACHE_NODATA = -32768
OUTPUT_NODATA = 255
REF_NODATA = 255
BAD_SCL = {0, 1, 3, 8, 9, 10, 11}


def year_config(year, root_dir=ROOT_DIR_DEFAULT):
    """Single source of truth for every target-year date and output name."""
    if year not in (2022, 2023, 2024, 2025):
        raise ValueError('Supported target years are 2022 through 2025.')
    root = os.fspath(root_dir)
    manifest_root = os.path.join(root, 'sentinel_cache', str(year))
    out_root = os.path.join(root, f'Our_ICDL_{year}_CornBelt')
    table_dir = os.path.join(out_root, 'tables')
    return {
        'year': year,
        'start_date': f'{year}-05-01',
        'end_date': f'{year}-08-31',
        'checkpoints': OrderedDict([
            ('June', f'{year}-06-30'), ('July', f'{year}-07-31'),
            ('August', f'{year}-08-31'),
        ]),
        'historical_years': list(range(year - 6, year)),
        'previous_year': year - 1,
        'final_year': year,
        'manifest_root': manifest_root,
        'scene_manifest': os.path.join(manifest_root, f'cornbelt_{year}_scene_manifest.csv'),
        'tile_inventory': os.path.join(manifest_root, f'cornbelt_{year}_tile_inventory.csv'),
        'out_root': out_root,
        'tile_out': os.path.join(out_root, 'tiles'),
        'model_dir': os.path.join(out_root, 'models'),
        'trusted_cache': os.path.join(out_root, 'trusted_label_cache'),
        'state_clean_root': os.path.join(out_root, f'states_clean_rebuilt_{year}'),
        'reference_cache': os.path.join(out_root, 'reference_cache'),
        'table_dir': table_dir,
        'temp_root': os.path.join(root, f'temp_icdl_{year}_light'),
        'status_csv': os.path.join(table_dir, f'CornBelt_{year}_generation_status.csv'),
        'state_summary_csv': os.path.join(table_dir, f'CornBelt_{year}_clean_state_mask_summary.csv'),
        'state_benchmark_csv': os.path.join(table_dir, f'CornBelt_{year}_state_benchmark.csv'),
        'belt_benchmark_csv': os.path.join(table_dir, f'CornBelt_{year}_pooled_benchmark.csv'),
        'benchmark_failures_csv': os.path.join(table_dir, f'CornBelt_{year}_benchmark_failures.csv'),
        'metadata_json': os.path.join(table_dir, f'CornBelt_{year}_run_metadata.json'),
        'year_summary_csv': os.path.join(table_dir, f'CornBelt_{year}_run_summary.csv'),
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--years', nargs='+', type=int, choices=range(2022, 2026), default=list(DEFAULT_YEARS))
    parser.add_argument('--root-dir', default=ROOT_DIR_DEFAULT)
    parser.add_argument('--project-id', default=PROJECT_ID_DEFAULT)
    parser.add_argument('--grid-template', help='Existing, validated 30 m EPSG:5070 TIFF.')
    parser.add_argument('--block-size', type=int, default=1536)
    parser.add_argument('--cache-block-size', type=int, default=1024)
    parser.add_argument('--mosaic-block-size', type=int, default=1024)
    parser.add_argument('--ee-chunk-size', type=int, default=3072)
    parser.add_argument('--metric-block-size', type=int, default=2048)
    parser.add_argument('--rf-jobs', type=int, default=-1)
    parser.add_argument('--gdal-cache-mb', type=int, default=4096)
    parser.add_argument('--gdal-threads', default='ALL_CPUS', help='ALL_CPUS or a positive integer.')
    parser.add_argument('--curl-cache-mb', type=int, default=256)
    parser.add_argument('--training-read-mode', choices=('full', 'windowed'), default='full',
                        help='full restores the old whole-scene training reads; windowed uses less RAM.')
    parser.add_argument('--no-benchmark', action='store_true')
    parser.add_argument('--keep-temp', action='store_true')
    parser.add_argument('--no-models', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--cdl-asset', action='append', default=[], metavar='YEAR=ASSET_ID')
    args = parser.parse_args(argv)
    args.years = list(dict.fromkeys(args.years))
    for name in ('block_size', 'cache_block_size', 'mosaic_block_size', 'ee_chunk_size', 'metric_block_size', 'gdal_cache_mb', 'curl_cache_mb'):
        if getattr(args, name) <= 0:
            parser.error(f'--{name.replace("_", "-")} must be positive.')
    if args.ee_chunk_size > 3072:
        parser.error('--ee-chunk-size must be <=3072 (Earth Engine download limit).')
    if args.rf_jobs == 0 or args.rf_jobs < -1:
        parser.error('--rf-jobs must be -1 or a positive integer.')
    args.gdal_threads = args.gdal_threads.upper()
    if args.gdal_threads != 'ALL_CPUS':
        try:
            if int(args.gdal_threads) < 1:
                raise ValueError
            args.gdal_threads = str(int(args.gdal_threads))
        except ValueError:
            parser.error('--gdal-threads must be ALL_CPUS or a positive integer.')
    args.cdl_assets = {}
    for value in args.cdl_asset:
        try:
            year_text, asset = value.split('=', 1)
            year = int(year_text)
            if not asset.strip():
                raise ValueError
        except ValueError:
            parser.error('--cdl-asset requires YEAR=ASSET_ID.')
        if year in args.cdl_assets:
            parser.error(f'Duplicate CDL override for {year}.')
        args.cdl_assets[year] = asset.strip()
    return args


def load_dependencies(args):
    """Set resource limits before GDAL is imported. --help/--dry-run need stdlib only."""
    os.environ['GDAL_NUM_THREADS'] = args.gdal_threads
    os.environ['GDAL_CACHEMAX'] = str(args.gdal_cache_mb)
    os.environ['GDAL_HTTP_MULTIRANGE'] = 'YES'
    os.environ['GDAL_HTTP_MERGE_CONSECUTIVE_RANGES'] = 'YES'
    os.environ['GDAL_DISABLE_READDIR_ON_OPEN'] = 'EMPTY_DIR'
    os.environ['GDAL_HTTP_TCP_KEEPALIVE'] = 'YES'
    os.environ['GDAL_HTTP_MAX_RETRY'] = '5'
    os.environ['GDAL_HTTP_RETRY_DELAY'] = '2'
    os.environ['CPL_VSIL_CURL_CACHE_SIZE'] = str(args.curl_cache_mb * 1024 * 1024)
    global ee, joblib, np, pd, gpd, requests, rasterio, Client, Transformer
    global shape, mapping, shapely_transform, RandomForestClassifier, MemoryFile
    global WarpedVRT, Resampling, Window, window_transform, geometry_mask, Affine
    import ee
    import joblib
    import numpy as np
    import pandas as pd
    import geopandas as gpd
    import requests
    import rasterio
    from pystac_client import Client
    from pyproj import Transformer
    from shapely.geometry import shape, mapping
    from shapely.ops import transform as shapely_transform
    from sklearn.ensemble import RandomForestClassifier
    from rasterio.io import MemoryFile
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from rasterio.windows import Window
    from rasterio.windows import transform as window_transform
    from rasterio.features import geometry_mask
    from affine import Affine
    warnings.filterwarnings('ignore', message='All-NaN slice encountered', category=RuntimeWarning)


def atomic_csv(frame, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + '.partial'
    frame.to_csv(temporary, index=False)
    os.replace(temporary, path)


def atomic_json(value, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + '.partial'
    with open(temporary, 'w', encoding='utf-8') as handle:
        json.dump(value, handle, indent=2, default=str)
        handle.write('\n')
    os.replace(temporary, path)


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def write_run_metadata(config, args, grid_template, grid_anchor, target_crs):
    """Freeze the scientific inputs; performance knobs can change on resume."""
    contract = {
        'method': 'clean30m_historical6_multiclass_rf100_seed42_v1',
        'target_year': config['year'],
        'historical_cdl_years': config['historical_years'],
        'cdl_asset_overrides': {str(y): a for y, a in args.cdl_assets.items() if y in config['historical_years']},
        'sentinel_dates': [config['start_date'], config['end_date']],
        'checkpoints': dict(config['checkpoints']),
        'states': STATE_FIPS,
        'crs': target_crs.to_string(),
        'grid_phase_x': round(grid_anchor.c % 30, 8),
        'grid_phase_y': round(grid_anchor.f % 30, 8),
        'pixel_size_m': [30, 30],
        'variables': VARIABLE_ORDER,
        'cloud_lt_pct': MAX_CLOUD_PCT,
        'nodata_lt_pct': MAX_NODATA_PCT,
        'max_samples_per_class': MAX_SAMPLES_PER_CLASS,
        'minimum_training_points': MIN_TRAIN_POINTS,
        'minimum_training_classes': MIN_TRAIN_CLASSES,
        'minimum_corn_points': MIN_CORN_POINTS,
        'minimum_dates_per_checkpoint': MIN_DATES_PER_CHECKPOINT,
        'minimum_tile_overlap_km2': MIN_TILE_OVERLAP_KM2,
        'trees': N_TREES,
        'seed': RANDOM_SEED,
        'bad_scl': sorted(BAD_SCL),
        'manifest_sha256': file_sha256(config['scene_manifest']),
        'inventory_sha256': file_sha256(config['tile_inventory']),
    }
    path = config['metadata_json']
    previous = None
    if os.path.exists(path):
        with open(path, encoding='utf-8') as handle:
            previous = json.load(handle)
        if previous.get('scientific_contract') != contract:
            raise RuntimeError('Inputs/settings differ from this year\'s saved run metadata. Use a separate --root-dir for a new experiment; do not mix cached outputs.')
    packages = {}
    for name in ('earthengine-api', 'pystac-client', 'numpy', 'pandas', 'rasterio', 'geopandas', 'shapely', 'scikit-learn', 'joblib'):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = 'unknown'
    inherited = previous.get('inherited_outputs') if previous else any(Path(config['tile_out']).rglob('*.tif'))
    value = {
        'scientific_contract': contract,
        'first_recorded_utc': previous.get('first_recorded_utc') if previous else datetime.now(timezone.utc).isoformat(),
        'last_run_utc': datetime.now(timezone.utc).isoformat(),
        'inherited_outputs': bool(inherited),
        'provenance_note': 'Legacy tile files without this runner\'s metadata are inherited after grid validation; their original training inputs were not independently verified.',
        'grid_template': grid_template,
        'python_version': sys.version,
        'package_versions': packages,
        'resource_settings': {name: getattr(args, name) for name in ('block_size', 'cache_block_size', 'mosaic_block_size', 'ee_chunk_size', 'metric_block_size', 'rf_jobs', 'gdal_cache_mb', 'gdal_threads', 'curl_cache_mb', 'training_read_mode')},
    }
    atomic_json(value, path)
    return contract['manifest_sha256']


def read_training_samples(path, rows, cols, block_size=512, read_mode='windowed'):
    """Keep identical sample values/order with whole-scene or windowed reads."""
    if read_mode not in ('full', 'windowed'):
        raise ValueError('Unknown training read mode: ' + str(read_mode))
    with rasterio.open(path) as src:
        if read_mode == 'full':
            data = src.read()
            return data[:, rows, cols]
        samples = np.empty((src.count, len(rows)), dtype=src.dtypes[0])
        n_block_cols = (src.width + block_size - 1) // block_size
        groups = (rows // block_size) * n_block_cols + (cols // block_size)
        for group in np.unique(groups):
            selected = np.flatnonzero(groups == group)
            row_off = int(group // n_block_cols) * block_size
            col_off = int(group % n_block_cols) * block_size
            window = Window(col_off, row_off, min(block_size, src.width-col_off), min(block_size, src.height-row_off))
            block = src.read(window=window)
            samples[:, selected] = block[:, rows[selected]-row_off, cols[selected]-col_off]
    return samples


def write_first_valid_mosaic(paths, output_path, geom, transform, width, height, block_size=1024, tags=None):
    """Stream an aligned first-valid-pixel mosaic, preserving tile precedence."""
    temporary = output_path + '.partial.tif'
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    if os.path.exists(temporary):
        os.remove(temporary)
    with ExitStack() as stack:
        sources = [stack.enter_context(rasterio.open(path)) for path in paths]
        offsets = []
        for src in sources:
            if src.crs != sources[0].crs or not np.allclose([src.transform.a, src.transform.b, src.transform.d, src.transform.e], [30, 0, 0, -30], rtol=0, atol=1e-9):
                raise RuntimeError('Mosaic source is not aligned to the 30 m target grid.')
            col, row = (~transform) * (src.transform.c, src.transform.f)
            if not np.allclose([col, row], [round(col), round(row)], rtol=0, atol=1e-6):
                raise RuntimeError('Mosaic source grid phase differs from state grid.')
            offsets.append((int(round(col)), int(round(row))))
        profile = sources[0].profile.copy()
        profile.update(height=height, width=width, transform=transform, count=1,
                       dtype='uint8', nodata=OUTPUT_NODATA, compress='DEFLATE',
                       tiled=True, blockxsize=256, blockysize=256, BIGTIFF='IF_SAFER')
        profile.pop('predictor', None)
        with rasterio.open(temporary, 'w', **profile) as dst:
            if tags:
                dst.update_tags(**tags)
            total = ((height+block_size-1)//block_size) * ((width+block_size-1)//block_size)
            counter = 0
            for row_off in range(0, height, block_size):
                for col_off in range(0, width, block_size):
                    counter += 1
                    h, w = min(block_size, height-row_off), min(block_size, width-col_off)
                    arr = np.full((h, w), OUTPUT_NODATA, dtype=np.uint8)
                    for src, (src_col, src_row) in zip(sources, offsets):
                        left, top = max(col_off, src_col), max(row_off, src_row)
                        right, bottom = min(col_off+w, src_col+src.width), min(row_off+h, src_row+src.height)
                        if left >= right or top >= bottom:
                            continue
                        window = Window(left-src_col, top-src_row, right-left, bottom-top)
                        data = src.read(1, window=window, masked=True)
                        target = arr[top-row_off:bottom-row_off, left-col_off:right-col_off]
                        take = (target == OUTPUT_NODATA) & ~np.ma.getmaskarray(data)
                        target[take] = data.data[take]
                    window = Window(col_off, row_off, w, h)
                    inside = geometry_mask([mapping(geom)], out_shape=(h, w), transform=window_transform(window, transform), invert=True)
                    arr[~inside] = OUTPUT_NODATA
                    dst.write(arr, 1, window=window)
                    if counter == 1 or counter % 100 == 0 or counter == total:
                        print(f'\r      mosaic block {counter}/{total}', end='', flush=True)
            print()
            try:
                levels = [n for n in (2, 4, 8, 16) if width//n and height//n]
                if levels:
                    dst.build_overviews(levels, Resampling.mode)
                    dst.update_tags(ns='rio_overview', resampling='mode')
            except Exception as exc:
                print('Overview creation skipped:', exc)
    os.replace(temporary, output_path)
    return output_path


def mask_area_counts(path):
    valid_n = corn_n = 0
    with rasterio.open(path) as src:
        area = abs(src.transform.a * src.transform.e) / 1e6
        for _, window in src.block_windows(1):
            arr = src.read(1, window=window)
            valid_n += int(np.count_nonzero((arr == 0) | (arr == 1)))
            corn_n += int(np.count_nonzero(arr == 1))
    return valid_n * area, corn_n * area


def validate_manifest(scene_df, tile_df, config):
    required_scene = {'tile', 'date', 'item_id', 'cloud_pct', 'nodata_pct', 'SCL_href'}
    for name in RAW_ASSETS:
        required_scene.update((f'{name}_href', f'{name}_scale', f'{name}_offset'))
    required_tile = {'tile', 'states', 'overlap_km2', 'width', 'height'} | {f'transform_{v}' for v in 'abcdef'}
    for frame, required in ((scene_df, required_scene), (tile_df, required_tile)):
        if frame.empty or not required.issubset(frame.columns):
            raise RuntimeError('Frozen manifest/inventory is empty or missing required columns.')
        if frame[list(required)].isna().any().any():
            raise RuntimeError('Frozen manifest/inventory contains missing required values.')
    dates = pd.to_datetime(scene_df['date'], errors='raise')
    if not dates.between(config['start_date'], config['end_date']).all():
        raise RuntimeError('Frozen scene dates are outside this target year\'s May-August window.')
    if scene_df.duplicated(['tile', 'date']).any() or tile_df['tile'].duplicated().any():
        raise RuntimeError('Frozen inputs contain duplicate tile/date or tile entries.')
    if set(scene_df['tile'].astype(str)) != set(tile_df['tile'].astype(str)):
        raise RuntimeError('Frozen manifest and inventory contain different tile sets.')
    if not (tile_df[['width', 'height']] > 0).all().all():
        raise RuntimeError('Frozen inventory contains invalid tile dimensions.')


def header(text):
    print("\n" + "=" * 110)
    print(text)
    print("=" * 110)


def valid_raster(path, count=None, dtype=None, width=None, height=None, transform=None, crs=None):
    if not path or not os.path.exists(path):
        return False
    try:
        with rasterio.open(path) as src:
            ok = src.width > 0 and src.height > 0
            if count is not None:
                ok = ok and src.count == count
            if dtype is not None:
                ok = ok and src.dtypes[0] == dtype
            if width is not None:
                ok = ok and src.width == int(width)
            if height is not None:
                ok = ok and src.height == int(height)
            if transform is not None:
                ok = ok and src.transform.almost_equals(transform)
            if crs is not None:
                ok = ok and src.crs == crs
            return bool(ok)
    except Exception:
        return False





def response_to_array(content):
    if len(content) >= 2 and content[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            tif_names = [n for n in z.namelist() if n.lower().endswith((".tif", ".tiff"))]
            if not tif_names:
                raise RuntimeError("GEE zip contained no TIFF.")
            tif_bytes = z.read(tif_names[0])
            with MemoryFile(tif_bytes) as mem:
                with mem.open() as src:
                    return src.read(1)
    with MemoryFile(content) as mem:
        with mem.open() as src:
            return src.read(1)


def empty_counts():
    return {"TP": 0, "FP": 0, "FN": 0, "TN": 0}


def add_counts(target, source):
    for key in ["TP", "FP", "FN", "TN"]:
        target[key] += int(source[key])


def update_counts(counts, pred, truth):
    counts["TP"] += int(np.count_nonzero(pred & truth))
    counts["FP"] += int(np.count_nonzero(pred & ~truth))
    counts["FN"] += int(np.count_nonzero(~pred & truth))
    counts["TN"] += int(np.count_nonzero(~pred & ~truth))


def counts_to_metrics(counts, pixel_area_km2):
    tp, fp, fn, tn = counts["TP"], counts["FP"], counts["FN"], counts["TN"]
    n = tp + fp + fn + tn
    precision = tp / (tp + fp) if tp + fp else np.nan
    recall = tp / (tp + fn) if tp + fn else np.nan
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else np.nan
    iou = tp / (tp + fp + fn) if tp + fp + fn else np.nan
    accuracy = (tp + tn) / n if n else np.nan
    predicted = tp + fp
    actual = tp + fn
    bias = (predicted - actual) / actual * 100 if actual else np.nan
    return {
        **counts,
        "Precision": precision,
        "Recall": recall,
        "F1": f1,
        "IoU": iou,
        "Accuracy": accuracy,
        "Predicted_corn_km2": predicted * pixel_area_km2,
        "Actual_corn_km2": actual * pixel_area_km2,
        "Corn_area_bias_pct": bias,
        "N": n,
    }


def transform_geom(geom, src_crs, dst_crs):
    transformer = Transformer.from_crs(src_crs, dst_crs, always_xy=True)
    return shapely_transform(transformer.transform, geom)


def get_mgrs_tile(item):
    props = item.properties
    grid_code = props.get("grid:code")
    if grid_code:
        text = str(grid_code)
        if text.upper().startswith("MGRS-"):
            return text.split("-", 1)[1]
        return text
    direct = props.get("s2:mgrs_tile")
    if direct:
        return str(direct)
    zone = props.get("mgrs:utm_zone")
    band = props.get("mgrs:latitude_band")
    square = props.get("mgrs:grid_square")
    if zone is not None and band is not None and square is not None:
        return f"{int(zone):02d}{band}{square}"
    match = re.search(r"\d{2}[A-Z]{3}", item.id)
    return match.group(0) if match else None


def get_radiometry(asset):
    raster_bands = asset.extra_fields.get("raster:bands", [])
    meta = raster_bands[0] if raster_bands else {}
    scale = float(meta.get("scale", 0.0001))
    offset = float(meta.get("offset", 0.0))
    return scale, offset


def full_tile_geometry_from_href(href):
    from shapely.geometry import box
    with rasterio.open(href) as src:
        native = box(src.bounds.left, src.bounds.bottom, src.bounds.right, src.bounds.top)
        transformer = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True)
        return shapely_transform(transformer.transform, native)


def snap_geometry_bounds_to_grid(geometry, anchor_transform):
    xmin, ymin, xmax, ymax = geometry.bounds
    inv = ~anchor_transform
    c1, r1 = inv * (xmin, ymin)
    c2, r2 = inv * (xmax, ymax)
    col_min = int(np.floor(min(c1, c2)))
    col_max = int(np.ceil(max(c1, c2)))
    row_min = int(np.floor(min(r1, r2)))
    row_max = int(np.ceil(max(r1, r2)))
    win = Window(col_min, row_min, col_max - col_min, row_max - row_min)
    transform = window_transform(win, anchor_transform)
    return int(win.width), int(win.height), transform


def run_year(year, args):
    """All mutable per-year state is local to this invocation."""
    config = year_config(year, args.root_dir)
    ROOT_DIR, YEAR, PROJECT_ID = args.root_dir, year, args.project_id
    START_DATE, END_DATE = config['start_date'], config['end_date']
    CHECKPOINTS = config['checkpoints']
    HISTORICAL_YEARS = config['historical_years']
    PREVIOUS_YEAR, FINAL_YEAR = config['previous_year'], config['final_year']
    MANIFEST_ROOT = config['manifest_root']
    SCENE_MANIFEST, TILE_INVENTORY = config['scene_manifest'], config['tile_inventory']
    OUT_ROOT, TILE_OUT, MODEL_DIR = config['out_root'], config['tile_out'], config['model_dir']
    TRUSTED_CACHE, STATE_CLEAN_ROOT = config['trusted_cache'], config['state_clean_root']
    REFERENCE_CACHE, TABLE_DIR, TEMP_ROOT = config['reference_cache'], config['table_dir'], config['temp_root']
    STATUS_CSV, STATE_SUMMARY_CSV = config['status_csv'], config['state_summary_csv']
    STATE_BENCHMARK_CSV, BELT_BENCHMARK_CSV = config['state_benchmark_csv'], config['belt_benchmark_csv']
    BENCHMARK_FAILURES_CSV = config['benchmark_failures_csv']
    CACHE_BLOCK_SIZE, BLOCK_SIZE = args.cache_block_size, args.block_size
    EE_CHUNK_SIZE, METRIC_BLOCK_SIZE = args.ee_chunk_size, args.metric_block_size
    CLEAN_TEMP_AFTER_SUCCESS, KEEP_MODELS = not args.keep_temp, not args.no_models
    RUN_STATE_BENCHMARK = not args.no_benchmark
    TIGER_FILE = os.path.join(ROOT_DIR, 'tl_2023_us_state.zip')
    GRID_TEMPLATE_CANDIDATES = [args.grid_template] if args.grid_template else [
        os.path.join(ROOT_DIR, 'Our_ICDL_2023_Iowa', 'statewide', 'OurAugust2023_Iowa_CornMask30m.tif'),
        os.path.join(ROOT_DIR, 'Our_ICDL_2023_CornBelt', 'states_clean_rebuilt_2023', 'August', 'IA', 'OurAugust2023_IA_CornMask30m_CLEAN_REBUILT.tif'),
        os.path.join(ROOT_DIR, 'Our_ICDL_2023_CornBelt', 'states', 'IA', 'OurAugust2023_IA_CornMask30m.tif'),
    ] + [os.path.join(ROOT_DIR, f'Our_ICDL_{y}_CornBelt', f'states_clean_rebuilt_{y}', 'August', 'IA', f'OurAugust{y}_IA_CornMask30m_CLEAN_REBUILT.tif') for y in (2022, 2024, 2025)]
    for folder in (MANIFEST_ROOT, OUT_ROOT, TILE_OUT, MODEL_DIR, TRUSTED_CACHE, STATE_CLEAN_ROOT, REFERENCE_CACHE, TABLE_DIR, TEMP_ROOT):
        os.makedirs(folder, exist_ok=True)
    started = time.perf_counter()
    benchmark_state = 'DISABLED' if not RUN_STATE_BENCHMARK else 'PENDING'
    failures = []

    def save_status(rows):
        for row in rows:
            row.setdefault('Year', YEAR)
        frame = pd.DataFrame(rows, columns=None if rows else ['Year', 'Tile', 'Checkpoint', 'Status'])
        atomic_csv(frame, STATUS_CSV)

    def tile_output_valid(path, tile):
        info = tile_info[tile]
        if not valid_raster(path, count=1, dtype='uint8', width=info['width'], height=info['height'], transform=info['transform'], crs=TARGET_CRS):
            return False
        with rasterio.open(path) as src:
            tagged_year = src.tags().get('target_year')
            return src.nodata == OUTPUT_NODATA and (tagged_year is None or tagged_year == str(YEAR))

    header("TARGET 30 m GRID")

    GRID_TEMPLATE = next(
        (p for p in GRID_TEMPLATE_CANDIDATES if valid_raster(p, count=1, dtype="uint8")),
        None,
    )

    if GRID_TEMPLATE is None:
        raise FileNotFoundError(
            "Could not find a validated 30 m grid-template raster.\n"
            "Expected one of:\n  " + "\n  ".join(GRID_TEMPLATE_CANDIDATES)
        )

    with rasterio.open(GRID_TEMPLATE) as src:
        TARGET_CRS = src.crs
        GRID_ANCHOR = src.transform
    if TARGET_CRS != rasterio.crs.CRS.from_epsg(5070) or not np.allclose(
        [GRID_ANCHOR.a, GRID_ANCHOR.b, GRID_ANCHOR.d, GRID_ANCHOR.e],
        [30, 0, 0, -30], rtol=0, atol=1e-9,
    ):
        raise ValueError('Grid template must be north-up, 30 m, EPSG:5070.')

    print("Grid template:", GRID_TEMPLATE)
    print("Target CRS:", TARGET_CRS)
    print("Grid anchor:", GRID_ANCHOR)

    header("12-STATE CORN BELT")

    if not os.path.exists(TIGER_FILE):
        url = "https://www2.census.gov/geo/tiger/TIGER2023/STATE/tl_2023_us_state.zip"
        print("Downloading TIGER state boundaries...")
        r = requests.get(url, timeout=180)
        r.raise_for_status()
        with open(TIGER_FILE + ".partial", "wb") as f:
            f.write(r.content)
        os.replace(TIGER_FILE + ".partial", TIGER_FILE)

    states = gpd.read_file(TIGER_FILE)
    selected = states[states["STATEFP"].astype(str).isin(STATE_FIPS.values())].copy()
    fips_to_abbr = {v: k for k, v in STATE_FIPS.items()}
    selected["abbr"] = selected["STATEFP"].astype(str).map(fips_to_abbr)
    selected = selected[selected["abbr"].notna()].copy()
    if set(selected['abbr']) != set(STATE_FIPS):
        raise RuntimeError('State boundaries do not contain all 12 requested states.')
    selected_4326 = selected.to_crs("EPSG:4326")
    selected_target = selected.to_crs(TARGET_CRS)

    # Compatible with geopandas versions with or without union_all().
    cornbelt_union_4326 = selected_4326.geometry.union_all() if hasattr(selected_4326.geometry, 'union_all') else selected_4326.geometry.unary_union
    cornbelt_union_target = selected_target.geometry.union_all() if hasattr(selected_target.geometry, 'union_all') else selected_target.geometry.unary_union
    state_geom = {row["abbr"]: row.geometry for _, row in selected_target.iterrows()}
    state_area_km2 = {abbr: geom.area / 1e6 for abbr, geom in state_geom.items()}

    print("States:", ", ".join(STATE_FIPS.keys()))
    print("Corn Belt area:", f"{cornbelt_union_target.area / 1e6:,.0f} km²")

    # ============================================================
    # 5. FROZEN TARGET-YEAR SENTINEL SCENE MANIFEST
    # ============================================================


    def build_manifest_if_needed():
        if os.path.exists(SCENE_MANIFEST) and os.path.exists(TILE_INVENTORY):
            print(f"✓ Reusing frozen {YEAR} scene manifest:")
            print(" ", SCENE_MANIFEST)
            print("✓ Reusing tile inventory:")
            print(" ", TILE_INVENTORY)
            return

        if os.path.exists(SCENE_MANIFEST) or os.path.exists(TILE_INVENTORY):
            raise RuntimeError('Only one frozen input file exists. Restore the missing manifest/inventory; scene selection will not be silently replaced.')
        header(f"BUILDING FROZEN {YEAR} SENTINEL-2 MANIFEST")
        catalog = Client.open("https://earth-search.aws.element84.com/v1")
        search = catalog.search(
            collections=["sentinel-2-l2a"],
            bbox=list(cornbelt_union_4326.bounds),
            datetime=f"{START_DATE}T00:00:00Z/{END_DATE}T23:59:59Z",
            query={"eo:cloud_cover": {"lt": MAX_CLOUD_PCT}},
        )
        all_items = list(search.items())
        print("Scenes returned by bbox/cloud query:", len(all_items))

        scene_rows = []
        for item in all_items:
            tile = get_mgrs_tile(item)
            if not tile:
                continue
            if not all(key in item.assets for key in REQUIRED_ASSETS):
                continue

            cloud = item.properties.get("eo:cloud_cover")
            nodata = item.properties.get("s2:nodata_pixel_percentage")
            if cloud is None or nodata is None:
                continue
            cloud = float(cloud)
            nodata = float(nodata)
            if cloud >= MAX_CLOUD_PCT or nodata >= MAX_NODATA_PCT:
                continue

            try:
                geom = shape(item.geometry) if item.geometry else full_tile_geometry_from_href(item.assets["blue"].href)
            except Exception:
                continue
            if geom.is_empty or not geom.intersects(cornbelt_union_4326):
                continue

            dt = pd.Timestamp(item.datetime)
            row = {
                "tile": tile,
                "date": str(dt.date()),
                "datetime": dt.isoformat(),
                "cloud_pct": cloud,
                "nodata_pct": nodata,
                "item_id": item.id,
            }

            for band_name, asset_key in RAW_ASSETS.items():
                asset = item.assets[asset_key]
                scale, offset = get_radiometry(asset)
                row[f"{band_name}_href"] = asset.href
                row[f"{band_name}_scale"] = scale
                row[f"{band_name}_offset"] = offset
            row["SCL_href"] = item.assets["scl"].href
            scene_rows.append(row)

        scene_df = pd.DataFrame(scene_rows)
        if scene_df.empty:
            raise RuntimeError(f"No qualifying Sentinel-2 scenes were found for {YEAR}.")

        scene_df = (
            scene_df.sort_values(["tile", "date", "nodata_pct", "cloud_pct"])
            .drop_duplicates(subset=["tile", "date"], keep="first")
            .sort_values(["tile", "date"])
            .reset_index(drop=True)
        )

        tile_rows = []
        keep_tiles = []

        for tile, group in scene_df.groupby("tile", sort=True):
            first_href = group.iloc[0]["Blue_href"]
            tile_geom_4326 = full_tile_geometry_from_href(first_href)
            tile_geom_target = transform_geom(tile_geom_4326, "EPSG:4326", TARGET_CRS)
            roi_target = tile_geom_target.intersection(cornbelt_union_target)
            if roi_target.is_empty:
                continue

            overlap_km2 = roi_target.area / 1e6
            if overlap_km2 < MIN_TILE_OVERLAP_KM2:
                continue

            width, height, transform = snap_geometry_bounds_to_grid(roi_target, GRID_ANCHOR)
            overlapping_states = []
            for _, st in selected_target.iterrows():
                overlap = tile_geom_target.intersection(st.geometry)
                if not overlap.is_empty and overlap.area / 1e6 >= MIN_TILE_OVERLAP_KM2:
                    overlapping_states.append(st["abbr"])

            keep_tiles.append(tile)
            tile_rows.append(
                {
                    "tile": tile,
                    "states": ";".join(sorted(overlapping_states)),
                    "overlap_km2": overlap_km2,
                    "width": width,
                    "height": height,
                    "selected_dates": len(group),
                    "first_date": group["date"].min(),
                    "last_date": group["date"].max(),
                    "transform_a": transform.a,
                    "transform_b": transform.b,
                    "transform_c": transform.c,
                    "transform_d": transform.d,
                    "transform_e": transform.e,
                    "transform_f": transform.f,
                }
            )

        scene_df = scene_df[scene_df["tile"].isin(keep_tiles)].copy().reset_index(drop=True)
        if not tile_rows:
            raise RuntimeError('No qualifying Corn Belt tile footprints were found.')
        tile_df = pd.DataFrame(tile_rows).sort_values("overlap_km2", ascending=False)

        atomic_csv(scene_df, SCENE_MANIFEST)
        atomic_csv(tile_df, TILE_INVENTORY)

        print("Selected tile-date scenes:", len(scene_df))
        print("Corn Belt MGRS tiles:", len(tile_df))
        print("Frozen manifest:", SCENE_MANIFEST)
        print("Tile inventory:", TILE_INVENTORY)


    build_manifest_if_needed()
    scene_manifest = pd.read_csv(SCENE_MANIFEST, dtype={'tile': str})
    tile_inventory = pd.read_csv(TILE_INVENTORY, dtype={'tile': str})
    validate_manifest(scene_manifest, tile_inventory, config)
    MANIFEST_HASH = write_run_metadata(config, args, GRID_TEMPLATE, GRID_ANCHOR, TARGET_CRS)
    scene_manifest["date_obj"] = pd.to_datetime(scene_manifest["date"]).dt.date
    scene_manifest = scene_manifest.sort_values(["tile", "date_obj"]).reset_index(drop=True)

    # Rebuild deterministic tile metadata from frozen inventory + source bounds.
    tile_info = {}
    tile_states = {}
    for _, row in tile_inventory.iterrows():
        tile = str(row["tile"])
        group = scene_manifest[scene_manifest["tile"].astype(str) == tile].sort_values("date_obj")
        if group.empty:
            continue
        first_href = group.iloc[0]["Blue_href"]
        tile_geom_4326 = full_tile_geometry_from_href(first_href)
        tile_geom_target = transform_geom(tile_geom_4326, "EPSG:4326", TARGET_CRS)
        roi_target = tile_geom_target.intersection(cornbelt_union_target)
        tr = Affine(
            float(row["transform_a"]),
            float(row["transform_b"]),
            float(row["transform_c"]),
            float(row["transform_d"]),
            float(row["transform_e"]),
            float(row["transform_f"]),
        )
        if not np.allclose([tr.a, tr.b, tr.d, tr.e], [30, 0, 0, -30], rtol=0, atol=1e-9):
            raise RuntimeError(f'Frozen inventory has an invalid 30 m transform for {tile}.')
        grid_col, grid_row = (~GRID_ANCHOR) * (tr.c, tr.f)
        if not np.allclose([grid_col, grid_row], [round(grid_col), round(grid_row)], rtol=0, atol=1e-6):
            raise RuntimeError(f'Frozen inventory grid phase differs from the template for {tile}.')
        tile_info[tile] = {
            "roi_target": roi_target,
            "width": int(row["width"]),
            "height": int(row["height"]),
            "transform": tr,
            "overlap_km2": float(row["overlap_km2"]),
            "states": [x for x in str(row["states"]).split(";") if x],
        }
        tile_states[tile] = tile_info[tile]["states"]

    all_tiles = tile_inventory.sort_values("overlap_km2", ascending=False)["tile"].astype(str).tolist()
    print(f"\nFrozen {YEAR} scenes:", len(scene_manifest))
    print("Frozen MGRS tiles:", len(all_tiles))

    # ============================================================
    # 6. EARTH ENGINE — STRICT HISTORICAL TRUSTED LABELS
    # ============================================================

    header(f"EARTH ENGINE — STRICT {YEAR} TRUSTED LABELS")

    try:
        ee.Initialize(project=PROJECT_ID)
    except Exception:
        ee.Authenticate()
        ee.Initialize(project=PROJECT_ID)

    print("✓ Earth Engine initialized:", PROJECT_ID)


    def cdl_image(year):
        if year in args.cdl_assets:
            image = ee.Image(args.cdl_assets[year])
            bands = image.bandNames().getInfo()
            if 'cropland' not in bands:
                raise RuntimeError(f'CDL override for {year} requires a cropland band.')
            return image.select('cropland').toInt16()
        collection = ee.ImageCollection('USDA/NASS/CDL').filter(ee.Filter.calendarRange(year, year, 'year'))
        if int(collection.size().getInfo()) == 0:
            raise RuntimeError(f'CDL {year} is unavailable in USDA/NASS/CDL. Use --cdl-asset {year}=YOUR_ASSET with a cropland band, or --no-benchmark if only final truth is missing.')
        return ee.Image(collection.first()).select('cropland').toInt16()


    def build_trusted_target_image():
        imgs = [cdl_image(y) for y in HISTORICAL_YEARS]

        # Stable land-cover/crop class across all six historical years.
        stable = ee.Image(1)
        for img in imgs[1:]:
            stable = stable.And(img.eq(imgs[0]))

        # Strict corn-soy alternation only.
        cornsoy = ee.Image(1)
        for img in imgs:
            cornsoy = cornsoy.And(img.eq(1).Or(img.eq(5)))

        alternating = cornsoy
        for i in range(1, len(imgs)):
            alternating = alternating.And(imgs[i].neq(imgs[i - 1]))

        last = imgs[-1]  # target year minus one
        next_rotation = last.eq(1).multiply(5).add(last.eq(5).multiply(1))

        trusted = ee.Image(0)
        trusted = trusted.where(stable, last)
        trusted = trusted.where(alternating, next_rotation)
        return trusted.rename("trusted_class").toInt16()


    TRUSTED_EE = build_trusted_target_image()
    CDL_PREVIOUS_EE = cdl_image(PREVIOUS_YEAR)
    # Final-year truth is intentionally created only in the benchmark stage.

    # ============================================================
    # 7. EXACT-GRID EE DOWNLOAD
    # ============================================================


    def download_ee_exact(
        ee_image,
        template_path,
        output_path,
        local_geometry,
        out_dtype,
        out_nodata,
        mode,
        label,
    ):
        if valid_raster(output_path, count=1, dtype=out_dtype):
            with rasterio.open(template_path) as t, rasterio.open(output_path) as o:
                if (
                    t.width == o.width
                    and t.height == o.height
                    and t.transform.almost_equals(o.transform)
                    and t.crs == o.crs
                ):
                    return output_path

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        temp_path = output_path + ".partial.tif"
        if os.path.exists(temp_path):
            os.remove(temp_path)

        with rasterio.open(template_path) as template:
            width = template.width
            height = template.height
            transform = template.transform
            crs = template.crs

        if mode == "trusted":
            image = ee_image.unmask(0).toInt16()
        elif mode == "corn":
            image = ee_image.eq(1).unmask(REF_NODATA).toUint8()
        else:
            raise ValueError("Unknown mode")

        profile = {
            "driver": "GTiff",
            "height": height,
            "width": width,
            "count": 1,
            "dtype": out_dtype,
            "crs": crs,
            "transform": transform,
            "nodata": out_nodata,
            "compress": "DEFLATE",
            "tiled": True,
            "blockxsize": 256,
            "blockysize": 256,
            "BIGTIFF": "IF_SAFER",
        }

        row_blocks = int(np.ceil(height / EE_CHUNK_SIZE))
        col_blocks = int(np.ceil(width / EE_CHUNK_SIZE))
        total = row_blocks * col_blocks
        counter = 0

        with rasterio.open(temp_path, "w", **profile) as dst:
            for row_off in range(0, height, EE_CHUNK_SIZE):
                for col_off in range(0, width, EE_CHUNK_SIZE):
                    counter += 1
                    h = min(EE_CHUNK_SIZE, height - row_off)
                    w = min(EE_CHUNK_SIZE, width - col_off)
                    win = Window(col_off, row_off, w, h)
                    chunk_transform = window_transform(win, transform)
                    print(f"\r      {label}: chunk {counter}/{total}", end="", flush=True)

                    params = {
                        "crs": crs.to_string(),
                        "crs_transform": [
                            chunk_transform.a,
                            chunk_transform.b,
                            chunk_transform.c,
                            chunk_transform.d,
                            chunk_transform.e,
                            chunk_transform.f,
                        ],
                        "dimensions": f"{w}x{h}",
                        "format": "GEO_TIFF",
                    }

                    arr = None
                    last_error = None
                    for attempt in range(1, MAX_EE_ATTEMPTS + 1):
                        try:
                            url = image.getDownloadURL(params)
                            response = requests.get(url, timeout=300)
                            response.raise_for_status()
                            arr = response_to_array(response.content)
                            if arr.shape != (h, w):
                                raise RuntimeError(f"Unexpected shape {arr.shape}; expected {(h, w)}")
                            last_error = None
                            break
                        except Exception as exc:
                            last_error = exc
                            if attempt < MAX_EE_ATTEMPTS:
                                wait = 5 * attempt
                                print(f"\n        EE attempt {attempt} failed: {exc}")
                                print(f"        retrying in {wait} sec...")
                                time.sleep(wait)

                    if last_error is not None:
                        raise RuntimeError(f"EE download failed for {label}") from last_error

                    inside = geometry_mask(
                        [mapping(local_geometry)],
                        out_shape=(h, w),
                        transform=chunk_transform,
                        invert=True,
                    )

                    if mode == "trusted":
                        out = arr.astype(np.int16, copy=False)
                        out[~inside] = 0
                    else:
                        out = arr.astype(np.uint8, copy=False)
                        out[~inside] = REF_NODATA

                    dst.write(out, 1, window=win)

        print()
        os.replace(temp_path, output_path)
        return output_path

    # ============================================================
    # 8. TEMPORARY SENTINEL TILE CACHE
    # ============================================================


    def valid_temp_scene(path, info):
        return valid_raster(
            path,
            count=7,
            dtype="int16",
            width=info["width"],
            height=info["height"],
            transform=info["transform"],
            crs=TARGET_CRS,
        )


    def cache_scene_from_manifest(row, tile, output_path):
        info = tile_info[tile]
        width = info["width"]
        height = info["height"]
        transform = info["transform"]
        roi_target = info["roi_target"]

        if valid_temp_scene(output_path, info):
            with rasterio.open(output_path) as cached:
                tags = cached.tags()
            if tags.get('item_id') == str(row['item_id']) and tags.get('acquisition_date') == str(row['date']):
                return 'SKIPPED'
            print('      Cached scene metadata differs from the frozen manifest; rebuilding.')

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        temp_path = output_path + ".partial.tif"

        profile = {
            "driver": "GTiff",
            "height": height,
            "width": width,
            "count": 7,
            "dtype": "int16",
            "crs": TARGET_CRS,
            "transform": transform,
            "nodata": CACHE_NODATA,
            "compress": "DEFLATE",
            "predictor": 2,
            "zlevel": 4,
            "tiled": True,
            "blockxsize": 256,
            "blockysize": 256,
            "BIGTIFF": "IF_SAFER",
        }

        for attempt in range(1, MAX_SCENE_ATTEMPTS + 1):
            if os.path.exists(temp_path):
                os.remove(temp_path)
            sources = []
            vrts = []
            try:
                reflectance_sources = []
                for band_name in RAW_ASSETS:
                    href = row[f"{band_name}_href"]
                    scale = float(row[f"{band_name}_scale"])
                    offset = float(row[f"{band_name}_offset"])
                    src = rasterio.open(href)
                    sources.append(src)
                    vrt = WarpedVRT(
                        src,
                        crs=TARGET_CRS,
                        transform=transform,
                        width=width,
                        height=height,
                        resampling=Resampling.bilinear,
                        nodata=src.nodata,
                    )
                    vrts.append(vrt)
                    reflectance_sources.append((band_name, vrt, scale, offset))

                scl_src = rasterio.open(row["SCL_href"])
                sources.append(scl_src)
                scl_vrt = WarpedVRT(
                    scl_src,
                    crs=TARGET_CRS,
                    transform=transform,
                    width=width,
                    height=height,
                    resampling=Resampling.nearest,
                    nodata=scl_src.nodata,
                )
                vrts.append(scl_vrt)

                row_blocks = int(np.ceil(height / CACHE_BLOCK_SIZE))
                col_blocks = int(np.ceil(width / CACHE_BLOCK_SIZE))
                total_blocks = row_blocks * col_blocks
                counter = 0

                with rasterio.open(temp_path, "w", **profile) as dst:
                    for i, name in enumerate(BAND_NAMES, start=1):
                        dst.set_band_description(i, name)

                    dst.update_tags(
                        item_id=str(row["item_id"]),
                        mgrs_tile=tile,
                        acquisition_date=str(row["date"]),
                        source="Element84 Earth Search sentinel-2-l2a",
                        storage=f"temporary on-demand {YEAR} light runner",
                        reflectance_encoding="bands 1-6 = surface reflectance * 10000",
                        scl_encoding="band 7 = Sentinel-2 Scene Classification Layer",
                    )

                    for row_off in range(0, height, CACHE_BLOCK_SIZE):
                        for col_off in range(0, width, CACHE_BLOCK_SIZE):
                            counter += 1
                            h = min(CACHE_BLOCK_SIZE, height - row_off)
                            w = min(CACHE_BLOCK_SIZE, width - col_off)
                            win = Window(col_off, row_off, w, h)
                            block_transform = window_transform(win, transform)
                            inside = geometry_mask(
                                [mapping(roi_target)],
                                out_shape=(h, w),
                                transform=block_transform,
                                invert=True,
                            )

                            print(
                                f"\r      {tile} {str(row['date'])}: block {counter}/{total_blocks}",
                                end="",
                                flush=True,
                            )

                            for band_index, (_, vrt, scale, offset) in enumerate(reflectance_sources, start=1):
                                raw = vrt.read(1, window=win, masked=True).astype(np.float32)
                                reflectance = raw.filled(np.nan) * scale + offset
                                valid = inside & np.isfinite(reflectance)
                                out = np.full((h, w), CACHE_NODATA, dtype=np.int16)
                                if valid.any():
                                    encoded = np.rint(reflectance[valid] * 10000.0)
                                    encoded = np.clip(encoded, -32767, 32767).astype(np.int16)
                                    out[valid] = encoded
                                dst.write(out, band_index, window=win)

                            scl = scl_vrt.read(1, window=win, masked=True)
                            scl_mask = np.ma.getmaskarray(scl)
                            scl_values = scl.astype(np.int16).filled(CACHE_NODATA)
                            scl_valid = inside & (~scl_mask)
                            scl_out = np.full((h, w), CACHE_NODATA, dtype=np.int16)
                            scl_out[scl_valid] = scl_values[scl_valid]
                            dst.write(scl_out, 7, window=win)
                    print()

                for vrt in reversed(vrts):
                    vrt.close()
                for src in reversed(sources):
                    src.close()

                os.replace(temp_path, output_path)
                if not valid_temp_scene(output_path, info):
                    raise RuntimeError("Temporary scene validation failed after write.")
                return "CACHED"

            except Exception as exc:
                print(f"\n      attempt {attempt}/{MAX_SCENE_ATTEMPTS} failed: {exc}")
                traceback.print_exc(limit=1)
                for vrt in reversed(vrts):
                    try:
                        vrt.close()
                    except Exception:
                        pass
                for src in reversed(sources):
                    try:
                        src.close()
                    except Exception:
                        pass
                if os.path.exists(temp_path):
                    try:
                        os.remove(temp_path)
                    except Exception:
                        pass
                if attempt < MAX_SCENE_ATTEMPTS:
                    wait = 10 * attempt
                    print(f"      retrying in {wait} seconds...")
                    time.sleep(wait)
                else:
                    raise


    def ensure_tile_temp_scenes(tile, group):
        tile_temp = os.path.join(TEMP_ROOT, tile)
        os.makedirs(tile_temp, exist_ok=True)
        paths = []
        for _, row in group.iterrows():
            date_text = pd.Timestamp(row["date"]).strftime("%Y%m%d")
            out = os.path.join(tile_temp, f"{date_text}.tif")
            print(
                f"    Sentinel scene {date_text} | cloud={float(row['cloud_pct']):.2f}% "
                f"nodata={float(row['nodata_pct']):.2f}%"
            )
            result = cache_scene_from_manifest(row, tile, out)
            print("      ✓", result)
            paths.append(out)
        return paths

    # ============================================================
    # 9. TRAINING / CLASSIFICATION — SAME 30 m METHOD
    # ============================================================


    def get_balanced_training_pixels(trusted_path):
        with rasterio.open(trusted_path) as src:
            labels = src.read(1)
        valid = labels > 0
        classes = np.unique(labels[valid])
        rng = np.random.default_rng(RANDOM_SEED)
        selected_flat = []
        class_counts = {}
        for cls in classes:
            idx = np.flatnonzero(labels.ravel() == cls)
            class_counts[int(cls)] = int(len(idx))
            if len(idx) > MAX_SAMPLES_PER_CLASS:
                idx = rng.choice(idx, size=MAX_SAMPLES_PER_CLASS, replace=False)
            selected_flat.extend(idx.tolist())
        selected_flat = np.asarray(selected_flat, dtype=np.int64)
        rows, cols = np.unravel_index(selected_flat, labels.shape)
        y = labels.ravel()[selected_flat].astype(np.int16)
        return rows, cols, y, class_counts


    def build_training_cube(cache_paths, rows, cols):
        n_points = len(rows)
        n_dates = len(cache_paths)
        cube = np.full((n_points, n_dates, len(VARIABLE_ORDER)), np.nan, dtype=np.float32)
        for d, path in enumerate(cache_paths):
            date_text = os.path.splitext(os.path.basename(path))[0]
            print(f"      training temp scene {d + 1}/{n_dates}: {date_text}")
            sample = read_training_samples(path, rows, cols, CACHE_BLOCK_SIZE,
                                           read_mode=args.training_read_mode)
            refl_raw = sample[:6].astype(np.float32)
            scl = sample[6].astype(np.int16)
            good = scl != CACHE_NODATA
            good &= ~np.isin(scl, list(BAD_SCL))
            good &= np.all(refl_raw != CACHE_NODATA, axis=0)
            refl = refl_raw / 10000.0
            refl[:, ~good] = np.nan
            blue, green, red, nir, swir1, swir2 = refl
            with np.errstate(divide="ignore", invalid="ignore"):
                ndvi = (nir - red) / (nir + red + 1e-8)
                ndwi = (green - nir) / (green + nir + 1e-8)
            features = [blue, green, red, nir, swir1, swir2, ndvi, ndwi]
            for v, values in enumerate(features):
                cube[:, d, v] = values
            del sample, refl_raw, refl
            gc.collect()
        return cube


    def prepare_checkpoint_matrix(full_cube, date_indices):
        subset = full_cube[:, date_indices, :].copy()
        n_vars = subset.shape[2]
        point_median = np.nanmedian(subset, axis=1)
        global_median = np.nanmedian(subset.reshape(-1, n_vars), axis=0)
        global_median = np.where(np.isfinite(global_median), global_median, 0.0).astype(np.float32)
        for v in range(n_vars):
            fill = point_median[:, v].copy()
            fill[~np.isfinite(fill)] = global_median[v]
            for d in range(subset.shape[1]):
                missing = ~np.isfinite(subset[:, d, v])
                subset[missing, d, v] = fill[missing]
        return subset.reshape(subset.shape[0], -1).astype(np.float32), global_median


    def train_models(full_cube, labels, dates, tile):
        models = {}
        medians = {}
        checkpoint_indices = {}
        stats = []
        item_dates = [pd.Timestamp(d).date() for d in dates]

        for checkpoint, cutoff_text in CHECKPOINTS.items():
            cutoff = pd.Timestamp(cutoff_text).date()
            indices = [i for i, d in enumerate(item_dates) if d <= cutoff]
            checkpoint_indices[checkpoint] = indices
            print(f"\n    {checkpoint}: {len(indices)} dates through {cutoff}")
            if len(indices) < MIN_DATES_PER_CHECKPOINT:
                stats.append(
                    {"Tile": tile, "Checkpoint": checkpoint, "Status": "INSUFFICIENT_DATES", "Dates": len(indices)}
                )
                continue

            X, median = prepare_checkpoint_matrix(full_cube, indices)
            rf = RandomForestClassifier(
                n_estimators=N_TREES,
                max_features="sqrt",
                n_jobs=args.rf_jobs,
                random_state=RANDOM_SEED,
            )
            rf.fit(X, labels)
            models[checkpoint] = rf
            medians[checkpoint] = median
            status = "LOW_DATE_COUNT" if len(indices) == 1 else "TRAINED"
            stats.append(
                {
                    "Tile": tile,
                    "Checkpoint": checkpoint,
                    "Status": status,
                    "Dates": len(indices),
                    "Features": X.shape[1],
                    "Training_points": len(labels),
                    "Classes": len(np.unique(labels)),
                }
            )
            print("      ✓ RF trained")
            print("      Features:", X.shape[1])
            print("      Training points:", f"{len(labels):,}")
        return models, medians, checkpoint_indices, stats


    def read_cached_block(open_sources, window):
        h = int(window.height)
        w = int(window.width)
        cube = np.full((len(open_sources), len(VARIABLE_ORDER), h, w), np.nan, dtype=np.float32)
        for d, src in enumerate(open_sources):
            data = src.read(window=window)
            refl_raw = data[:6].astype(np.float32)
            scl = data[6].astype(np.int16)
            good = scl != CACHE_NODATA
            good &= ~np.isin(scl, list(BAD_SCL))
            good &= np.all(refl_raw != CACHE_NODATA, axis=0)
            refl = refl_raw / 10000.0
            refl[:, ~good] = np.nan
            blue, green, red, nir, swir1, swir2 = refl
            with np.errstate(divide="ignore", invalid="ignore"):
                ndvi = (nir - red) / (nir + red + 1e-8)
                ndwi = (green - nir) / (green + nir + 1e-8)
            features = [blue, green, red, nir, swir1, swir2, ndvi, ndwi]
            for v, values in enumerate(features):
                cube[d, v] = values
        return cube


    def prepare_block_features(full_cube, date_indices, global_median):
        subset = full_cube[date_indices, :, :, :].copy()
        has_data = np.any(np.isfinite(subset), axis=(0, 1))
        temporal_median = np.nanmedian(subset, axis=0)
        for v in range(subset.shape[1]):
            fill = temporal_median[v]
            fill = np.where(np.isfinite(fill), fill, global_median[v])
            for d in range(subset.shape[0]):
                missing = ~np.isfinite(subset[d, v])
                subset[d, v][missing] = fill[missing]
        X = (
            subset.transpose(2, 3, 0, 1)
            .reshape(subset.shape[2] * subset.shape[3], -1)
            .astype(np.float32)
        )
        return X, has_data


    def classify_tile(tile, cache_paths, models, medians, checkpoint_indices):
        outputs = {}
        missing = []
        for checkpoint in CHECKPOINTS:
            folder = os.path.join(TILE_OUT, checkpoint)
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{tile}_Our{checkpoint}{YEAR}_CornMask30m.tif")
            outputs[checkpoint] = path
            if checkpoint in models and not tile_output_valid(path, tile):
                missing.append(checkpoint)

        if not missing:
            print("    ✓ all trainable checkpoint tile masks already exist")
            return outputs

        sources = [rasterio.open(p) for p in cache_paths]
        template = sources[0]
        width, height = template.width, template.height
        profile = template.profile.copy()
        profile.update(
            {
                "count": 1,
                "dtype": "uint8",
                "nodata": OUTPUT_NODATA,
                "compress": "DEFLATE",
                "tiled": True,
                "blockxsize": 256,
                "blockysize": 256,
                "BIGTIFF": "IF_SAFER",
            }
        )

        writers = {}
        temp_paths = {}
        try:
            for checkpoint in missing:
                tmp = os.path.join(TEMP_ROOT, f"{tile}_{checkpoint}.partial.tif")
                if os.path.exists(tmp):
                    os.remove(tmp)
                temp_paths[checkpoint] = tmp
                writers[checkpoint] = rasterio.open(tmp, "w", **profile)
                writers[checkpoint].update_tags(
                    target_year=YEAR, checkpoint=checkpoint,
                    checkpoint_cutoff=CHECKPOINTS[checkpoint],
                    historical_cdl_years=','.join(map(str, HISTORICAL_YEARS)),
                    scene_manifest_sha256=MANIFEST_HASH,
                    seed=RANDOM_SEED, rf_trees=N_TREES,
                )

            total_blocks = int(np.ceil(height / BLOCK_SIZE)) * int(np.ceil(width / BLOCK_SIZE))
            counter = 0
            for row_off in range(0, height, BLOCK_SIZE):
                for col_off in range(0, width, BLOCK_SIZE):
                    counter += 1
                    h = min(BLOCK_SIZE, height - row_off)
                    w = min(BLOCK_SIZE, width - col_off)
                    win = Window(col_off, row_off, w, h)
                    print(f"\r    {tile}: block {counter}/{total_blocks}", end="", flush=True)
                    full_cube = read_cached_block(sources, win)
                    spatial_valid = np.any(np.isfinite(full_cube), axis=(0, 1)).reshape(-1)

                    for checkpoint in missing:
                        X, has_data = prepare_block_features(
                            full_cube,
                            checkpoint_indices[checkpoint],
                            medians[checkpoint],
                        )
                        valid = spatial_valid & has_data.reshape(-1)
                        out = np.full(h * w, OUTPUT_NODATA, dtype=np.uint8)
                        if valid.any():
                            predicted_classes = models[checkpoint].predict(X[valid])
                            out[valid] = (predicted_classes == 1).astype(np.uint8)
                        writers[checkpoint].write(out.reshape(h, w), 1, window=win)
                        del X, has_data, out
                    del full_cube
                    gc.collect()
            print()
        finally:
            for writer in writers.values():
                try:
                    writer.close()
                except Exception:
                    pass
            for src in sources:
                try:
                    src.close()
                except Exception:
                    pass

        for checkpoint in missing:
            os.replace(temp_paths[checkpoint], outputs[checkpoint])
            print(f"    ✓ {checkpoint} tile mask saved")
        return outputs

    # ============================================================
    # 10. TILE PRODUCTION — ON DEMAND
    # ============================================================

    header(f"{YEAR} LIGHTWEIGHT ON-DEMAND TILE PRODUCTION")

    # ------------------------------------------------------------------
    # ROBUST RESUME LEDGER
    # ------------------------------------------------------------------
    # Preserve terminal statuses from earlier runs.  The previous version
    # reset status_rows = [] on every launch, so tiles that were legitimately
    # unbuildable (for example, insufficient trusted corn labels) were
    # forgotten and retried on every restart.
    if os.path.exists(STATUS_CSV):
        try:
            ledger = pd.read_csv(STATUS_CSV, dtype={'Tile': str})
            if not {'Tile', 'Checkpoint', 'Status'}.issubset(ledger.columns):
                raise RuntimeError('Resume ledger lacks Tile/Checkpoint/Status columns.')
            if 'Year' in ledger and not pd.to_numeric(ledger['Year'], errors='coerce').eq(YEAR).all():
                raise RuntimeError('Resume ledger contains a different target year.')
            status_rows = ledger.to_dict('records')
            print(f"✓ Loaded existing resume ledger: {len(status_rows):,} rows")
        except Exception as exc:
            print("WARNING: could not read existing resume ledger:", exc)
            raise RuntimeError('Existing resume ledger cannot be read; restore it before rerunning.') from exc
    else:
        status_rows = []


    def latest_checkpoint_status(tile, checkpoint):
        """Return the most recent persisted status for one tile/checkpoint."""
        for row in reversed(status_rows):
            if (
                str(row.get("Tile", "")) == str(tile)
                and str(row.get("Checkpoint", "")) == str(checkpoint)
            ):
                value = row.get("Status", "")
                if pd.isna(value):
                    return ""
                return str(value)
        return ""


    for tile_number, tile in enumerate(all_tiles, start=1):
        tile_start = time.perf_counter()
        header(f"TILE {tile_number}/{len(all_tiles)} — {tile}")

        expected = {
            checkpoint: os.path.join(TILE_OUT, checkpoint, f"{tile}_Our{checkpoint}{YEAR}_CornMask30m.tif")
            for checkpoint in CHECKPOINTS
        }

        # Read the frozen manifest locally BEFORE downloading anything.
        # This lets resume logic recognize checkpoints that can never have
        # a mask because there were zero eligible scenes by that date.
        group = (
            scene_manifest[
                scene_manifest["tile"].astype(str) == str(tile)
            ]
            .copy()
            .sort_values("date_obj")
        )

        manifest_dates = [
            pd.Timestamp(d).date()
            for d in group["date_obj"].tolist()
        ]

        resolved = {}
        resolved_reason = {}

        # If this tile was already proven to have insufficient trusted labels,
        # that is a terminal methodological outcome, not work that should be
        # repeated after every restart.
        prior_label_skip = any(
            latest_checkpoint_status(tile, checkpoint)
            == "SKIPPED_INSUFFICIENT_LABELS"
            for checkpoint in CHECKPOINTS
        )

        for checkpoint, cutoff_text in CHECKPOINTS.items():
            output_ok = tile_output_valid(expected[checkpoint], tile)

            cutoff = pd.Timestamp(cutoff_text).date()
            has_dates = any(d <= cutoff for d in manifest_dates)

            if output_ok:
                resolved[checkpoint] = True
                resolved_reason[checkpoint] = "existing output"
                if not latest_checkpoint_status(tile, checkpoint).startswith('COMPLETE'):
                    status_rows.append({'Year': YEAR, 'Tile': tile, 'Checkpoint': checkpoint,
                                        'Status': 'COMPLETE_REUSED', 'Output': expected[checkpoint]})

            elif prior_label_skip:
                resolved[checkpoint] = True
                resolved_reason[checkpoint] = "previously skipped: insufficient trusted labels"

            elif not has_dates:
                resolved[checkpoint] = True
                resolved_reason[checkpoint] = "no eligible scenes by checkpoint"

                # Persist this terminal checkpoint state if it is not already
                # in the ledger.
                if latest_checkpoint_status(tile, checkpoint) != "INSUFFICIENT_DATES":
                    status_rows.append(
                        {
                            "Tile": tile,
                            "Checkpoint": checkpoint,
                            "Status": "INSUFFICIENT_DATES",
                            "Dates": 0,
                            "Output": expected[checkpoint],
                        }
                    )

            else:
                resolved[checkpoint] = False
                resolved_reason[checkpoint] = "needs processing"

        if all(resolved.values()):
            print("✓ Tile already resolved — no Sentinel download needed.")
            for checkpoint in CHECKPOINTS:
                print(
                    f"    {checkpoint}: {resolved_reason[checkpoint]}"
                )
            save_status(status_rows)
            if CLEAN_TEMP_AFTER_SUCCESS:
                shutil.rmtree(os.path.join(TEMP_ROOT, tile), ignore_errors=True)
            continue

        try:
            # group was already read above from the frozen manifest.
            if group.empty:
                raise RuntimeError("Frozen manifest contains no scenes for tile.")

            dates = group["date_obj"].tolist()
            print("States:", ", ".join(tile_states.get(tile, [])))
            print("Selected May-Aug dates:", len(group))

            print("\n    Downloading/reusing this tile's TEMPORARY Sentinel scenes...")
            cache_paths = ensure_tile_temp_scenes(tile, group)

            template_path = cache_paths[0]
            trusted_path = os.path.join(TRUSTED_CACHE, f"{tile}_TrustedLabels_{YEAR}.tif")
            print("\nTrusted-label cache:", trusted_path)
            download_ee_exact(
                TRUSTED_EE,
                template_path,
                trusted_path,
                cornbelt_union_target,
                "int16",
                0,
                "trusted",
                f"{tile} trusted labels",
            )

            rows, cols, labels, class_counts = get_balanced_training_pixels(trusted_path)
            n_points = len(labels)
            n_classes = len(np.unique(labels))
            n_corn = int(np.count_nonzero(labels == 1))

            print("Selected training points:", f"{n_points:,}")
            print("Selected classes:", n_classes)
            print("Selected corn points:", n_corn)
            print("Raw trusted class counts:", class_counts)

            if n_points < MIN_TRAIN_POINTS or n_classes < MIN_TRAIN_CLASSES or n_corn < MIN_CORN_POINTS:
                print("⚠ SKIPPED — insufficient trusted labels.")
                for checkpoint in CHECKPOINTS:
                    status_rows.append(
                        {
                            "Tile": tile,
                            "Checkpoint": checkpoint,
                            "Status": "SKIPPED_INSUFFICIENT_LABELS",
                            "Training_points": n_points,
                            "Classes": n_classes,
                            "Corn_points": n_corn,
                        }
                    )
                save_status(status_rows)
                if CLEAN_TEMP_AFTER_SUCCESS:
                    shutil.rmtree(os.path.join(TEMP_ROOT, tile), ignore_errors=True)
                continue

            print("\n    Building training feature cube from TEMPORARY local scenes...")
            training_cube = build_training_cube(cache_paths, rows, cols)

            models, medians, checkpoint_indices, training_stats = train_models(
                training_cube, labels, dates, tile
            )

            if KEEP_MODELS:
                model_tile_dir = os.path.join(MODEL_DIR, tile)
                os.makedirs(model_tile_dir, exist_ok=True)
                for checkpoint, model in models.items():
                    model_path = os.path.join(model_tile_dir, f"{tile}_{checkpoint}_RF_{YEAR}.joblib")
                    joblib.dump(
                        {
                            "model": model,
                            "global_variable_median": medians[checkpoint],
                            "variables": VARIABLE_ORDER,
                            "dates": [str(dates[i]) for i in checkpoint_indices[checkpoint]],
                            "target_year": YEAR,
                            "historical_cdl_years": HISTORICAL_YEARS,
                            "scene_manifest": SCENE_MANIFEST,
                        },
                        model_path + '.partial',
                    )
                    os.replace(model_path + '.partial', model_path)

            print("\n    Classifying from TEMPORARY local scenes...")
            outputs = classify_tile(tile, cache_paths, models, medians, checkpoint_indices)

            stats_lookup = {row["Checkpoint"]: row for row in training_stats}
            for checkpoint in CHECKPOINTS:
                info = stats_lookup.get(checkpoint, {})
                output = outputs.get(checkpoint)
                if output and tile_output_valid(output, tile):
                    status = info.get("Status", "COMPLETE")
                    if status == "TRAINED":
                        status = "COMPLETE"
                    elif status == "LOW_DATE_COUNT":
                        status = "COMPLETE_LOW_DATE_COUNT"
                else:
                    status = info.get("Status", "FAILED")

                status_rows.append(
                    {
                        "Tile": tile,
                        "Checkpoint": checkpoint,
                        "Status": status,
                        "Dates": info.get("Dates", np.nan),
                        "Features": info.get("Features", np.nan),
                        "Training_points": n_points,
                        "Classes": n_classes,
                        "Corn_points": n_corn,
                        "Output": output,
                    }
                )
            save_status(status_rows)

            del training_cube, models, medians
            gc.collect()

            if CLEAN_TEMP_AFTER_SUCCESS:
                tile_temp = os.path.join(TEMP_ROOT, tile)
                shutil.rmtree(tile_temp, ignore_errors=True)
                print("    ✓ temporary Sentinel scenes deleted for", tile)

            print(f"\n✓ {tile} finished in {(time.perf_counter() - tile_start) / 60:.1f} min")

        except KeyboardInterrupt:
            print("\nStopped by user. Temporary scenes for this tile are retained for resume.")
            raise
        except Exception as exc:
            print("\n!!! TILE FAILED — continuing !!!")
            print(exc)
            traceback.print_exc(limit=2)
            for checkpoint in CHECKPOINTS:
                status_rows.append(
                    {
                        "Tile": tile,
                        "Checkpoint": checkpoint,
                        "Status": "FAILED_TILE_EXCEPTION",
                        "Error": str(exc)[:1000],
                    }
                )
            save_status(status_rows)
            print("Temporary scenes retained for retry:", os.path.join(TEMP_ROOT, tile))
            gc.collect()

    # ============================================================
    # 11. CLEAN STATE MOSAICS — ALWAYS REBUILD FROM VALID TILES
    # ============================================================


    def state_tile_paths(state_abbr, checkpoint):
        paths = []
        for tile in all_tiles:
            if state_abbr not in tile_states.get(tile, []):
                continue
            path = os.path.join(TILE_OUT, checkpoint, f"{tile}_Our{checkpoint}{YEAR}_CornMask30m.tif")
            if tile_output_valid(path, tile):
                paths.append(path)
        return paths





    def build_clean_state_mosaic(state_abbr, checkpoint):
        out_dir = os.path.join(STATE_CLEAN_ROOT, checkpoint, state_abbr)
        out_path = os.path.join(out_dir, f'Our{checkpoint}{YEAR}_{state_abbr}_CornMask30m_CLEAN_REBUILT.tif')
        paths = state_tile_paths(state_abbr, checkpoint)
        if not paths:
            return None
        geom = state_geom[state_abbr]
        width, height, transform = snap_geometry_bounds_to_grid(geom, GRID_ANCHOR)
        # Always rebuild from current valid tiles; preserve the old finished file
        # until its replacement has been completely written and closed.
        return write_first_valid_mosaic(
            paths, out_path, geom, transform, width, height,
            block_size=args.mosaic_block_size,
            tags={'target_year': YEAR, 'checkpoint': checkpoint,
                  'historical_cdl_years': ','.join(map(str, HISTORICAL_YEARS)),
                  'scene_manifest_sha256': MANIFEST_HASH,
                  'mosaic_method': 'first valid tile, frozen inventory order'},
        )


    header(f"CLEAN REBUILD — {YEAR} STATE MOSAICS")
    state_summary_rows = []
    state_mask_paths = defaultdict(dict)

    for state_abbr in STATE_FIPS:
        print("\n" + "-" * 100)
        print(state_abbr)
        for checkpoint in CHECKPOINTS:
            path = build_clean_state_mosaic(state_abbr, checkpoint)
            state_mask_paths[state_abbr][checkpoint] = path
            if path is None:
                print(f"  {checkpoint}: NO OUTPUT")
                continue

            valid_area, corn_area = mask_area_counts(path)
            coverage = valid_area / state_area_km2[state_abbr] * 100

            state_summary_rows.append(
                {
                    "Year": YEAR,
                    "State": state_abbr,
                    "Checkpoint": checkpoint,
                    "Valid_area_km2": valid_area,
                    "State_coverage_pct": coverage,
                    "Predicted_corn_km2": corn_area,
                    "Path": path,
                }
            )
            print(f"  {checkpoint}: coverage={coverage:.3f}% | corn={corn_area:,.1f} km²")

    atomic_csv(pd.DataFrame(state_summary_rows, columns=["Year", "State", "Checkpoint", "Valid_area_km2", "State_coverage_pct", "Predicted_corn_km2", "Path"]), STATE_SUMMARY_CSV)

    # ============================================================
    # 12. BENCHMARK: PREVIOUS-YEAR CDL vs OUR ICDL vs FINAL-YEAR CDL
    # ============================================================


    def prepare_state_reference(state_abbr, reference_name, ee_image, template_path):
        out_dir = os.path.join(REFERENCE_CACHE, state_abbr)
        os.makedirs(out_dir, exist_ok=True)
        reference_year = int(reference_name.split('_')[-1])
        asset_override = args.cdl_assets.get(reference_year)
        source_suffix = '_asset_' + hashlib.sha256(asset_override.encode()).hexdigest()[:12] if asset_override else ''
        out_path = os.path.join(out_dir, f'{reference_name}{source_suffix}_Corn30m.tif')
        return download_ee_exact(
            ee_image,
            template_path,
            out_path,
            state_geom[state_abbr],
            "uint8",
            REF_NODATA,
            "corn",
            f"{state_abbr} {reference_name}",
        )


    def benchmark_state_checkpoint(state_abbr, checkpoint, refs):
        our_path = state_mask_paths[state_abbr][checkpoint]
        if not our_path or not valid_raster(our_path, count=1, dtype="uint8"):
            raise RuntimeError("Our state mask is missing.")

        truth_path = refs[f"CDL_{FINAL_YEAR}"]
        previous_path = refs[f"CDL_{PREVIOUS_YEAR}"]

        counts = {
            "Previous-year CDL": empty_counts(),
            "Our ICDL": empty_counts(),
        }
        common_n = 0

        with rasterio.open(our_path) as ours, rasterio.open(truth_path) as truth, rasterio.open(previous_path) as previous:
            if not (
                ours.width == truth.width == previous.width
                and ours.height == truth.height == previous.height
                and ours.transform.almost_equals(truth.transform)
                and ours.transform.almost_equals(previous.transform)
                and ours.crs == truth.crs == previous.crs
            ):
                raise RuntimeError("Reference alignment mismatch.")

            pixel_area_km2 = abs(ours.transform.a * ours.transform.e) / 1e6
            total_blocks = int(np.ceil(ours.height / METRIC_BLOCK_SIZE)) * int(
                np.ceil(ours.width / METRIC_BLOCK_SIZE)
            )
            counter = 0
            for row_off in range(0, ours.height, METRIC_BLOCK_SIZE):
                for col_off in range(0, ours.width, METRIC_BLOCK_SIZE):
                    counter += 1
                    h = min(METRIC_BLOCK_SIZE, ours.height - row_off)
                    w = min(METRIC_BLOCK_SIZE, ours.width - col_off)
                    win = Window(col_off, row_off, w, h)
                    print(
                        f"\r      {state_abbr} {checkpoint}: metric block {counter}/{total_blocks}",
                        end="",
                        flush=True,
                    )
                    a = ours.read(1, window=win)
                    t = truth.read(1, window=win)
                    p = previous.read(1, window=win)
                    common = np.isin(a, [0, 1]) & np.isin(t, [0, 1]) & np.isin(p, [0, 1])
                    if not common.any():
                        continue
                    truth_bool = t[common] == 1
                    prev_bool = p[common] == 1
                    our_bool = a[common] == 1
                    update_counts(counts["Previous-year CDL"], prev_bool, truth_bool)
                    update_counts(counts["Our ICDL"], our_bool, truth_bool)
                    common_n += int(common.sum())
            print()

        rows = []
        for mask_name, c in counts.items():
            metrics = counts_to_metrics(c, pixel_area_km2)
            metrics.update(
                {
                    "Year": YEAR,
                    "State": state_abbr,
                    "Checkpoint": checkpoint,
                    "Mask": mask_name,
                    "Common_coverage_pct": common_n * pixel_area_km2 / state_area_km2[state_abbr] * 100,
                }
            )
            rows.append(metrics)
        return rows, counts


    if RUN_STATE_BENCHMARK:
        try:
            CDL_FINAL_EE = cdl_image(FINAL_YEAR)
            benchmark_state = 'AVAILABLE'
        except Exception as exc:
            benchmark_state = 'UNAVAILABLE'
            RUN_STATE_BENCHMARK = False
            failures.append({'Year': YEAR, 'State': 'ALL', 'Error': str(exc)[:1000]})
            print(f'Final {FINAL_YEAR} CDL could not be loaded. Masks are retained; benchmark was not run: {exc}')
            atomic_csv(pd.DataFrame(columns=['Year', 'State', 'Checkpoint', 'Mask']), STATE_BENCHMARK_CSV)
            atomic_csv(pd.DataFrame(columns=['Year', 'Checkpoint', 'Mask']), BELT_BENCHMARK_CSV)

    if RUN_STATE_BENCHMARK:
        header(f"{YEAR} STATE + CORN BELT BENCHMARK")
        benchmark_rows = []
        pooled_counts = {
            checkpoint: {
                "Previous-year CDL": empty_counts(),
                "Our ICDL": empty_counts(),
            }
            for checkpoint in CHECKPOINTS
        }

        for state_abbr in STATE_FIPS:
            print("\n" + "=" * 100)
            print("BENCHMARK STATE:", state_abbr)
            print("=" * 100)

            template_path = state_mask_paths[state_abbr].get("August")
            if not template_path or not valid_raster(template_path, count=1, dtype="uint8"):
                failures.append({'Year': YEAR, 'State': state_abbr, 'Error': 'No August state mask; benchmark not run.'})
                print("No August state mask — skipping benchmark.")
                continue

            try:
                refs = {
                    f"CDL_{PREVIOUS_YEAR}": prepare_state_reference(state_abbr, f"CDL_{PREVIOUS_YEAR}", CDL_PREVIOUS_EE, template_path),
                    f"CDL_{FINAL_YEAR}": prepare_state_reference(state_abbr, f"CDL_{FINAL_YEAR}", CDL_FINAL_EE, template_path),
                }
                for checkpoint in CHECKPOINTS:
                    try:
                        rows, counts = benchmark_state_checkpoint(state_abbr, checkpoint, refs)
                        benchmark_rows.extend(rows)
                        for mask_name in pooled_counts[checkpoint]:
                            add_counts(pooled_counts[checkpoint][mask_name], counts[mask_name])
                    except Exception as exc:
                        failures.append({'Year': YEAR, 'State': state_abbr, 'Checkpoint': checkpoint, 'Error': str(exc)[:1000]})
                        print(f'BENCHMARK FAILURE {state_abbr} {checkpoint}: {exc}')
                atomic_csv(pd.DataFrame(benchmark_rows), STATE_BENCHMARK_CSV)

            except Exception as exc:
                print("BENCHMARK FAILURE:", exc)
                traceback.print_exc(limit=2)
                failures.append({"Year": YEAR, "State": state_abbr, "Error": str(exc)[:1000]})
                atomic_csv(pd.DataFrame(failures), BENCHMARK_FAILURES_CSV)

        state_benchmark_df = pd.DataFrame(benchmark_rows, columns=list(benchmark_rows[0]) if benchmark_rows else ["Year", "State", "Checkpoint", "Mask"])
        atomic_csv(state_benchmark_df, STATE_BENCHMARK_CSV)

        pooled_rows = []
        pooled_pixel_area_km2 = abs(GRID_ANCHOR.a * GRID_ANCHOR.e) / 1e6
        for checkpoint in CHECKPOINTS:
            for mask_name, counts in pooled_counts[checkpoint].items():
                metrics = counts_to_metrics(counts, pooled_pixel_area_km2)
                metrics.update({"Year": YEAR, "Checkpoint": checkpoint, "Mask": mask_name})
                pooled_rows.append(metrics)

        pooled_df = pd.DataFrame(pooled_rows)
        atomic_csv(pooled_df, BELT_BENCHMARK_CSV)

        header(f"POOLED 12-STATE {YEAR} BENCHMARK")
        if not pooled_df.empty:
            print(
                pooled_df[
                    [
                        "Checkpoint",
                        "Mask",
                        "Precision",
                        "Recall",
                        "F1",
                        "IoU",
                        "Accuracy",
                        "Predicted_corn_km2",
                        "Actual_corn_km2",
                        "Corn_area_bias_pct",
                        "N",
                    ]
                ].to_string(
                    index=False,
                    formatters={
                        "Precision": lambda x: f"{x:.4f}",
                        "Recall": lambda x: f"{x:.4f}",
                        "F1": lambda x: f"{x:.4f}",
                        "IoU": lambda x: f"{x:.4f}",
                        "Accuracy": lambda x: f"{x:.4f}",
                        "Predicted_corn_km2": lambda x: f"{x:,.1f}",
                        "Actual_corn_km2": lambda x: f"{x:,.1f}",
                        "Corn_area_bias_pct": lambda x: f"{x:+.2f}%",
                    },
                )
            )

    # ============================================================
    # 13. DONE
    # ============================================================

    header(f"{YEAR} LIGHTWEIGHT ICDL RUN FINISHED")
    print("Frozen scene manifest:")
    print(SCENE_MANIFEST)
    print("\nTile inventory:")
    print(TILE_INVENTORY)
    print("\nProduction root:")
    print(OUT_ROOT)
    print("\nClean state mosaics:")
    print(STATE_CLEAN_ROOT)
    print("\nState summary:")
    print(STATE_SUMMARY_CSV)
    print("\nGeneration status:")
    print(STATUS_CSV)
    if RUN_STATE_BENCHMARK:
        print("\nState benchmark:")
        print(STATE_BENCHMARK_CSV)
        print("\nPooled benchmark:")
        print(BELT_BENCHMARK_CSV)
    print("\nTemporary Sentinel scenes are deleted tile-by-tile after success.")
    print(f"{YEAR} CORN BELT LIGHTWEIGHT WORKFLOW FINISHED")


    atomic_csv(pd.DataFrame(failures, columns=['Year', 'State', 'Checkpoint', 'Error']), BENCHMARK_FAILURES_CSV)
    complete = terminal = retryable = 0
    for tile in all_tiles:
        for checkpoint in CHECKPOINTS:
            path = os.path.join(TILE_OUT, checkpoint, f'{tile}_Our{checkpoint}{YEAR}_CornMask30m.tif')
            status = latest_checkpoint_status(tile, checkpoint)
            if tile_output_valid(path, tile):
                complete += 1
            elif status in ('INSUFFICIENT_DATES', 'SKIPPED_INSUFFICIENT_LABELS'):
                terminal += 1
            else:
                retryable += 1
    missing_state_masks = len(STATE_FIPS) * len(CHECKPOINTS) - len(state_summary_rows)
    production_failed = retryable > 0 or missing_state_masks > 0
    if benchmark_state == 'AVAILABLE':
        benchmark_state = 'PARTIAL_FAILED' if failures else 'COMPLETE'
    status = 'NEEDS_RETRY' if production_failed else 'MASKS_COMPLETE'
    if not production_failed and benchmark_state == 'UNAVAILABLE':
        status = 'MASKS_COMPLETE_BENCHMARK_UNAVAILABLE'
    summary = {
        'Year': YEAR, 'Status': status, 'Tiles': len(all_tiles),
        'Complete_tile_checkpoints': complete,
        'Terminal_skipped_tile_checkpoints': terminal,
        'Retryable_tile_checkpoints': retryable,
        'State_month_masks': len(state_summary_rows),
        'Expected_state_month_masks': len(STATE_FIPS) * len(CHECKPOINTS),
        'Benchmark_status': benchmark_state, 'Benchmark_failures': len(failures),
        'Minutes': round((time.perf_counter()-started)/60, 2),
        'Production_root': OUT_ROOT,
    }
    atomic_csv(pd.DataFrame([summary]), config['year_summary_csv'])
    print('\nYear summary:', summary)
    print('Terminal skips are methodological gaps; examine state coverage in the state summary.')
    return summary



def write_production_tables(summaries, years, root_dir, include_benchmark=True):
    """Keep combined tables limited to the years requested in this invocation."""
    out = os.path.join(root_dir, 'ICDL_2022_2025_production', 'tables')
    os.makedirs(out, exist_ok=True)
    atomic_csv(pd.DataFrame(summaries), os.path.join(out, 'CornBelt_production_run_summary.csv'))
    tables = [('state_summary_csv', 'CornBelt_2022_2025_state_mask_summary.csv')]
    if include_benchmark:
        tables += [('state_benchmark_csv', 'CornBelt_2022_2025_state_benchmark.csv'),
                   ('belt_benchmark_csv', 'CornBelt_2022_2025_pooled_benchmark.csv')]
    eligible = {int(row['Year']) for row in summaries if row.get('Status') != 'FAILED_YEAR'}
    for key, name in tables:
        frames = []
        for year in years:
            if year not in eligible:
                continue
            path = year_config(year, root_dir)[key]
            if os.path.exists(path):
                try:
                    frame = pd.read_csv(path)
                except pd.errors.EmptyDataError:
                    continue
                frame['Year'] = year
                frames.append(frame)
        combined = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=['Year'])
        atomic_csv(combined, os.path.join(out, name))
    return out


def main(argv=None):
    args = parse_args(argv)
    print('Requested target years:', ', '.join(map(str, args.years)))
    print('Processing settings:',
          f'classification block={args.block_size}, scene-cache block={args.cache_block_size},',
          f'RF workers={args.rf_jobs}, GDAL threads={args.gdal_threads},',
          f'GDAL cache={args.gdal_cache_mb} MB, training reads={args.training_read_mode}')
    print('Resume uses the existing output folders, manifests, and ledger. Valid completed tiles are reused.')
    for year in args.years:
        config = year_config(year, args.root_dir)
        print(f"\n{year}: Sentinel {config['start_date']} through {config['end_date']}")
        print('  Trusted CDL labels:', ', '.join(map(str, config['historical_years'])))
        print('  Checkpoints:', dict(config['checkpoints']))
        print(f"  Benchmark: previous CDL {config['previous_year']} vs final CDL {config['final_year']}")
        print('  Manifest:', config['scene_manifest'])
        print('  Clean state masks:', config['state_clean_root'])
        print('  Resume ledger:', config['status_csv'])
    if not args.dry_run and not args.project_id:
        raise SystemExit('Set EE_PROJECT or pass --project-id with your Earth Engine project.')
    if args.dry_run:
        print('\nDry run complete. No network requests or filesystem writes were performed.')
        return 0
    load_dependencies(args)
    summaries = []
    failed = False
    for year in args.years:
        try:
            summary = run_year(year, args)
            failed |= summary['Status'] == 'NEEDS_RETRY' or summary['Benchmark_status'] == 'PARTIAL_FAILED'
        except KeyboardInterrupt:
            print('\nStopped. Rerun the same command to resume.')
            if summaries:
                write_production_tables(summaries, args.years, args.root_dir, not args.no_benchmark)
            return 130
        except Exception as exc:
            traceback.print_exc()
            summary = {'Year': year, 'Status': 'FAILED_YEAR', 'Error': str(exc)[:1000]}
            config = year_config(year, args.root_dir)
            atomic_csv(pd.DataFrame([summary]), config['year_summary_csv'])
            failed = True
            print(f'Year {year} failed. Its files are retained for resume; continuing with remaining years.')
        summaries.append(summary)
        write_production_tables(summaries, args.years, args.root_dir, not args.no_benchmark)
        gc.collect()
    header('PRODUCTION SUMMARY')
    print(pd.DataFrame(summaries).to_string(index=False))
    print('Combined tables:', os.path.join(args.root_dir, 'ICDL_2022_2025_production', 'tables'))
    if failed:
        print('Some work needs retry. Review the status/failure CSVs, then rerun this command.')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
