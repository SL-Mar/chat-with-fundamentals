"""Price charts for the scrollback. All coordinates are derived from the supplied OHLCV bars."""

import base64
import io
import math
import os
import struct
import sys


def price_precision(bars):
    """Use enough precision to distinguish ticks in a quiet intraday window."""
    price = bars[-1]["close"]
    span = max(b["high"] for b in bars) - min(b["low"] for b in bars)
    base = 4 if price < 1 else 2
    return min(8, max(base, math.ceil(-math.log10(span / 10)))) if span > 0 else base


def price_scale(bars, precision, divisions):
    low = min(b["low"] for b in bars)
    high = max(b["high"] for b in bars)
    # Center a flat series. Do not invent a candle height.
    if high == low:
        pad = max(abs(high) * 0.002, 10**-precision * 2)
        low -= pad
        high += pad
    margin = (high - low) * 0.085
    bottom, top = low - margin, high + margin
    raw = (top - bottom) / divisions
    unit = 10 ** math.floor(math.log10(raw))
    tick = max(
        10**-precision,
        unit * min((1, 2, 2.5, 5, 10), key=lambda x: abs(x - raw / unit)),
    )
    levels = [
        i * tick for i in range(math.ceil(bottom / tick), math.floor(top / tick) + 1)
    ]
    return bottom, top, levels


def date_labels(bars, slots):
    """Choose labels at actual bar indices, including the first and last visible bar."""
    stamps = [dt.datetime.fromisoformat(b["date"]) for b in bars]
    if len(bars[0]["date"]) > 10:
        fmt = "%H:%M" if stamps[0].date() == stamps[-1].date() else "%d %b %H:%M"
    elif stamps[0].year != stamps[-1].year:
        fmt = "%b %Y" if (stamps[-1] - stamps[0]).days > 600 else "%d %b %y"
    else:
        fmt = "%d %b"
    slots = min(max(1, slots), len(stamps))
    indices = (
        [len(stamps) - 1]
        if slots == 1
        else [round(i * (len(stamps) - 1) / (slots - 1)) for i in range(slots)]
    )
    return [(i, stamps[i].strftime(fmt)) for i in indices]


