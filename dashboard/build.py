"""Turn matched county forecasts into one self-contained, offline HTML file."""
import argparse
import csv
import gzip
import json
import math
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
STATES = dict(zip("17 18 19 20 26 27 29 31 38 39 46 55".split(),
                  "IL IN IA KS MI MN MO NE ND OH SD WI".split()))
EXAMPLE = ["RESIDUAL_PLUS_TREND", "DIRECT_YIELD", "TREND_ONLY"]


def geography():
    with ZipFile(HERE / "dossier/dossier_figure_inputs.zip") as z:
        g = json.loads(gzip.decompress(z.read("conus_boundaries_5070.json.gz")))
    if g["crs"] != "EPSG:5070":
        raise ValueError("Unexpected boundary projection")
    codes = list(dict.fromkeys(f[:2] for f, _ in g["counties"]))
    points = [(x, y) for f, polys in g["counties"] if f[:2] in STATES
              for poly in polys for ring in poly for x, y in ring]
    left = min(x for x, y in points)
    top = max(y for x, y in points)
    width = max(x for x, y in points) - left
    height = top - min(y for x, y in points)

    def path(polys):
        return "".join("M" + " ".join(f"{round((x-left)/500)},{round((top-y)/500)}"
                       for x, y in ring) + "Z" for poly in polys for ring in poly)
    return dict(view=[round(width / 500), round(height / 500)],
                paths={f: path(p) for f, p in g["counties"] if f[:2] in STATES},
                borders=[path(p) for code, p in zip(codes, g["states"], strict=True) if code in STATES])


def read_predictions(source=None):
    """Use equal seed weights. Refuse partial runs and inconsistent actual yields."""
    demo = source is None
    if demo:
        files = [HERE / "example.csv.gz"]
    elif source.is_file():
        files = [source]
    elif (source / "county_predictions.csv").is_file():
        files = [source / "county_predictions.csv"]
    else:
        files = [d / "county_predictions.csv" for d in sorted(source.glob("seed_*")) if d.is_dir()]
    if not files:
        raise ValueError(f"No county_predictions.csv or seed_* runs found in {source}")
    cells, observed, configs = {}, {}, set()
    first = None
    for file in files:
        seen = set()
        config = file.parent / "run_config.json"
        if not demo and config.exists():
            meta = json.loads(config.read_text(encoding="utf-8"))
            key = (meta.get("model_version"), meta.get("seed"))
            if key[1] is not None and key in configs:
                raise ValueError(f"Duplicate seed in {file}")
            configs.add(key)
            if len({item[0] for item in configs}) > 1:
                raise ValueError("Use runs from one model version.")
        with (gzip.open if file.suffix == ".gz" else open)(file, "rt", newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if not demo and row["training_mask"] != "SAME_YEAR_CDL":
                    raise ValueError("Supply only same-year CDL training results.")
                year, day = int(row["year"]), int(row["doy"])
                county = row["FIPS"].strip().zfill(5)
                if county[:2] not in STATES or not county.isdigit() or len(county) != 5:
                    raise ValueError(f"Invalid Corn Belt FIPS {county}")
                actual = float(row["yield_bu_acre"])
                if observed.setdefault((year, county), actual) != actual:
                    raise ValueError(f"Observed yield differs for {county} in {year}")
                for mask in EXAMPLE if demo else [row["testing_mask"]]:
                    pred = float(row[mask if demo else "predicted_yield"])
                    key = (year, day, mask, county)
                    if key in seen or not all(map(math.isfinite, (pred, actual))):
                        raise ValueError(f"Duplicate or invalid values for {key} in {file}")
                    seen.add(key)
                    cells[key] = cells.get(key, 0.0) + pred
        if not seen or seen != cells.keys():
            raise ValueError(f"Missing or inconsistent county coverage in {file}")
        if first is not None and first != seen:
            raise ValueError("Seed runs have different county coverage")
        if first is None:
            first = seen
    data = {}
    for (year, day, mask, county), total in cells.items():
        data.setdefault(year, {}).setdefault(day, {}).setdefault(mask, {})[county] = [
            observed[year, county], total / len(files)]
    return data


def build(source, output):
    data = read_predictions(source)
    payload = dict(data=data, demo=source is None, states=STATES,
                   names=json.loads((HERE / "counties.json").read_text()), **geography())
    template = (HERE / "template.html").read_text(encoding="utf-8")
    encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    if output.suffix.lower() != ".html" or output.resolve() == (HERE / "template.html").resolve():
        raise ValueError("Choose a new HTML output path.")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template.replace("/*PAYLOAD*/null", encoded), encoding="utf-8")
    print(f"Created {output} for {sorted(data)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="Archived target comparison using final CDL")
    source.add_argument("--results", type=Path, help="Prediction CSV, single run or parent of seed_* runs")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    build(args.results, args.output or Path("outputs/example.html" if args.demo else "outputs/atlas.html"))
