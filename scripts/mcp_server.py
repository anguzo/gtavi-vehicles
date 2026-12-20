#!/usr/bin/env python3
"""Read-only Streamable HTTP MCP for the public GTA VI tuning catalogue."""

import argparse
import json
import re
import unicodedata
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

PUBLIC_CATALOGUE = Path(__file__).resolve().parents[1] / "gta-vi-tuning.json"
Text = Annotated[str, Field(min_length=1, max_length=100)]
Query = Annotated[str, Field(max_length=100)]
Limit = Annotated[int, Field(ge=1, le=25, strict=True)]
Offset = Annotated[int, Field(ge=0, strict=True)]
PartKind = Literal["wheel_kit", "tire"]
READ_ONLY = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


def normalized(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    return " ".join(re.findall(r"[a-z0-9]+", "".join(
        char for char in value if not unicodedata.combining(char)
    ).replace("'", "").replace("’", "")))


def page(items, limit, offset):
    return {
        "total": len(items),
        "next_offset": offset + limit if offset + limit < len(items) else None,
        "items": items[offset:offset + limit],
    }


def create_server(host="127.0.0.1", port=8000, public_host=None):
    data = json.loads(PUBLIC_CATALOGUE.read_text(encoding="utf-8"))
    if data["visibility"] != "public" or "player" in data["sources"]:
        raise ValueError("The MCP requires the public catalogue.")
    cars = data["cars"]
    parts = {"wheel_kit": data["wheel_kits"], "tire": data["tires"]}
    allowed_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    if public_host:
        allowed_hosts.append(public_host)
    server = FastMCP(
        "GTA VI Tuning",
        instructions=(
            "Search for exact vehicle IDs before retrieving tuning. Cite sources. "
            "A stock panel, an installed reading, a preview, and an estimate are different. "
            "Never add an absolute outcome as a delta or infer fitment from catalogue membership."
        ),
        host=host,
        port=port,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
        ),
    )

    def car_summary(car_id, row):
        return {
            "id": car_id, "name": row["name"], "make": row["make"], "class": row["class"],
            "variant_type": row.get("variant_type"), "base_id": row.get("base_id"),
            "has_panel_readings": bool(row["baselines"]),
        }

    @server.tool(annotations=READ_ONLY)
    def search_vehicles(
        query: Query = "", require_panel: bool = False, limit: Limit = 10, offset: Offset = 0
    ) -> dict[str, Any]:
        """Find exact IDs for base vehicles and Standouts by name, make, or ID. Paginated."""
        key = normalized(query)
        matches = []
        for car_id, row in cars.items():
            if require_panel and not row["baselines"]:
                continue
            name, make = normalized(row["name"]), normalized(row["make"] or "")
            terms = (normalized(car_id), name, f"{make} {name}".strip())
            tokens = set(" ".join(terms).split())
            if set(key.split()) <= tokens or any(term.startswith(key) for term in terms):
                matches.append((key not in terms, car_id, row))
        return page([car_summary(key, row) for _, key, row in sorted(matches)], limit, offset)

    @server.tool(annotations=READ_ONLY)
    def list_parts(
        kind: PartKind, query: Query = "", limit: Limit = 15, offset: Offset = 0
    ) -> dict[str, Any]:
        """Find a wheel-kit or tire-family ID; tire search also matches branded tire names."""
        words = normalized(query).split()
        named = data["named_tires"] if kind == "tire" else {}
        items = []
        for part_id, row in parts[kind].items():
            aliases = [name for name, family in named.items() if family == part_id]
            if not all(word in normalized(" ".join([part_id, row["name"], *aliases])) for word in words):
                continue
            items.append({
                "id": part_id, **row, "source": data["sources"][row["source"]], "named_tires": aliases,
                "has_numeric_evidence": any(effect["part"] == part_id for effect in data["effects"]),
            })
        return page(items, limit, offset)

    @server.tool(annotations=READ_ONLY)
    def get_vehicle_tuning(
        vehicle_id: Text,
        wheel_kit_id: Text | None = None,
        tire_id: Text | None = None,
        starting_tire: Text | None = None,
        include_estimates: bool = True,
    ) -> dict[str, Any]:
        """Return exact-variant panels and part evidence. wheel_kit_id filters tire records by
        their fitted kit; tire_id is a family ID or exact branded name. When requesting a tire,
        specify the starting_tire as shown in the evidence to select a comparable estimate.
        No automatic stacking or projected final stats are returned."""
        car = cars.get(vehicle_id)
        if car is None:
            raise ValueError("Unknown vehicle_id; use search_vehicles to find an exact ID.")
        if wheel_kit_id is not None and wheel_kit_id not in parts["wheel_kit"]:
            raise ValueError("Unknown wheel_kit_id; use list_parts.")
        brand = tire_id if tire_id in data["named_tires"] else None
        family = data["named_tires"][brand] if brand else tire_id
        if family is not None and family not in parts["tire"]:
            raise ValueError("Unknown tire_id; use list_parts.")
        if starting_tire is not None and family is None:
            raise ValueError("starting_tire requires a tire_id.")

        effects = []
        for row in data["effects"]:
            if row["car"] != vehicle_id:
                continue
            if row["part"] in parts["tire"]:
                if family and row["part"] != family:
                    continue
                if brand and row.get("named_tire") != brand:
                    continue
                if wheel_kit_id and row.get("wheel_kit") != wheel_kit_id:
                    continue
                if starting_tire and row.get("starting_tire") != starting_tire:
                    continue
            elif (wheel_kit_id and row["part"] != wheel_kit_id) or (family and not wheel_kit_id):
                continue
            effects.append(row)

        estimates = []
        for row in data["estimates"] if include_estimates else []:
            kit_match = wheel_kit_id is not None and row["part"] == wheel_kit_id
            tire_match = (
                family is not None and not brand and row["part"] == family
                and wheel_kit_id is not None and row.get("wheel_kit") == wheel_kit_id
                and starting_tire is not None and row.get("starting_tire") == starting_tire
            )
            if not (kit_match or tire_match):
                continue
            samples = [effect for effect in data["effects"] if effect["id"] in row["sample_ids"]]
            estimates.append({**row, "samples": samples})

        sources = {row["source"] for row in [*car["baselines"], *effects]}
        sources.update(sample["source"] for row in estimates for sample in row["samples"])
        return {
            "vehicle": car_summary(vehicle_id, car), "metric_units": data["metric_units"],
            "baselines": car["baselines"], "observations": effects,
            "cross_car_estimates": estimates,
            "fitment": "not established by the catalogue; use exact-vehicle evidence",
            "notes": [
                "Missing observations are unknown, not zero.",
                "Estimates are fallback context, not proof of fitment or an exact result for this car.",
                "Do not add absolute values as deltas or apply a tire delta to a different starting setup.",
            ],
            "sources": {key: data["sources"][key] for key in sorted(sources)},
        }

    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--public-host", help="Exact public hostname (without scheme) behind HTTPS.")
    args = parser.parse_args()
    if args.public_host and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", args.public_host):
        parser.error("--public-host must be an exact hostname")
    create_server(args.host, args.port, args.public_host).run(transport="streamable-http")