def graphic_size():
    """Never send a graphics escape to a log, a multiplexer or an unknown terminal."""
    if (
        not sys.stdout.isatty()
        or not console.is_terminal
        or console.no_color
        or os.getenv("SLMAR_QUANT_CHART") == "text"
        or os.getenv("TMUX")
        or os.getenv("STY")
        or os.getenv("TERM") != "xterm-kitty"
    ):
        return None
    import fcntl, termios

    try:
        lines, cols, px, py = struct.unpack(
            "HHHH", fcntl.ioctl(sys.stdout.fileno(), termios.TIOCGWINSZ, b"\0" * 8)
        )
    except (OSError, ValueError):
        return None
    if cols < 32 or lines < 16:
        return None
    cell_w, cell_h = (px // cols or 9), (py // lines or 18)
    if not (4 <= cell_w <= 48 and 8 <= cell_h <= 100):
        return None
    columns = min(cols - 1, 168, 3600 // cell_w)
    rows = min(
        36,
        max(8, lines - 12),
        max(10, round(columns * cell_w * 0.49 / cell_h)),
        2000 // cell_h,
    )
    return columns, rows, columns * cell_w, rows * cell_h


def png_candles(bars, width, height, cell_h):
    """Paint the wicks and bodies independently at the terminal's actual pixel resolution."""
    import cairo

    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    ctx = cairo.Context(surf)
    size = round(max(9, cell_h * 0.72))
    ctx.select_font_face(
        "DejaVu Sans Mono", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL
    )
    ctx.set_font_size(size)
    up, down, neutral = "46dfb0", "ff817e", "e3ebf2"
    ink, grid = "a8bccd", "203343"

    def color(code):
        ctx.set_source_rgb(*(v / 255 for v in bytes.fromhex(code)))

    def rect(x, y, w, h, fill):
        color(fill)
        ctx.rectangle(round(x), round(y), max(1, round(w)), max(1, round(h)))
        ctx.fill()

    def length(label):
        return ctx.text_extents(label).x_advance

    def label(x, y, string, fill=ink, align="left"):
        if align == "right":
            x -= length(string)
        elif align == "center":
            x -= length(string) / 2
        color(fill)
        ctx.move_to(round(x), round(y + size * 0.35))
        ctx.show_text(string)

    rect(0, 0, width, height, "0c1722")
    digits = price_precision(bars)
    last = bars[-1]["close"]
    show_volume = height >= 12 * cell_h and max(b["volume"] for b in bars) > 0
    date_y = height - cell_h * 0.58
    base = round(height - cell_h * 1.35)
    price_end = base - round((base * 0.19)) if show_volume else base
    price_top = round(0.28 * cell_h)
    floor, ceil, ticks = price_scale(
        bars, digits, max(3, min(7, round(price_end / (3 * cell_h))))
    )
    pad = round(size * 0.55)
    price_labels = [amount(p, digits) for p in ticks + [last]]
    right = round(width - max(length(x) for x in price_labels) - 2 * pad)
    left = pad
    if right - left < 70:
        raise ValueError("Chart too narrow")

    def y(p):
        return round(price_end - (p - floor) * (price_end - price_top) / (ceil - floor))

    def tone(b):
        return (
            up
            if b["close"] > b["open"]
            else down if b["close"] < b["open"] else neutral
        )

    pitch = min(4 * cell_h, (right - left - pad) / len(bars))
    start = (left + right - pitch * len(bars)) / 2

    def xpos(i):
        return round(start + (i + 0.5) * pitch)

    # Grid and date labels use the same centers as the candles and volume.
    dates = date_labels(bars, max(2, min(9, int((right - left) / (size * 7.7)))))
    last_edge = -100
    for i, stamp in dates:
        x = xpos(i)
        size_label = length(stamp)
        at = max(left, min(x - size_label / 2, right - size_label))
        if at <= last_edge + pad:
            continue
        rect(x, price_top, 1, base - price_top, "182a39")
        label(at, date_y, stamp)
        last_edge = at + size_label
    current = y(last)
    for p in ticks:
        yy = y(p)
        rect(left, yy, right - left, 1, grid)
        if abs(yy - current) > 1.18 * cell_h:
            label(width - pad, yy, amount(p, digits), align="right")
    rect(right, price_top, 1, base - price_top, grid)
    rect(left, base, right - left, 1, grid)
    last_color = tone(bars[-1])
    for x in range(left, right, max(4, round(size * 0.55))):
        rect(x, current, max(2, size * 0.24), 1, "577384")
    rect(right, current - cell_h * 0.54, width - right, cell_h * 1.08, last_color)
    label(width - pad, current, amount(last, digits), "09151e", "right")
    candle_width = max(3, min(round(cell_h * 1.2), round(pitch * 0.65)))
    wick = max(1, round(cell_h / 15))
    # Keep both edges of an odd-width wick and body aligned to whole pixels.
    if (candle_width - wick) % 2:
        candle_width -= 1
    maxvol = max(b["volume"] for b in bars)
    if show_volume:
        rect(left, price_end, right - left, 1, grid)
        label(width - pad, price_end + cell_h * 0.72, "VOL", align="right")
        label(width - pad, base - cell_h * 0.65, compact_amount(maxvol), align="right")
    for i, b in enumerate(bars):
        x = xpos(i)
        top, bottom = y(b["high"]), y(b["low"])
        o, c = y(b["open"]), y(b["close"])
        fill = tone(b)
        rect(x - wick // 2, top, wick, bottom - top + 1, fill)
        rect(x - candle_width // 2, min(o, c), candle_width, abs(o - c) + 1, fill)
        if show_volume and b["volume"] > 0:
            vh = max(1, round((base - price_end - 4) * b["volume"] / maxvol))
            rect(
                x - candle_width // 2,
                base - vh,
                candle_width,
                vh,
                "277362" if fill == up else "874852" if fill == down else "516676",
            )
    out = io.BytesIO()
    surf.write_to_png(out)
    return out.getvalue()


def image_sequence(data, cols, rows):
    # Reserve rows before transmitting so the entire image follows chat scrollback.
    encoded = base64.b64encode(data).decode("ascii")
    pieces = ["\n" * rows + f"\033[{rows}A\r"]
    for i in range(0, len(encoded), 4096):
        params = f"a=T,f=100,c={cols},r={rows},C=1,q=2," if not i else ""
        more = int(i + 4096 < len(encoded))
        pieces.append(f"\033_G{params}m={more};{encoded[i:i+4096]}\033\\")
    pieces.append(f"\033[{rows}B\r")
    return "".join(pieces)


def text_candles(bars, width, digits, step, height):
    """Use half-cell bodies and partial wicks. Keep every candle in its own column."""
    levels = height * 2
    low, high, _ = price_scale(bars, digits, 4)

    def y(p):
        return max(0, min(levels - 1, round((high - p) * (levels - 1) / (high - low))))

    axis = max(5, len(amount(high, digits)))
    grid = {round(i * (height - 1) / 4) for i in range(5)}
    meta = [
        (
            y(b["high"]),
            y(max(b["open"], b["close"])),
            y(min(b["open"], b["close"])),
            y(b["low"]),
            (
                "#52dfb6"
                if b["close"] > b["open"]
                else red if b["close"] < b["open"] else ink
            ),
        )
        for b in bars
    ]

    def row(label):
        return Text(label.rjust(axis) + "  ", style=muted)

    for j in range(height):
        price = high - (high - low) * (2 * j + 0.5) / (levels - 1)
        out = row(amount(price, digits) if j in grid else "")
        for top, a, b, bottom, tone in meta:
            v = j * 2
            body = (a <= v <= b) + 2 * (a <= v + 1 <= b)
            wick = (top <= v <= bottom) + 2 * (top <= v + 1 <= bottom)
            if body:
                char = " ▀▄█"[body]
                if a == b and top == bottom:
                    char = "━"
            elif wick:
                char = " ╵╷│"[wick]
            else:
                char = "·" if j in grid else " "
            if console.no_color and tone == red and body:
                char = "▓" if body == 3 else "▬"
            out.append(char.center(step), style=tone if wick else "#35495a")
        say(out)
    peak = max(b["volume"] for b in bars)
    if peak > 0:
        n = 2 if height >= 12 else 1
        for j in range(n):
            out = row("Vol" if j == 0 else "")
            for bar, item in zip(bars, meta):
                cells = round(n * 8 * bar["volume"] / peak)
                symbol = " ▁▂▃▄▅▆▇█"[max(0, min(8, cells - 8 * (n - 1 - j)))]
                out.append(
                    symbol.center(step),
                    style=(
                        "#358d81"
                        if item[-1] == "#52dfb6"
                        else "#ac6569" if item[-1] == red else muted
                    ),
                )
            say(out)
    space = step * len(bars)
    labels = [" "] * space
    edge = -2
    for i, stamp in date_labels(bars, max(1, space // 12)):
        x = max(0, min(space - len(stamp), i * step - len(stamp) // 2))
        if x > edge + 1 and len(stamp) <= space:
            labels[x : x + len(stamp)] = stamp
            edge = x + len(stamp)
    say(row("") + Text("".join(labels), style=muted))


def candles(data):
    q = data["quote"]
    history = data["bars"]
    last = history[-1]
    dims = graphic_size()
    graphic = None
    if dims:
        columns, rows, px, py = dims
        count = min(120, max(12, round(columns * 0.54)))
        bars = history[-count:]
        try:
            graphic = image_sequence(
                png_candles(bars, px, py, py / rows), columns, rows
            )
        except (ImportError, ValueError, RuntimeError, OSError):
            graphic = None
    if graphic is None:
        # Reserve enough space for price labels including any extra decimals.
        width = max(1, min(144, console.width - 12))
        step = 2 if width >= 20 else 1
        count = max(1, width // step)
        for _ in range(3):
            bars = history[-count:]
            digits = price_precision(bars)
            upper = price_scale(bars, digits, 4)[1]
            width = max(
                1, min(144, console.width - max(5, len(amount(upper, digits))) - 3)
            )
            if len(bars) * step <= width:
                break
            count = max(1, width // step)
        step = min(4, max(1, width // len(bars)))
    digits = price_precision(bars)
    section(
        q["symbol"],
        data.get("interval", "1d")
        + "  ·  "
        + amount(last["close"], digits)
        + " "
        + q["ccy"],
    )
    ohlc = Text()
    for k in ("open", "high", "low", "close"):
        ohlc.append(k[0].upper() + " ", style=muted)
        ohlc.append(amount(last[k], digits) + "  ", style=ink)
    if len(history) > 1 and history[-2]["close"] > 0:
        change = 100 * (last["close"] / history[-2]["close"] - 1)
        ohlc.append(f"{change:+.2f}%", style=mint if change >= 0 else red)
    say(ohlc)
    if graphic is not None:
        sys.stdout.write(graphic)
        sys.stdout.flush()
    else:
        text_candles(
            bars,
            width,
            digits,
            step,
            min(19, max(8, console.height - 13), max(9, console.width // 6)),
        )
    say(
        f'{bars[0]["date"]} → {last["date"]}  ·  {len(bars)} candles  ·  '
        + ("Adjusted" if q.get("adjusted") else "Unadjusted")
        + "  ·  "
        + data.get("zone", "exchange dates")
        + "  ·  "
        + q["status"],
        style=muted,
    )
    if data.get("file"):
        path = Path(data["file"])
        say()
        say(
            Text("TradingView  ↗  ", style=mint)
            + Text(f'{len(data["bars"]):,} bars · offline HTML', style=muted)
        )
        label = str(path)
        if console.is_terminal and label.startswith(str(Path.home()) + "/"):
            label = "~/" + str(path.relative_to(Path.home()))
        say(Text(label, style="underline " + blue + " link " + path.as_uri()))
