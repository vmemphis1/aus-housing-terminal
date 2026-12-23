"""Command-line entry point: ``aht``."""

from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path

from rich.console import Console

from . import __version__, views
from .data import DataError, load, own_data_dir, release_template, rents_template, resolve_data_dir, validate_dir
from .regions import REGIONS, resolve_region, resolve_type
from .theme import MUTED, SVG_THEME

DESCRIPTION = """\
Housing momentum for Australian cities, in your terminal.

Reads monthly Cotality Home Value Index releases, reconciles them into one revised
monthly path per region, and charts the gradient (1st derivative), acceleration
(2nd derivative) and residuals to help spot tops and bottoms.
"""

EPILOG = """\
examples:
  aht                          market overview (dwellings)
  aht city sydney              Sydney in detail
  aht city mel --type units    Melbourne units
  aht city bne -s prices       Brisbane prices, yields and rents only
  aht map --region bne         momentum map with Brisbane's 6-month trail
  aht replay -r syd            publication-time warnings and later outcomes
  aht valuation                yields, price-vs-rent gaps, vacancy
  aht export signals -f csv    latest signals as CSV
  aht data template 2026-11    blank release file to fill in
  aht serve --open             web app that pulls new releases automatically
  aht fetch                    download new releases, rents and vacancy now

data: --data-dir, then $AHT_DATA_DIR, then ./private-data, else the bundled demo data.
"""


def _common(top_level: bool) -> argparse.ArgumentParser:
    """Options accepted both before and after the command name.

    Sub-commands get SUPPRESS defaults so an option given before the command
    is not overwritten by the sub-command's own default.
    """
    default = None if top_level else argparse.SUPPRESS
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", metavar="DIR", default=default,
                        help="folder with releases/ and rents/ (see docs/data-format.md)")
    common.add_argument("--width", type=int, metavar="N", default=default,
                        help="render at N columns instead of the terminal width")
    common.add_argument("--svg", metavar="FILE", default=default, help="also save the output as an SVG screenshot")
    common.add_argument("--no-color", action="store_true", default=False if top_level else argparse.SUPPRESS,
                        help="plain text output")
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _common(top_level=False)
    parser = argparse.ArgumentParser(prog="aht", description=DESCRIPTION, epilog=EPILOG, parents=[_common(top_level=True)],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", action="version", version=f"aht {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="command")

    p = sub.add_parser("overview", parents=[common], help="every region's phase and momentum (default)")
    p.add_argument("--type", "-t", default="dwellings", help="dwellings, houses or units")

    p = sub.add_parser("city", parents=[common], help="one region in detail")
    p.add_argument("region", help="code or name, e.g. SYD, sydney, 'regional nsw'")
    p.add_argument("--type", "-t", default="dwellings", help="dwellings, houses or units")
    p.add_argument("--months", type=int, metavar="N", help="show only the last N months")
    p.add_argument("--section", "-s", action="append", choices=views.CITY_SECTIONS,
                   help="show only this part (repeatable): momentum, residuals, prices, recent")

    p = sub.add_parser("map", parents=[common], help="gradient against acceleration for every region")
    p.add_argument("--type", "-t", default="dwellings", help="dwellings, houses or units")
    p.add_argument("--region", "-r", help="highlight a region and draw its 6-month trail")

    p = sub.add_parser("replay", parents=[common], help="publication-time signals scored against later revised turns")
    p.add_argument("--type", "-t", default="dwellings", help="dwellings, houses or units")
    p.add_argument("--region", "-r", help="limit to one region, e.g. sydney")
    p.add_argument("--all-signals", action="store_true", help="include eligible publications without warnings")

    sub.add_parser("valuation", parents=[common], help="yields, price-vs-rent gaps, house/unit spreads, vacancy")

    sub.add_parser("regions", parents=[common], help="list region codes")

    p = sub.add_parser("export", parents=[common], help="write computed results as CSV or JSON")
    p.add_argument("what", choices=("series", "signals", "turns", "valuation", "replay"))
    p.add_argument("--type", "-t", default="dwellings", help="dwellings, houses or units")
    p.add_argument("--format", "-f", choices=("csv", "json"), default="csv")
    p.add_argument("--output", "-o", metavar="FILE", help="write to FILE instead of standard output")

    p = sub.add_parser("serve", parents=[common], help="run the web app and fetch new releases, rents and vacancy automatically")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1, this machine only)")
    p.add_argument("--port", type=int, default=8050, help="port to listen on (default 8050)")
    p.add_argument("--interval", type=float, metavar="HOURS",
                   help="check Cotality every HOURS hours instead of following its release cycle "
                        "(by default: every 3 hours in the first week of a month until the release is in, "
                        "daily otherwise). SQM Research's rents and vacancy are checked every 12 hours")
    p.add_argument("--no-fetch", action="store_true", help="do not fetch anything; serve the files already there")
    p.add_argument("--open", action="store_true", help="open the app in your browser")

    sub.add_parser("fetch", parents=[common],
                   help="download any new Cotality releases and SQM Research rents and vacancy rates now")

    p = sub.add_parser("data", parents=[common], help="inspect, validate or template data files")
    dsub = p.add_subparsers(dest="data_command", metavar="action")
    dsub.add_parser("info", parents=[common], help="where the data comes from and what it covers (default)")
    dsub.add_parser("validate", parents=[common], help="check every file in the data folder")
    t = dsub.add_parser("template", parents=[common], help="print a blank release (or rental review) file")
    t.add_argument("month", help="YYYY-MM the figures are as at")
    t.add_argument("--rents", action="store_true", help="a rental review file instead of a release")
    return parser


