#!/usr/bin/env python3
"""Build a standalone GTA VI tuning JSON from reviewed, local data."""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "gta-vi-tuning.json"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
CC_BY_SA = "https://creativecommons.org/licenses/by-sa/4.0/"
ROAD_CLASSES = {
    "American muscle cars", "Compacts & hatchbacks", "Muscle & personal luxury cars",
    "Off-road & pickups", "Pickup trucks & off-road", "Sedans", "Sedans & station wagons",
    "Sports & supercars", "SUVs", "Trucks", "Vans",
}
PANEL = ("speed", "acceleration", "asphalt", "off_road", "strength")
SOURCES = {
    "leonida-bay": {
        "credit": "Data by Leonida Bay",
        "url": "https://leonidabay.com/datos/vehiculos.json",
        "license": CC_BY,
        "changes": "Filtered to selected released road classes and normalized identity fields.",
    },
    "timesaver": {
        "credit": "Timesaver.gg GTA 6 Cars List",
        "url": "https://timesaver.gg/tools/gta-6/cars/data.json",
        "license": CC_BY,
        "changes": "Selected numeric panel fields; retained field-level source links.",
    },
    "gta-atlas": {
        "credit": "GTA Atlas (https://atlasgta.com), CC BY-SA 4.0",
        "url": "https://atlasgta.com/data/vehicles.json",
        "license": CC_BY_SA,
        "changes": "Selected numeric panel fields; renamed GTABase traction to asphalt handling.",
    },
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink: {path}")
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def panel_values(mapping, fields):
    return {
        metric: value
        for field, metric in fields.items()
        if type(value := mapping.get(field)) in (int, float) and 0 <= value <= 10
    }


def import_snapshots(bay_path, timesaver_path, atlas_path):
    bay, timesaver, atlas = map(read, (bay_path, timesaver_path, atlas_path))
    if (
        bay["licencia"] != CC_BY
        or timesaver["license"] != "CC BY 4.0"
        or atlas["licence"]["url"] != CC_BY_SA
    ):
        raise ValueError("An upstream license changed; review before refreshing.")
    roster = [
        {
            "id": row["slug"],
            "name": row["nombre_en"],
            "make": row["fabricante"],
            "class": row["clase_en"],
            "roster_status": "released" if row["estado"] == "juego" else "single-source",
            "url": row["url_en"],
        }
        for row in bay["filas"]
        if row["estado"] in {"juego", "unafuente"} and row["clase_en"] in ROAD_CLASSES
    ]
    timesaver_metrics = dict(zip(("speed", "acceleration", "handling", "offroad", "durability"), PANEL))
    citations = {row["id"]: row["url"] for row in timesaver["sources"]}
    panels = []
    for row in timesaver["vehicles"]:
        fields = row.get("stats", {})
        values = panel_values({k: v.get("v") for k, v in fields.items()}, timesaver_metrics)
        if values:
            panels.append({
                "id": row["id"], "name": row["name"], "make": row.get("make"),
                "source": "timesaver", "kind": "reported_panel_setup_unspecified",
                "metrics": values,
                "metric_sources": {
                    metric: [citations[key] for key in fields[field]["src"]]
                    for field, metric in timesaver_metrics.items() if metric in values
                },
            })
    atlas_metrics = dict(zip(
        ("speed_rating", "acceleration", "traction", "off_road_handling", "strength"),
        PANEL,
    ))
    for row in atlas["rows"]:
        stats = row.get("stats") or {}
        values = panel_values(stats, atlas_metrics)
        if values and stats.get("measured_by") == "GTABase, published ratings":
            panels.append({
                "id": row["slug"], "name": row["name"], "make": row.get("manufacturer"),
                "source": "gta-atlas", "kind": "reported_panel_setup_unspecified",
                "metrics": values, "source_urls": row["sources"],
            })
    if not roster or not panels:
        raise ValueError("Snapshot import produced no roster or panel rows.")
    write(DATA / "catalogue-snapshot.json", {
        "roster_date": bay["actualizado"],
        "timesaver_date": timesaver["checked"],
        "sha256": {
            source: hashlib.sha256(Path(path).read_bytes()).hexdigest()
            for source, path in zip(SOURCES, (bay_path, timesaver_path, atlas_path))
        },
        "roster": sorted(roster, key=lambda row: row["id"]),
        "panels": sorted(panels, key=lambda row: (row["source"], row["id"])),
    })


def name_key(name, make):
    def words(value):
        text = unicodedata.normalize("NFKD", value or "")
        text = "".join(c for c in text if not unicodedata.combining(c))
        return re.findall(r"[a-z0-9]+", text.casefold().replace("’", "").replace("'", ""))

    manufacturer = words(make)
    parts = words(name)
    if manufacturer and parts[:len(manufacturer)] == manufacturer:
        parts = parts[len(manufacturer):]
    return tuple(manufacturer), tuple(sorted(parts))


def mean_estimates(effects):
    groups = defaultdict(list)
    for row in effects:
        if row.get("cohort"):
            groups[(row["part"], row["cohort"], row["kind"], row["value_type"],
                    row.get("wheel_kit"), row.get("starting_tire"))].append(row)
    estimates = []
    for group, rows in groups.items():
        part, cohort, kind, value_type, wheel_kit, starting_tire = group
        metrics = {}
        for metric in PANEL:
            by_car = defaultdict(set)
            for row in rows:
                if metric in row["metrics"]:
                    by_car[row["car"]].add(row["metrics"][metric])
            if len(by_car) < 2 or any(len(values) != 1 for values in by_car.values()):
                continue
            values = [next(iter(items)) for items in by_car.values()]
            metrics[metric] = {
                "mean": round(mean(values), 2), "min": min(values), "max": max(values),
                "cars": len(values),
            }
        if metrics:
            estimates.append({
                "part": part, "basis": cohort, "evidence_kind": kind,
                "value_type": value_type, "wheel_kit": wheel_kit, "starting_tire": starting_tire,
                "metrics": metrics, "sample_ids": [row["id"] for row in rows],
            })
    return estimates


def player_effects(path):
    data = read(path)
    builds = {row["id"]: row for row in data["configurations"]}
    panels = {
        row["configuration_id"]: row for row in data["observations"]
        if row["source_id"] == "player-brief" and row["category"] == "installed_panel"
    }
    results = []
    baseline = {}
    for key in panels:
        row = builds[key]
        kit = row["final"]["by_slot"]["wheel-kit"]
        if row.get("tire_treatment") == "no-separate-tire-reported":
            baseline[(row["variant_id"], row["comparison_group"], kit)] = panels[key]
    for key, after in panels.items():
        row = builds[key]
        car = row["variant_id"]
        parts = row["final"]["by_slot"]
        kit, tire = parts["wheel-kit"], parts.get("tire")
        before = baseline.get((car, row["comparison_group"], kit))
        if tire is None or before is None or after["scope"] != before["scope"]:
            continue
        metrics = {
            metric: round(value - before["metrics"][metric], 2)
            for metric, value in after["metrics"].items() if metric in before["metrics"]
        }
        results.append({
            "id": "delta-" + after["id"], "source": "player", "car": car, "part": tire,
            "kind": "player_reported_pair", "value_type": "delta", "metrics": metrics,
            "wheel_kit": kit, "starting_tire": "kit-only (exact tire unreported)",
            "cohort": "Player's paired kit-only and tire readings; patch and complete parts unknown",
            "context": after["scope"], "before_panel": before["metrics"], "after_panel": after["metrics"],
        })
    return results


def build(snapshot, reviewed, private=None):
    cars = {row["id"]: {**row, "baselines": []} for row in snapshot["roster"]}
    if len(cars) != len(snapshot["roster"]):
        raise ValueError("Duplicate car IDs in roster.")
    names = defaultdict(set)
    for car in cars.values():
        names[name_key(car["name"], car["make"])].add(car["id"])
        car.update(reviewed["vehicle_overrides"].get(car["id"], {}))
    unmatched = []
    for panel in snapshot["panels"]:
        key = f'{panel["source"]}:{panel["id"]}'
        matches = names[name_key(panel["name"], panel["make"])]
        target = reviewed["identity_map"].get(key)
        if target is None:
            if len(matches) != 1:
                unmatched.append(key)
                continue
            target = next(iter(matches))
        cars[target]["baselines"].append({
            k: v for k, v in panel.items() if k not in {"id", "name", "make"}
        })
    for car, rows in reviewed["baselines"].items():
        cars[car]["baselines"][0:0] = rows
    sources = {**SOURCES, **reviewed["sources"]}
    effects = list(reviewed["effects"])
    if private is not None:
        effects.extend(player_effects(private))
        sources["player"] = {"credit": "User-supplied readings", "visibility": "private"}
    parts = {**reviewed["wheel_kits"], **reviewed["tires"]}
    if len(parts) != len(reviewed["wheel_kits"]) + len(reviewed["tires"]):
        raise ValueError("A wheel kit and tire share an ID.")
    if len({row["id"] for row in effects}) != len(effects):
        raise ValueError("Duplicate tuning observation IDs.")
    for row in effects:
        if row["car"] not in cars or row["part"] not in parts or row["source"] not in sources:
            raise ValueError(f'Unresolved tuning observation: {row["id"]}')
    for car in cars.values():
        if car.get("base_id") and car["base_id"] not in cars:
            raise ValueError(f'Unknown base vehicle for {car["id"]}')
        if any(row["source"] not in sources for row in car["baselines"]):
            raise ValueError(f'Unknown panel source for {car["id"]}')
    for part in parts.values():
        if part["source"] not in sources:
            raise ValueError(f'Unknown part source for {part["name"]}')
    for row in reviewed["named_tires"].values():
        if row not in reviewed["tires"]:
            raise ValueError(f"Unknown named tire family: {row}")
    estimates = mean_estimates(effects)
    return {
        "dataset": "GTA VI road-vehicle tuning",
        "schema_version": 1,
        "public_data_license": CC_BY_SA,
        "visibility": "private" if private is not None else "public",
        "coverage": {
            "cars": len(cars), "cars_with_panel_readings": sum(bool(c["baselines"]) for c in cars.values()),
            "cars_with_all_five_in_one_panel": sum(
                any(set(PANEL) <= set(b["metrics"]) for b in c["baselines"]) for c in cars.values()
            ),
            "wheel_kits": len(reviewed["wheel_kits"]), "tire_families": len(reviewed["tires"]),
            "named_tires": len(reviewed["named_tires"]), "part_observations": len(effects),
            "parts_with_numeric_observations": len({row["part"] for row in effects}),
            "cross_car_estimates": len(estimates),
            "unmatched_source_panels": len(unmatched),
            "roster_snapshot": snapshot["roster_date"], "timesaver_snapshot": snapshot["timesaver_date"],
        },
        "usage": [
            "Use cars by exact ID. An as-found Standout is not the base vehicle. Do not mix baseline panels without stating the source and uncertainty.",
            "Use matching effects first; then use an estimate only for its stated starting setup. A projected result is not a measurement.",
            "A kit can replace the tires. Add a tire delta only if its starting kit and tire treatment match. An absolute result is never a delta.",
            "Catalogue membership does not establish fitment. No matching evidence means unknown, not zero or incompatible.",
            "The named tire index is a selection of game catalogue names; bicycle, aircraft and watercraft tuning is outside scope.",
            "Part labels grouped into a tire family do not establish that the named tires behave identically.",
        ],
        "metric_units": {**dict.fromkeys(PANEL, "displayed panel points out of 10"),
                         "road_rating": "displayed rating points", "off_road_rating": "displayed rating points"},
        "sources": sources,
        "upstream_snapshot_sha256": snapshot["sha256"],
        "cars": cars,
        "wheel_kits": reviewed["wheel_kits"],
        "tires": reviewed["tires"],
        "named_tires": reviewed["named_tires"],
        "effects": effects,
        "estimates": estimates,
        "unmatched_source_panels": unmatched,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-snapshots", nargs=3, metavar=("LEONIDA_BAY", "TIMESAVER", "GTA_ATLAS"))
    parser.add_argument("--include-player", action="store_true", help="Write an ignored private upload instead.")
    args = parser.parse_args()
    if args.import_snapshots:
        import_snapshots(*args.import_snapshots)
    private = DATA / "local/player-brief.json" if args.include_player else None
    path = DATA / "local/gta-vi-tuning.json" if private else OUT
    output = build(read(DATA / "catalogue-snapshot.json"), read(DATA / "tuning.json"), private)
    write(path, output)
    print(f'{path}: {output["coverage"]}')


if __name__ == "__main__":
    main()
