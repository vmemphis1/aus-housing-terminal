"""Render the README screenshots as PNG images from the bundled demo data.

    pip install pillow
    python scripts/screenshots.py            # writes docs/images/*.png

Text is drawn with DejaVu Sans Mono. Braille dots, block elements and box lines
are drawn as shapes, so the charts look the same whatever fonts are installed.
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from rich.console import Console, RenderableType
from rich.style import Style

from aht import views
from aht.data import demo_dir, load
from aht.regions import BY_CODE
from aht.theme import SVG_THEME

ROOT = Path(__file__).resolve().parents[1]
FONT_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/dejavu"),
    Path("/Library/Fonts"),
    Path.home() / "Library/Fonts",
    Path("C:/Windows/Fonts"),
]

SCALE = 2
FONT_SIZE = 13 * SCALE
LINE_HEIGHT = round(FONT_SIZE * 1.36)
PAD_X, PAD_TOP, PAD_BOTTOM = 18 * SCALE, 12 * SCALE, 16 * SCALE
TITLE_BAR = 34 * SCALE
MARGIN = 26 * SCALE
RADIUS = 10 * SCALE
STROKE = SCALE

BG = SVG_THEME.background_color
FG = SVG_THEME.foreground_color
CHROME = (22, 27, 34)
BORDER = (48, 54, 61)
TITLE = (139, 148, 158)


def find_font(name: str) -> Path:
    for folder in FONT_DIRS:
        if (folder / name).exists():
            return folder / name
    try:
        import matplotlib

        bundled = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / name
        if bundled.exists():
            return bundled
    except ImportError:
        pass
    raise SystemExit(f"Could not find {name}. Install the DejaVu fonts or matplotlib.")


class Painter:
    def __init__(self) -> None:
        self.regular = ImageFont.truetype(str(find_font("DejaVuSansMono.ttf")), FONT_SIZE)
        self.bold = ImageFont.truetype(str(find_font("DejaVuSansMono-Bold.ttf")), FONT_SIZE)
        self.title_font = ImageFont.truetype(str(find_font("DejaVuSans.ttf")), 12 * SCALE)
        self.cell = self.regular.getlength("M")
        ascent, descent = self.regular.getmetrics()
        self.baseline = (LINE_HEIGHT - (ascent + descent)) / 2 + ascent

    # ------------------------------------------------------------------ colours
    @staticmethod
    def rgb(style: Style, background: bool = False) -> tuple[int, int, int] | None:
        color = style.bgcolor if background else style.color
        if style.reverse:
            color = style.color if background else style.bgcolor
        if color is None:
            return None if background else tuple(FG)
        triplet = color.get_truecolor(SVG_THEME, foreground=not background)
        return (triplet.red, triplet.green, triplet.blue)

    # ------------------------------------------------------------------ special glyphs
    def special(self, draw: ImageDraw.ImageDraw, ch: str, x0: float, y0: float, fill) -> bool:
        cp = ord(ch)
        w, h = self.cell, LINE_HEIGHT
        x1, y1 = x0 + w, y0 + h
        xm, ym = x0 + w / 2, y0 + h / 2
        if 0x2800 <= cp <= 0x28FF:
            bits = cp - 0x2800
            layout = ((0, 0, 0x01), (0, 1, 0x02), (0, 2, 0x04), (1, 0, 0x08),
                      (1, 1, 0x10), (1, 2, 0x20), (0, 3, 0x40), (1, 3, 0x80))
            r = w * 0.15
            for col, row, bit in layout:
                if bits & bit:
                    cx = x0 + (col + 0.5) * w / 2
                    cy = y0 + (row + 0.5) * h / 4
                    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)
            return True
        if 0x2581 <= cp <= 0x2588:
            top = y1 - h * (cp - 0x2580) / 8
            draw.rectangle([round(x0), round(top), round(x1) - 1, round(y1) - 1], fill=fill)
            return True
        if cp == 0x2580:
            draw.rectangle([round(x0), round(y0), round(x1) - 1, round(ym) - 1], fill=fill)
            return True
        heavy = {0x2501: "h", 0x2503: "v"}
        light = {0x2500: "lr", 0x2502: "ud", 0x250C: "rd", 0x2510: "ld", 0x2514: "ru", 0x2518: "lu",
                 0x251C: "udr", 0x2524: "udl", 0x252C: "lrd", 0x2534: "lru", 0x253C: "lrud"}
        if cp in heavy:
            t = STROKE * 2
            if heavy[cp] == "h":
                draw.line([(x0, ym), (x1, ym)], fill=fill, width=t)
            else:
                draw.line([(xm, y0), (xm, y1)], fill=fill, width=t)
            return True
        if cp in light:
            arms = light[cp]
            if "l" in arms:
                draw.line([(x0, ym), (xm, ym)], fill=fill, width=STROKE)
            if "r" in arms:
                draw.line([(xm, ym), (x1, ym)], fill=fill, width=STROKE)
            if "u" in arms:
                draw.line([(xm, y0), (xm, ym)], fill=fill, width=STROKE)
            if "d" in arms:
                draw.line([(xm, ym), (xm, y1)], fill=fill, width=STROKE)
            return True
        if 0x256D <= cp <= 0x2570:
            r = w / 2
            if cp == 0x256D:  # ╭
                draw.arc([xm, ym, xm + 2 * r, ym + 2 * r], 180, 270, fill=fill, width=STROKE)
                draw.line([(xm, ym + r), (xm, y1)], fill=fill, width=STROKE)
            elif cp == 0x256E:  # ╮
                draw.arc([xm - 2 * r, ym, xm, ym + 2 * r], 270, 360, fill=fill, width=STROKE)
                draw.line([(xm, ym + r), (xm, y1)], fill=fill, width=STROKE)
            elif cp == 0x256F:  # ╯
                draw.arc([xm - 2 * r, ym - 2 * r, xm, ym], 0, 90, fill=fill, width=STROKE)
                draw.line([(xm, y0), (xm, ym - r)], fill=fill, width=STROKE)
            else:  # ╰
                draw.arc([xm, ym - 2 * r, xm + 2 * r, ym], 90, 180, fill=fill, width=STROKE)
                draw.line([(xm, y0), (xm, ym - r)], fill=fill, width=STROKE)
            return True
        return False

    # ------------------------------------------------------------------ page
    def render(self, renderable: RenderableType, width: int, title: str) -> Image.Image:
        console = Console(width=width, file=io.StringIO(), color_system="truecolor", highlight=False)
        lines = console.render_lines(renderable, console.options.update_width(width), pad=True)
        while lines and not "".join(seg.text for seg in lines[-1]).strip():
            lines.pop()

        inner_w = round(self.cell * width) + 2 * PAD_X
        inner_h = TITLE_BAR + PAD_TOP + LINE_HEIGHT * len(lines) + PAD_BOTTOM
        canvas = Image.new("RGBA", (inner_w + 2 * MARGIN, inner_h + 2 * MARGIN), (0, 0, 0, 0))

        shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle(
            [MARGIN, MARGIN + 6 * SCALE, MARGIN + inner_w, MARGIN + inner_h + 6 * SCALE], RADIUS, fill=(0, 0, 0, 110))
        canvas = Image.alpha_composite(canvas, shadow.filter(ImageFilter.GaussianBlur(10 * SCALE)))

        draw = ImageDraw.Draw(canvas)
        box = [MARGIN, MARGIN, MARGIN + inner_w - 1, MARGIN + inner_h - 1]
        draw.rounded_rectangle(box, RADIUS, fill=tuple(BG), outline=BORDER, width=STROKE)
        draw.rounded_rectangle([MARGIN + STROKE, MARGIN + STROKE, MARGIN + inner_w - 1 - STROKE, MARGIN + TITLE_BAR],
                               RADIUS - STROKE, fill=CHROME)
        draw.rectangle([MARGIN + STROKE, MARGIN + TITLE_BAR - RADIUS, MARGIN + inner_w - 1 - STROKE, MARGIN + TITLE_BAR],
                       fill=CHROME)
        draw.line([(MARGIN, MARGIN + TITLE_BAR), (MARGIN + inner_w - 1, MARGIN + TITLE_BAR)], fill=BORDER, width=STROKE)
        for k, colour in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
            cx, cy, r = MARGIN + (20 + 20 * k) * SCALE, MARGIN + TITLE_BAR / 2, 6 * SCALE
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=colour)
        draw.text((MARGIN + inner_w / 2, MARGIN + TITLE_BAR / 2), title, font=self.title_font, fill=TITLE, anchor="mm")

        top = MARGIN + TITLE_BAR + PAD_TOP
        left = MARGIN + PAD_X
        for row, segments in enumerate(lines):
            y0 = top + row * LINE_HEIGHT
            col = 0
            for seg in segments:
                if seg.control:
                    continue
                style = seg.style or Style()
                fill = self.rgb(style)
                back = self.rgb(style, background=True)
                font = self.bold if style.bold else self.regular
                text = seg.text
                if back is not None:
                    xa = left + col * self.cell
                    draw.rectangle([round(xa), y0, round(xa + len(text) * self.cell), y0 + LINE_HEIGHT], fill=back)
                run, run_col = "", col
                for ch in text:
                    x0 = left + col * self.cell
                    if self.special(draw, ch, x0, y0, fill):
                        if run.strip():
                            draw.text((left + run_col * self.cell, y0 + self.baseline), run, font=font, fill=fill,
                                      anchor="ls")
                        run, run_col = "", col + 1
                    else:
                        if not run:
                            run_col = col
                        run += ch
                    col += 1
                if run.strip():
                    draw.text((left + run_col * self.cell, y0 + self.baseline), run, font=font, fill=fill, anchor="ls")
        return canvas


def shots(ctx_for) -> list[tuple[str, str, int, RenderableType]]:
    wide = ctx_for(140)
    return [
        ("overview", "aht", 140, views.overview(wide, "dwellings")),
        ("city", "aht city sydney", 140,
         views.city(wide, BY_CODE["SYD"], "dwellings", sections=("momentum",))),
        ("residuals", "aht city melbourne --section residuals", 140,
         views.city(wide, BY_CODE["MEL"], "dwellings", sections=("residuals",))),
        ("prices", "aht city brisbane --section prices", 140,
         views.city(wide, BY_CODE["BNE"], "dwellings", sections=("prices",))),
        ("map", "aht map --region syd", 120, views.momentum(ctx_for(120), "dwellings", "SYD")),
        ("valuation", "aht valuation", 140, views.valuation(wide)),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=str(ROOT / "docs" / "images"))
    parser.add_argument("--only", nargs="*", help="names of the shots to render")
    args = parser.parse_args()

    dataset = load(demo_dir())
    contexts: dict[int, views.Context] = {}

    def ctx_for(width: int) -> views.Context:
        if width not in contexts:
            contexts[width] = views.Context(dataset, width)
        return contexts[width]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    painter = Painter()
    for name, title, width, renderable in shots(ctx_for):
        if args.only and name not in args.only:
            continue
        image = painter.render(renderable, width, title)
        image.save(out / f"{name}.png", optimize=True)
        print(f"{out / f'{name}.png'}  {image.width}x{image.height}")


if __name__ == "__main__":
    main()