def make_console(args: argparse.Namespace, stream=None) -> Console:
    return Console(
        width=args.width, record=bool(args.svg), no_color=args.no_color,
        color_system=None if args.no_color else "auto",
        file=stream, highlight=False, soft_wrap=False,
    )


def main(argv: list[str] | None = None, stream=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    console = make_console(args, stream)
    err = Console(stderr=True, highlight=False) if stream is None else console
    command = args.command or "overview"
    try:
        if command == "data" and getattr(args, "data_command", None) == "template":
            body = rents_template(args.month) if args.rents else release_template(args.month)
            console.out(json.dumps(body, indent=1), highlight=False)
            return 0
        if command == "serve":
            from .server import serve

            serve(own_data_dir(args.data_dir), host=args.host, port=args.port, fetch=not args.no_fetch,
                  interval_hours=None if args.interval is None else max(args.interval, 0.25), open_browser=args.open,
                  echo=lambda message: console.print(message, markup=False, highlight=False))
            return 0
        if command == "fetch":
            return fetch(own_data_dir(args.data_dir), console)
        if command == "regions":
            for r in REGIONS:
                console.print(f"[bold]{r.code:<5}[/] {r.name:<20} [{MUTED}]{r.group}[/]")
            return 0
        path = resolve_data_dir(args.data_dir)
        if command == "data" and getattr(args, "data_command", None) == "validate":
            problems = validate_dir(path)
            for problem in problems:
                console.print(f"[red]✗[/] {problem}")
            console.print(f"[green]✓[/] {path}: no problems" if not problems else f"{len(problems)} problem(s)")
            return 1 if problems else 0
        dataset = load(path)
        ctx = views.Context(dataset, console.width)
        ptype = resolve_type(getattr(args, "type", "dwellings") or "dwellings")
        if command == "overview":
            console.print(views.overview(ctx, ptype))
        elif command == "city":
            sections = tuple(args.section) if args.section else views.CITY_SECTIONS
            console.print(views.city(ctx, resolve_region(args.region), ptype, args.months, sections))
        elif command == "map":
            selected = resolve_region(args.region).code if args.region else None
            console.print(views.momentum(ctx, ptype, selected))
        elif command == "replay":
            selected = resolve_region(args.region).code if args.region else None
            console.print(views.replay_view(ctx, ptype, selected, args.all_signals))
        elif command == "valuation":
            console.print(views.valuation(ctx))
        elif command == "data":
            console.print(views.data_info(ctx))
        elif command == "export":
            return export(ctx, args, console)
    except (DataError, ValueError) as exc:
        err.print(f"[bold red]error:[/] {exc}")
        return 2
    if args.svg:
        console.save_svg(args.svg, title="aus-housing-terminal", theme=SVG_THEME)
    return 0


def fetch(path: Path, console: Console) -> int:
    from . import fetch as fetching

    stages: list[str] = []

    def progress(message: str) -> None:
        if not stages or stages[-1].split(" (")[0] != message.split(" (")[0]:
            console.print(f"  {message.split(' (')[0]}…", style=MUTED, markup=False)
        stages.append(message)

    failed = False
    for intro, fetcher in (
        (f"Checking Cotality for new releases into {path}", fetching.Fetcher),
        (f"Checking SQM Research for weekly rents and vacancy rates into {path}", fetching.RentFetcher),
    ):
        console.print(intro, markup=False)
        result = fetcher(path, progress=progress).run()
        for problem in result.problems:
            console.print(f"[yellow]![/] {problem}", highlight=False)
        if result.error:
            console.print(f"[bold red]error:[/] {result.error}", highlight=False)
            failed = True
        else:
            console.print(f"[green]✓[/] {result.summary()}", highlight=False)
    return 1 if failed else 0


def export(ctx: views.Context, args: argparse.Namespace, console: Console) -> int:
    ptype = resolve_type(args.type)
    report = ctx.replay(ptype) if args.what == "replay" else None
    if report is not None:
        rows = report["rows"]
    else:
        rows = ctx.valuation() if args.what == "valuation" else ctx.analysis(ptype)[args.what]
    if args.format == "json":
        text = json.dumps(report if report is not None else rows, indent=1)
    else:
        buffer = io.StringIO()
        if rows:
            fields = list(rows[0].keys())
            for row in rows:
                fields += [k for k in row if k not in fields]
            writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        text = buffer.getvalue()
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        console.print(f"Wrote {len(rows)} rows to {args.output}")
    else:
        console.file.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
