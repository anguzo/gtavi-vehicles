# GTA VI tuning JSON

The [public JSON](gta-vi-tuning.json) is the data source for a read-only MCP. An eligible [ChatGPT](https://chatgpt.com/) workspace can connect to the MCP without uploading the full file. The JSON remains available for download and includes actual coverage counts. A catalogue entry is not proof of fitment or of a measured effect.

> Using only this file, find the Declasse Yosemite 1500. Compare its stock-to-lift kit previews. Then compare what Rally and All-Terrain tires do with the Extreme Off-Road Lift already fitted. Cite each result and distinguish those previews from cross-car estimates.

Choose the exact variant in `cars`. `baselines` keeps confirmed stock, as-found, and setup-unspecified panels distinct. `wheel_kits` and `tires` use stable IDs; `named_tires` maps documented brand and style names to editorial families. Use `effects` by car and part before using `estimates`. Check `value_type`: an absolute reading after a kit is not a delta. Tire effects apply to their stated starting setup; a kit can already install a different tire. Missing values are unknown. Estimates summarize comparable rows by metric and include the sample size, range, and source row IDs.

## Run the MCP

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-mcp.txt
.venv/bin/python scripts/mcp_server.py
```

The local Streamable HTTP endpoint is `http://127.0.0.1:8000/mcp`. Tools:

- `search_vehicles`: find the exact ID for a base vehicle or Standout.
- `list_parts`: look up kit or tire-family IDs, including by branded tire name.
- `get_vehicle_tuning`: retrieve one variant’s panels and filter numeric observations by part and starting setup. For example, `{"vehicle_id":"yosemite-1500","wheel_kit_id":"extreme-off-road-lift","tire_id":"all-terrain"}` returns the kit evidence and the All-Terrain tire evidence scoped to that fitted kit. Cross-car estimates are separate; an exact brand lookup does not fall back to a family estimate.

For ChatGPT.com, run the server behind a public HTTPS endpoint on a host that can run Python. Configure it to listen on the platform’s assigned address and port, for example `python scripts/mcp_server.py --host 0.0.0.0 --port 8000 --public-host mcp.example.com`. The proxy must forward the configured `Host` header. The server serves only the public catalogue; it has no authentication and is intended for public data. In an eligible workspace with [custom MCP permissions](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt), add `https://mcp.example.com/mcp` as a custom MCP server with no authentication. GitHub Pages serves the JSON and cannot host this endpoint.

## Publish the catalogue to GitHub Pages

After pushing the approved files, set **Settings → Pages → Source** to **GitHub Actions** and manually run **Publish GTA VI tuning catalogue**. It rebuilds and uploads only the landing page and the public JSON. The download link is relative so it works under a repository subpath. The MCP can be deployed from the same revision on a Python host to query the same snapshot.

## Rebuild

```sh
python3 scripts/build_catalogue.py
```

The build is offline and uses Python's standard library. The normalized, pinned upstream input is `data/catalogue-snapshot.json`; `data/tuning.json` holds reviewed aliases and tuning evidence. To refresh the bulk data, download the [Leonida Bay](https://leonidabay.com/datos/vehiculos.json), [Timesaver](https://timesaver.gg/tools/gta-6/cars/data.json), and [GTA Atlas](https://atlasgta.com/data/vehicles.json) JSON exports, then pass the files in that order:

```sh
python3 scripts/build_catalogue.py --import-snapshots bay.json timesaver.json atlas.json
```

Review `unmatched_source_panels` rather than joining similar-looking vehicle names by guess. The normal build excludes private evidence. In this checkout, `python3 scripts/build_catalogue.py --include-player` additionally produces `data/local/gta-vi-tuning.json` for personal upload, with the original player's paired Stallion and Toros tire readings and corresponding estimates.

The adapted public compilation uses CC BY-SA 4.0. Individual source credits, URLs, licenses or terms where known, and transformation notes are in the output.
