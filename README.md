# aus-housing-terminal

[![CI](https://github.com/vmemphis1/aus-housing-terminal/actions/workflows/ci.yml/badge.svg)](https://github.com/vmemphis1/aus-housing-terminal/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Licence](https://img.shields.io/badge/licence-MIT-green)

**Housing momentum for Australian cities, in your browser or your terminal.**

`aht` fetches the monthly Cotality Home Value Index as soon as it is published, rebuilds one revised monthly growth path for each of 17 regions, and charts the price gradient (the first derivative), its acceleration (the second derivative) and the residuals around them. The aim is to see tops and bottoms forming before they show up in annual figures.

![Market overview](docs/images/overview.png)

> [!NOTE]
> Every screenshot uses the bundled **demo data, which is synthetic**. This repository contains no Cotality or SQM Research figures. Real figures are downloaded to a git-ignored folder on your machine. See [Where the data comes from](#where-the-data-comes-from).

## Features

- **Web app** (`aht serve`) with interactive charts, light and dark themes, and a table view behind every chart.
- **Automatic updates.** The app checks Cotality's website on a schedule that follows its release cycle (every three hours in the first week of a month until the new release is in, daily otherwise), downloads each new Home Value Index PDF and reads the figures out of it. Weekly asking rents and monthly vacancy rates for the capitals and Australia come from SQM Research's website, checked every 12 hours. No typing in numbers.
- **Market overview** of every capital, the combined indices and the rest of each state: phase, gradient, acceleration, months until the trend turns, momentum surprise, revisions and distance from the high.
- **City detail** with the index level, gradient and acceleration charts, past turning points and two-month warnings on revised history.
- **Signal replay** with the warnings available at publication, later outcomes, hit rate, false alarms, turn coverage and lead times.
- **Residuals**: momentum surprises and revisions to first prints.
- **Prices and rents**: median house, unit and dwelling values, gross yields, weekly asking rents and vacancy rates.
- **Momentum map** with every region on one gradient-against-acceleration chart and a six-month trail.
- **Valuation table**: yields, value growth against rent growth, the house–unit spread and the unit/house price ratio.
- **CSV and JSON export**, SVG screenshots and a data validator.
- A terminal version of every screen that fits any terminal from 80 columns wide.
- Two dependencies: [Rich](https://github.com/Textualize/rich) for the terminal and [pdfplumber](https://github.com/jsvine/pdfplumber) to read the release PDFs. The web server uses only the standard library.

## Install

```bash
pipx install git+https://github.com/vmemphis1/aus-housing-terminal.git
```

Or with pip: `pip install git+https://github.com/vmemphis1/aus-housing-terminal.git`. Python 3.10 or newer.

## Quick start

```bash
aht serve --open
```

This starts the web app at <http://localhost:8050> and opens it in your browser. On the first run it downloads every Home Value Index release Cotality has published since September 2025, which takes a minute or two; until then you see the demo data. After that, while it is running, it checks every three hours in the first week of each month until that month's release is in, and once a day the rest of the time. It also reads SQM Research's weekly rents and vacancy rates, and checks them again every 12 hours. The figures are saved in `./private-data`.

To fetch without starting the app, for example from a daily cron job:

```bash
aht fetch
```

### Mac app

To open Aus Housing Terminal like any other app, without keeping a Terminal window open, double-click `install-app.command` in your copy of this repository once. It adds Aus Housing Terminal to the Applications folder in your home folder and opens it.

After that, open it from Spotlight or the Dock. It runs `aht serve` in the background and opens <http://localhost:8050> in your browser when it's ready. It runs from the project folder, so the figures are kept in that folder's `private-data`, or in `AHT_DATA_DIR` if you've set it. Click the Dock icon to bring the page back if you close it. When you're finished, right-click the Dock icon and choose **Quit**, and the server stops too.

- The app uses the Python setup from **Install** above, or the project's `.venv` folder if it has one.
- If something goes wrong, the app shows a message with a **Show Log** button. The log is kept in `~/Library/Logs/Aus Housing Terminal.log`.
- The first time it opens, your Mac may ask whether Aus Housing Terminal can use the folder the project is in. Choose **Allow**.
- If you move or rename the project folder, double-click `install-app.command` again.

### Raspberry Pi

You can run Aus Housing Terminal on a Raspberry Pi and use it from your other devices over [Tailscale](https://tailscale.com). It needs the 64-bit version of Raspberry Pi OS. On the Pi, open Terminal and run:

```bash
git clone https://github.com/vmemphis1/aus-housing-terminal.git
cd aus-housing-terminal
bash pi/install.sh
```

The script installs what Aus Housing Terminal needs and sets up Tailscale if it isn't there yet. If the Pi isn't signed in to Tailscale, it shows a link. Open the link on any device and sign in. Then it starts Aus Housing Terminal as a service that starts by itself whenever the Pi turns on, and shares port 8050 with your Tailscale network only. When it's finished, it shows the address to open, such as `http://raspberrypi:8050/`.

- The Pi fetches its own figures on the first start, which can take a few minutes. Until then you see the demo data. The figures are kept in the project's `private-data` folder on the Pi.
- To see what the service is doing, run `journalctl -fu aus-housing-terminal` on the Pi.
- To update, run `git pull` in the project folder, then `bash pi/install.sh` again.
- To stop it for good, run `sudo systemctl disable --now aus-housing-terminal` and `sudo tailscale serve --tcp 8050 off`.

### In the terminal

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

Markets tend to travel clockwise around the map: rising, top forming, falling, bottom forming.

### Valuation

![Valuation](docs/images/valuation.png)

## Commands

| Command | What it does |
| --- | --- |
| `aht serve` | Runs the web app and fetches new releases, rents and vacancy rates automatically. `--open`, `--port N`, `--interval HOURS` (fixed interval for Cotality instead of the release-cycle schedule), `--no-fetch`, `--host` |
| `aht fetch` | Downloads any new Cotality releases and SQM Research rents and vacancy rates now |
| `aht` or `aht overview` | Every region's phase and momentum |
| `aht city REGION` | One region in detail. `-s momentum\|residuals\|prices\|recent` shows one part |
| `aht map` | Gradient against acceleration for every region. `--region` adds a trail |
| `aht valuation` | Yields, value-versus-rent gaps, house–unit spreads, vacancy |
| `aht replay` | Publication-time warnings. Use `--region SYD` to filter or `--all-signals` to include quiet months |
| `aht export WHAT` | `series`, `signals`, `turns`, `valuation` or `replay` as CSV or JSON |
| `aht regions` | Region codes and names |
| `aht data info` | Which data is loaded and what it covers |
| `aht data validate` | Checks every file in the data folder |
| `aht data template MONTH` | A blank release file to fill in (`--rents` for a rental review) |

Most commands take `--type dwellings|houses|units`. Global options: `--data-dir DIR`, `--width N`, `--svg FILE` and `--no-color`.

## Signal replay

Open **Replay** in the web app (`#/replay`), choose a property type and region, and select **All signals** to see each eligible publication. For an offline run, start `aht serve --no-fetch`. With no local releases the demo uses synthetic figures and assumed publication dates.

```bash
aht replay
aht replay --region sydney --type units --all-signals
aht export replay -f csv
aht export replay -f json
```

The City chart shows history as revised today. Replay rebuilds the model using only the files published by each date. It needs eight consecutive monthly observations. Warnings are judged against revised turns one to nine months **after publication**. A complete four-month confirmation period is required even for the last candidate turn. Short histories can have no judged warnings. A dash means the rate or lead time is undefined.

CSV contains all eligible rows. JSON includes these rows and the overall and regional scorecards, also available locally at `/api/replay?type=dwellings`. Keep exports containing real data private. See [publication dates](docs/data-format.md#release-files) and [scoring and limitations](docs/methodology.md#8-publication-time-replay).

## Where the data comes from

Cotality publishes each month's Home Value Index on the first working day of the month, in an article on [cotality.com/au](https://www.cotality.com/au/insights) that links to a PDF of the results. `aht serve` and `aht fetch`:

1. read Cotality's site map and list its Australian articles,
2. open the articles they have not seen before and collect the PDF links,
3. download each Home Value Index PDF, read the index tables (month, quarter and annual change, gross yield and median value for dwellings, houses and units in 17 regions) and the change-from-peak table, and
4. save one file per month to `private-data/releases/YYYY-MM.json`.

What has been read is remembered in `private-data/.fetch-state.json`, so later checks only open new articles. Each month keeps the figures as they were first published, so later revisions show up as revisions. A file you entered by hand is never overwritten. The **Data** screen shows every PDF found, what happened to it and when the next check is due.

Some things still need a person:

- **Two early releases (August and September 2025) are scanned images** with no text to read. The Data screen flags them. To include those months, fill them in by hand as below.
- **Rents and vacancy rates outside the capitals.** SQM Research (below) covers the capitals, the capital city average and Australia. For the other rows, add Cotality's Quarterly Rental Review by hand as below. It is only available through a sign-up form, so it is not downloaded.
- **If Cotality changes its website or PDF layout,** a check reports the problem on the Data screen and in `aht fetch`, and nothing is saved until the parser is updated.

### Rents and vacancy rates

[SQM Research](https://sqmresearch.com.au) publishes weekly asking rents and monthly rental vacancy rates on its website. `aht serve` and `aht fetch` read them from:

- the **weekly rents** pages: the median advertised rent for houses, units and all dwellings ("combined") in each of the eight capitals, the capital city average and Australia, every week since August 2009, and
- the **vacancy rates** pages: the share of rental stock advertised for three weeks or more, each month since January 2005, for each capital and Australia.

They are saved to `private-data/sqm/weekly-rents.json` and `private-data/sqm/vacancy.json`. While `aht serve` is running it checks every 12 hours. A check reads Sydney's page first and reads the other pages only if Sydney has a newer reading than the saved files, so a check that finds nothing new reads two pages. The **Data** screen shows the last check and what it found.

Where SQM Research covers a region, its figures are used for the rent tile, the rent and vacancy charts and the Valuation columns. Rent growth is the latest week against the same week a year earlier, and the vacancy change is over twelve months. Other regions use rental review files, if you add them.

SQM's figures are asking rents: the median of rents in advertisements, not of signed leases. They will differ from the rents in Cotality's rental review.

### Adding figures by hand

The app reads one JSON file per monthly release and one per quarterly rental review, plus the SQM Research files the fetcher writes. It looks for them in this order:

1. `--data-dir DIR`
2. the `AHT_DATA_DIR` environment variable
3. a `private-data` folder in the current directory
4. the bundled demo data (the terminal only; the web app shows it until the first fetch finishes)

```bash
aht data template 2026-12 --rents > private-data/rents/2026-12.json
# fill in the figures, leaving null for anything not published
aht data validate
```

The web app picks up new or changed files straight away. The full schema is in [docs/data-format.md](docs/data-format.md).

### Keep the figures private

Cotality's and SQM Research's figures are proprietary. They are saved only in `private-data/`, which is in `.gitignore`. The web server listens on `127.0.0.1` by default, so only your own machine can reach it. Do not publish the folder, commit it, or put the server on the internet.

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

This project is not affiliated with or endorsed by Cotality or SQM Research. It reads Cotality's public media releases and SQM Research's public rents and vacancy pages for personal analysis. SQM Research's website says its data is for personal reference only. Check each provider's terms of use before using the figures for anything else. It is a personal analysis tool, not financial advice. Projections describe the current curvature of the data and are not forecasts.

## Licence

[MIT](LICENSE)
