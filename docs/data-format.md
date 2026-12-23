# Data format

`aht` reads plain JSON files from a data folder. There is one file per monthly index release and one file per quarterly rental review.

`aht serve` and `aht fetch` write the release files for you from Cotality's published PDFs, and SQM Research's weekly rents and vacancy rates into `sqm/` (see the README). You only need to write files by hand for rental reviews, for the two early releases that are scanned images, or if you would rather not fetch.

```
private-data/
├── .fetch-state.json      written by the fetcher: what it has read and when
├── releases/
│   ├── 2026-09.json
│   └── 2026-10.json
├── rents/
│   ├── 2026-06.json
│   └── 2026-09.json
└── sqm/                   written by the fetcher from SQM Research's website
    ├── weekly-rents.json
    └── vacancy.json
```

## Where the terminal looks

1. The folder given with `--data-dir`.
2. The folder in the `AHT_DATA_DIR` environment variable.
3. A folder called `private-data` in the current directory, if it has a `releases` folder inside.
4. The demo data bundled with the package.

`private-data/` is listed in `.gitignore`, so real figures never get committed by accident.

## Release files

Name each file after the month the results are *as at* (`releases/2026-10.json`). The figures below are made up.

```json
{
  "asAt": "2026-10",
  "published": "2026-11-02",
  "source": "Home Value Index, October 2026",
  "regions": {
    "SYD": {
      "dwellings": {"m": -0.6, "q": -1.4, "a": 2.2, "yield": 3.1, "median": 1200000,
                    "from_peak": -1.9, "peak": "2026-06"},
      "houses": {"m": -0.7, "q": -1.7, "a": 1.8, "yield": 2.8, "median": 1480000},
      "units": {"m": -0.3, "q": -0.8, "a": 3.1, "yield": 3.9, "median": 860000}
    }
  }
}
```

| Field | Meaning |
| --- | --- |
| `m` | Change over the month, % |
| `q` | Change over the three months, % |
| `a` | Change over the twelve months, % |
| `yield` | Gross rental yield, % |
| `median` | Median value, $ |
| `from_peak` | Dwellings only. Change since the most recent peak, % |
| `peak` | Dwellings only. The month of that peak, like `"2026-06"` |

Every field is optional. Use `null` or leave a field out when a release does not publish it. Houses and units can be left out entirely.

Files the fetcher writes also carry an `origin` object with the PDF and article they came from and when they were fetched. The fetcher never overwrites a file without one, so a file you wrote by hand always wins. To have the fetcher redo a month, delete its file and the matching entry under `pdfs` in `.fetch-state.json`.

For **Replay**, `asAt` identifies the reference month and `published` gives the publication day in `YYYY-MM-DD` format. Hand-entered releases can use the top-level date shown above. For fetched files Replay reads `origin.published`, the source article date. The download time has no role. Missing or invalid dates, including dates before the reference month ends, exclude that file from Replay only. The synthetic demo assumes the first of the following month for missing dates.

**Do not edit older files when a new release revises history.** Each file should record what was published at the time. The model reconciles all of them, and the differences become the revisions shown on screen.

## Rental review files

Name each file after the last month of the quarter (`rents/2026-09.json`).

```json
{
  "asAt": "2026-09",
  "source": "Quarterly Rental Review, September quarter 2026",
  "regions": {
    "SYD": {
      "dwellings": {"rent": 800, "q": 1.0, "a": 4.1},
      "houses": {"rent": 850, "q": 1.2, "a": 4.4},
      "units": {"rent": 740, "q": 0.8, "a": 3.6},
      "vacancy": 1.5
    }
  }
}
```

| Field | Meaning |
| --- | --- |
| `rent` | Median weekly rent, $ |
| `q` | Change in rent over the quarter, % |
| `a` | Change in rent over the year, % |
| `vacancy` | Rental vacancy rate, % |

The rental review covers the eight capitals and the combined capitals, combined regionals and national figures. Where the SQM Research files cover a region, the app uses them instead.

## SQM Research files

The fetcher writes these two files. It replaces each region's history with SQM's latest every time the region's page has something new, so there is no need to edit them. If one is damaged, the next check rebuilds it. The figures below are made up.

`sqm/weekly-rents.json` holds one row per weekly reading, oldest first. SQM dates its readings the 1st, 8th, 15th and 22nd of each month, and `week_ending` is the week its table gives for the latest one.

```json
{
  "source": "SQM Research weekly rents: median advertised rents, $ a week",
  "columns": ["date", "houses", "units", "dwellings"],
  "regions": {
    "SYD": {
      "page": "https://sqmresearch.com.au/property/weekly-rents?region=nsw-Sydney&type=c",
      "week_ending": "2026-12-04",
      "rows": [
        ["2026-11-22", 1150.0, 735.5, 905.25],
        ["2026-12-01", 1160.0, 740.0, 910.0]
      ],
      "fetched": "2026-12-05T01:00:00+00:00"
    }
  }
}
```

`sqm/vacancy.json` holds one row per month: the vacancy rate in % and the number of rental listings vacant for three weeks or more.

```json
{
  "source": "SQM Research residential vacancy rates, % of rental stock, monthly",
  "columns": ["month", "rate", "vacancies"],
  "regions": {
    "SYD": {
      "page": "https://sqmresearch.com.au/property/vacancy-rates?region=nsw-Sydney&type=c",
      "rows": [
        ["2026-09", 1.8, 13500],
        ["2026-10", 1.9, 13900]
      ],
      "fetched": "2026-12-05T01:00:00+00:00"
    }
  }
}
```

Weekly rents cover `SYD`, `MEL`, `BNE`, `ADL`, `PER`, `HOB`, `DRW`, `CBR`, `CAP` (SQM's capital city average) and `AUS`. Vacancy rates cover the same regions except `CAP`. A figure SQM does not publish is `null`. `aht data validate` checks these files too.

## Region codes

| Code | Region | Code | Region |
| --- | --- | --- | --- |
| `SYD` | Sydney | `RNSW` | Regional NSW |
| `MEL` | Melbourne | `RVIC` | Regional Vic |
| `BNE` | Brisbane | `RQLD` | Regional Qld |
| `ADL` | Adelaide | `RSA` | Regional SA |
| `PER` | Perth | `RWA` | Regional WA |
| `HOB` | Hobart | `RTAS` | Regional Tas |
| `DRW` | Darwin | `CAP` | Combined capitals |
| `CBR` | Canberra | `REG` | Combined regionals |
| | | `AUS` | National |

## Adding a month

```bash
aht data template 2026-11 > private-data/releases/2026-11.json   # blank file with every field set to null
# fill in the figures from the release
aht data validate                                                 # checks every file
aht                                                               # the new month is in
```

For a rental review use `aht data template 2026-12 --rents > private-data/rents/2026-12.json`.

## Demo data

The bundled demo data is synthetic. It is generated by [`scripts/make_demo_data.py`](../scripts/make_demo_data.py), every file is marked `"demo": true`, and the terminal shows a red DEMO DATA badge whenever it is in use.
