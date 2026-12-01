# aus-housing-terminal

[![CI](https://github.com/vmemphis1/aus-housing-terminal/actions/workflows/ci.yml/badge.svg)](https://github.com/vmemphis1/aus-housing-terminal/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Licence](https://img.shields.io/badge/licence-MIT-green)

**Housing momentum for Australian cities, in your terminal.**

`aht` reads the monthly Cotality Home Value Index, rebuilds one revised monthly growth path for each of 17 regions, and charts the price gradient (the first derivative), its acceleration (the second derivative) and the residuals around them. The aim is to see tops and bottoms forming before they show up in annual figures.

![Market overview](docs/images/overview.png)

> [!NOTE]
> Every screenshot uses the bundled **demo data, which is synthetic**. This repository contains no Cotality figures. See [Using your own data](#using-your-own-data).

## Features

- **Market overview** of every capital, the combined indices and the rest of each state: phase, gradient, acceleration, months until the trend turns, momentum surprise, revisions and distance from the high.
- **City detail** with the index level, gradient and acceleration charts, past turning points and two-month warnings.
- **Residuals**: momentum surprises and revisions to first prints.
- **Prices and rents**: median house, unit and dwelling values, gross yields, weekly rents and vacancy.
- **Momentum map** with every region on one gradient-against-acceleration chart and a six-month trail.
- **Valuation table**: yields, value growth against rent growth, the house–unit spread and the unit/house price ratio.
- **CSV and JSON export**, SVG screenshots and a data validator.
- Fits any terminal from 80 columns wide. One dependency ([Rich](https://github.com/Textualize/rich)).

## Install

```bash
pipx install git+https://github.com/vmemphis1/aus-housing-terminal.git
```

Or with pip: `pip install git+https://github.com/vmemphis1/aus-housing-terminal.git`. Python 3.10 or newer.

## Quick start

```bash
aht                          # market overview
aht city sydney              # one region in detail
aht city mel --type units    # Melbourne units
aht city bne -s prices       # just prices, yields and rents
aht map --region syd         # momentum map with Sydney's last six months
aht valuation                # yields, rent gaps, vacancy
aht export signals -f csv    # latest signals as CSV
```

Regions can be given as codes (`syd`, `rnsw`) or names (`sydney`, `"regional nsw"`). Run `aht regions` for the full list and `aht --help` for every option.

## Screens

### City detail

![City detail](docs/images/city.png)

The index line is coloured by phase. White dots mark past turning points and triangles mark two-month warnings. Below it, the gradient chart shows revised monthly changes as bars, first prints as ticks and the gradient as a line.

### Residuals

![Residuals](docs/images/residuals.png)

### Prices and rents

![Prices and rents](docs/images/prices.png)

### Momentum map

![Momentum map](docs/images/map.png)

Markets tend to travel anticlockwise around the map: rising, top forming, falling, bottom forming.

### Valuation

![Valuation](docs/images/valuation.png)

## Commands

| Command | What it shows |
| --- | --- |
| `aht` or `aht overview` | Every region's phase and momentum |
| `aht city REGION` | One region in detail. `-s momentum\|residuals\|prices\|recent` shows one part |
| `aht map` | Gradient against acceleration for every region. `--region` adds a trail |
| `aht valuation` | Yields, value-versus-rent gaps, house–unit spreads, vacancy |
| `aht export WHAT` | `series`, `signals`, `turns` or `valuation` as CSV or JSON |
| `aht regions` | Region codes and names |
| `aht data info` | Which data is loaded and what it covers |
| `aht data validate` | Checks every file in the data folder |
| `aht data template MONTH` | A blank release file to fill in (`--rents` for a rental review) |

Most commands take `--type dwellings|houses|units`. Global options: `--data-dir DIR`, `--width N`, `--svg FILE` and `--no-color`.

## Using your own data

The terminal reads one JSON file per monthly release and one per quarterly rental review. It looks for them in this order:

1. `--data-dir DIR`
2. the `AHT_DATA_DIR` environment variable
3. a `private-data` folder in the current directory
4. the bundled demo data

To add a month:

```bash
aht data template 2026-11 > private-data/releases/2026-11.json
# fill in the figures from the release, leaving null for anything not published
aht data validate
```

`private-data/` is in `.gitignore`. Cotality's figures are proprietary, so keep them out of public repositories. The full schema is in [docs/data-format.md](docs/data-format.md).

## How it works

1. **Reconcile.** Monthly, quarterly, annual and from-peak changes from every release are combined by weighted least squares into one monthly growth path per region. Newer releases weigh more, so revisions flow through.
2. **Differentiate.** A quadratic fitted to the last six months of the log index gives the gradient (% a month) and the acceleration (change in the gradient a month).
3. **Classify.** The signs of the two give the phase. A ±0.03 dead-band on acceleration stops small wobbles flipping it.
4. **Project.** When the gradient and acceleration disagree, the gradient divided by the acceleration gives the months until the trend turns at today's curvature.
5. **Check the residuals.** Momentum surprises, revisions and valuation gaps show when the data is moving away from the trend.

The details are in [docs/methodology.md](docs/methodology.md).

## Charts in your terminal

Charts are drawn with Unicode braille characters, which pack eight dots into each character cell. Most terminals show them out of the box. If you see empty boxes instead of dots, pick a terminal font that includes braille or turn on font fallback.

## Development

```bash
git clone https://github.com/vmemphis1/aus-housing-terminal.git
cd aus-housing-terminal
pip install -e ".[dev]"
pytest
ruff check .
```

`python scripts/make_demo_data.py` rebuilds the demo data and `python scripts/screenshots.py` redraws the images in `docs/images` (needs Pillow).

## Disclaimer

This project is not affiliated with or endorsed by Cotality. It is a personal analysis tool, not financial advice. Projections describe the current curvature of the data and are not forecasts.

## Licence

[MIT](LICENSE)
