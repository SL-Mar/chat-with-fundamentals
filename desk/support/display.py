"""Terminal-native, scrollback-friendly rendering. No browser, canvas or shell escapes."""

import sys
from rich.console import Console
from rich.table import Table
from rich.text import Text
from rich import box

console = Console(highlight=False, markup=False, soft_wrap=False)
mint = "bold #52dfb6"
blue = "#85baff"
muted = "#9aaec0"
gold = "#f9c978"
red = "#ff928f"
ink = "bold #eaf3fa"
say = console.print


def line(label, detail="", style=mint):
    out = Text(str(label), style=style)
    out.append(str(detail), style="default")
    say(out)


def amount(x, digits=2):
    return "·" if not isinstance(x, (int, float)) else f"{x:,.{digits}f}"


def eur(x):
    return "€" + amount(x) if x is not None else "unavailable"


def percent(x):
    return "·" if x is None else f"{x:+.1f}%"


def link(url, label=None):
    if re.fullmatch(r"https://[A-Za-z0-9._-]+(?::443)?/[^\s\x00-\x1f]+", url):
        say(Text(label or url, style="underline " + blue + " link " + url))


def masthead(demo, count, model, costs):
    """Match the desktop icon with a six-line terminal mark."""
    title = Text("SLMar ", style=ink)
    title.append("Quant", style=mint)
    title.append(
        "    " + ("SIMULATION" if demo else "SWING RESEARCH"),
        style=gold if demo else blue,
    )
    status = Text(f"{count:,} stocks", style=ink)
    status.append(
        "  ·  " + ("Synthetic data" if demo else "Daily snapshot"), style=muted
    )
    logo = [
        "    ▄████▄  • ",
        "  ▄█▀  ╷  ▀  ",
        " ▐█  ╷ █ ╷  █▌",
        " ▐█  █ █ ▀  █▌",
        "  ▀█▄╵ ╵  ▄█▀ ",
        "    ▀█████▀   ",
    ]
    info = [
        Text(""),
        title,
        status,
        Text(model, style=muted),
        Text(costs, style=muted),
        Text(""),
    ]
    say()
    if console.width >= 58:
        extra = []
        for i, pattern in enumerate(logo):
            row = Text(pattern.ljust(17), style=mint)
            for x, ch in enumerate(pattern):
                if ch == "•":
                    row.stylize(gold, x, x + 1)
                elif x == 7 and 1 <= i <= 4:
                    row.stylize(ink, x, x + 1)
            if info[i].cell_len + 17 > console.width:
                extra.append(info[i])
            else:
                row.append_text(info[i])
            say(row)
        for t in extra:
            say(t)
    else:
        say(Text("▂▅▃▇  ", style=mint) + title)
        for item in info[2:5]:
            say(item)
    say()
    example = "SWING-DEMO.US" if demo else "AAPL"
    for query in (
        "Find three longs for five days",
        "Chart the second one" if demo else "pulse " + example,
        "tv " + example + " weekly",
    ):
        line("  ›  ", query, blue)
    say()
    affiliate = "https://eodhd.com/pricing?via=slmar"
    info = Text(
        "Ad · EODHD APIs · Affiliate link. I may earn a commission.", style=muted
    )
    url = Text(affiliate, style="underline " + blue + " link " + affiliate)
    if console.width >= info.cell_len + url.cell_len + 3:
        say(info + Text("   ") + url)
    else:
        say(info)
        say(url)


def section(name, detail=""):
    say()
    title = Text(name, style=mint)
    if detail:
        title.append("   " + detail, style=ink)
    gap = min(console.width, 100) - title.cell_len - 2
    if gap >= 5:
        title.append("  " + "─" * gap, style="#364b5e")
    say(title)


def paragraph(label, body, style=mint):
    prefix = Text(label, style=style)
    pad = min(prefix.cell_len, 12)
    if console.width < 55 and pad > 6:
        prefix = Text(label.strip() + "  ", style=style)
        pad = prefix.cell_len
    for i, part in enumerate(
        Text(str(body), style="default" if label.strip() else style).wrap(
            console, max(8, console.width - pad)
        )
    ):
        out = Text()
        out.append_text(prefix if i == 0 else Text(" " * pad))
        out.append_text(part)
        say(out)


def model_cost(a):
    model = a.get("model")
    if not model:
        return ""
    if not model.get("receipt"):
        return "  ·  local model $0"
    usd = model.get("usd")
    cost = "$" + str(usd) if usd is not None else "billing pending"
    return f'  ·  OpenRouter #{model["receipt"]}  ·  {model["task"]}  ·  {cost}'


def is_comparison(a):
    return bool(
        a.get("compare") or len(a.get("quotes", [])) > 1 or len(a.get("funds", [])) > 1
    )


def accept_commentary(a, answer):
    # A model can reverse even simple inequalities. Numerical leadership is
    # computed from the tool results. Buffer comparison prose until checked.
    if is_comparison(a):
        prose = re.sub(r"\[(?:N)?\d+\]|\b\d{4}-\d{2}-\d{2}\b", "", answer)
        if re.search(
            r"\d|[<>%]|\b(?:high|low|larg|small|great|bigg|weak|strong|fast|slow|saf|riski|cheap|rich)(?:er|est)\b"
            r"|\b(?:better|best|worse|worst|more|less|most|least|than|leads?|trails?|outranks?|outperforms?|underperforms?)\b",
            prose,
            re.I,
        ):
            a["commentary_omitted"] = True
            return
    a["answer"] = clean(answer.strip(), 3300)


def comparison_summary(rows):
    results = []
    for label, metric, choose in (
        ("Highest 21D return", lambda q: q.get("month"), max),
        ("Highest 63D return", lambda q: q.get("strength"), max),
        (
            "Lowest ATR / price",
            lambda q: (
                100 * q["atr"] / q["price"] if q.get("atr") and q.get("price") else None
            ),
            min,
        ),
    ):
        values = [metric(q) for q in rows]
        if len(values) < 2 or any(x is None for x in values):
            continue
        best = choose(values)
        names = [
            q["symbol"] for q, v in zip(rows, values) if round(v, 1) == round(best, 1)
        ]
        results.append(
            (
                label,
                ", ".join(names)
                + "  "
                + (percent(best) if choose == max else amount(best, 1) + "%"),
            )
        )
    return results


def commentary(a):
    if a.get("commentary_omitted"):
        say("Model comparison omitted. Use the calculated figures above.", style=muted)
    if a.get("answer"):
        model = a.get("model", {}).get("id", LOCAL_MODEL)
        label = {
            "deepseek/deepseek-v4-pro": "DeepSeek V4 Pro",
            "deepseek/deepseek-v4-flash": "DeepSeek V4 Flash",
        }.get(model, "Qwen")
        section(label)
        say(a["answer"])


def table(labels, rows):
    rows = [[str(x) for x in r] for r in rows]
    widths = [max(Text(x).cell_len for x in col) for col in zip(labels, *rows)]
    gap = 2 if sum(widths) + 2 * (len(labels) - 1) <= console.width else 1
    if sum(widths) + len(labels) - 1 > console.width:
        # Keep each number with its label when a row would break across lines.
        for i, row in enumerate(rows):
            if i:
                say()
            out = Text()
            for label, value in zip(labels, row):
                item = Text(label + " ", style=muted) + Text(value, style=ink)
                if out and out.cell_len + 3 + item.cell_len > console.width:
                    say(out)
                    out = Text()
                if out:
                    out.append("   ")
                out.append_text(item)
            say(out)
        return
    t = Table(
        box=box.SIMPLE_HEAD,
        padding=(0, gap),
        collapse_padding=True,
        pad_edge=False,
        show_edge=False,
        header_style=muted,
    )
    for i, k in enumerate(labels):
        t.add_column(
            k,
            justify="left" if i == 0 else "right",
            style=ink if i == 0 else "default",
            no_wrap=True,
        )
    for row in rows:
        t.add_row(*row)
    say(t)


def spark(values, n=16):
    if not values:
        return ""
    mini = values[-n:]
    lo = min(mini)
    span = max(mini) - lo or 1
    return "".join("▁▂▃▄▅▆▇█"[int((v - lo) * 7 / span)] for v in mini)


def show_book(b):
    totals = b["totals"]
    line(
        "Trade book   ",
        f'Capital reserved {eur(totals["capital"])}   Stop risk {eur(totals["risk"])}   Realized {eur(totals["realized"])}',
    )
    if b["trades"]:
        table(
            ["Plan", "Status", "Qty", "Entry", "Stop", "Target", "Net EUR"],
            [
                [
                    f'#{t["id"]} {t["symbol"]}',
                    t["status"],
                    t["qty"],
                    amount(t["entry"]),
                    amount(t["stop"]),
                    amount(t["target"]),
                    amount(t["realized"]),
                ]
                for t in b["trades"][:15]
            ],
        )
    else:
        say("No open or recorded plans.", style=muted)


def plans(data):
    rows = data["plans"]
    section("Drafts", "Whole shares · prices in listing currency")
    labels = ["Stock", "CCY", "Entry", "Stop", "Target"]
    calc = data.get("prefs") is not None
    if calc:
        labels += ["Qty", "Risk €", "R"]
    table(
        labels,
        [
            [
                x["symbol"],
                x["ccy"],
                amount(x["entry"]),
                amount(x["stop"]),
                amount(x["target"]),
            ]
            + (
                [
                    x["qty"] if not x["block"] else "skip",
                    amount(x["risk"]) if not x["block"] else "·",
                    amount(x["ratio"]),
                ]
                if calc
                else []
            )
            for x in rows
        ],
    )
    for x in rows:
        if x.get("block"):
            say(x["symbol"] + " · " + x["block"], style=gold)
    if "capital" in data:
        say()
        paragraph(
            "Combined   ",
            f'{eur(data["capital"])} committed · estimated stop loss {eur(data["risk"])} · equity {eur(data["prefs"]["equity"])}',
        )
        if data.get("existing", {}).get("risk"):
            say(
                "Including earlier positions, risk at stops is "
                + eur(data["existing"]["risk"] + data["risk"])
                + ".",
                style=muted,
            )
    if data.get("notice"):
        say(data["notice"], style=gold)
    if data.get("fxDate"):
        say(
            "EUR per USD "
            + amount(data.get("fx"), 5)
            + " · reference "
            + str(data["fxDate"]),
            style=muted,
        )


def display(a):
    if a.get("lead"):
        say()
        say(a["lead"], style=ink)
    if a.get("warning"):
        say(a["warning"], style=gold)
    if a.get("scan"):
        s = a["scan"]
        say(
            f'{s["scanned"]:,} stocks checked · {s["matched"]} passed · {s["days"]} sessions · {s["turnover"]/1e6:g}M minimum turnover',
            style=muted,
        )
        say(
            "Ranked by 21-session return divided by ATR as a percentage of price. One per sector unless a sector is requested.",
            style=muted,
        )
    for fund in a.get("funds", []):
        fundamental_table(fund)
    for result in a.get("simulations", []):
        simulation_table(result)
    if a.get("breadth"):
        say(a["breadth"], style=ink)
    if a.get("book"):
        show_book(a["book"])
    if a.get("compare"):
        section("Comparison")
        rows = a["quotes"]
        table(
            ["Symbol", "Close", "21D", "63D", "RSI", "ATR %", "Vol ×"],
            [
                [
                    q["symbol"],
                    amount(q["price"]),
                    percent(q["month"]),
                    percent(q["strength"]),
                    amount(q["rsi"], 1),
                    amount(100 * q["atr"] / q["price"], 1) if q.get("atr") else "·",
                    amount(q["rv"]),
                ]
                for q in rows
            ],
        )
        for label, value in comparison_summary(rows):
            line(label.ljust(22), value, blue)
    for i, q in enumerate(a.get("quotes", []), 1):
        say()
        chart = (
            spark(q.get("recent", []), min(21, max(0, console.width - 48)))
            if console.width >= 60
            else ""
        )
        out = Text(f'[{i}] {q["symbol"]}  ', style=mint)
        out.append(f'{q.get("name") or q["trend"]}  ', style=ink)
        out.append(chart, style=blue)
        say(out)
        paragraph(
            "    ",
            " · ".join(
                str(x)
                for x in [
                    q["ccy"] + " " + amount(q["price"]),
                    q.get("sector"),
                    q["trend"],
                    "21D " + percent(q["month"]),
                    "RSI " + amount(q["rsi"], 1),
                    q["date"],
                    q["status"],
                ]
                if x
            ),
            style=muted,
        )
        if q.get("case"):
            paragraph("    Case   ", q["case"], mint)
        if q.get("challenge"):
            paragraph("    Risk   ", q["challenge"], gold)
        if q.get("earnings"):
            say("    Earnings on file · " + q["earnings"], style=gold)
    if a.get("drafts"):
        plans(a["drafts"])
    for c in a.get("charts", []):
        candles(c)
    for t in a.get("tests", []):
        n = len(t["trades"])
        line(
            t["symbol"] + "   ",
            f'{t["rule"]} · {t["first"]} to {t["last"]} · {t["days"]} sessions · {t["bps"]:g} bps per side',
        )
        say(
            f'{n} closed · {t["wins"]} wins · compounded {percent(t["net"])} · buy & hold {percent(t["hold"])} · realized drawdown {percent(t["dd"])}'
        )
        if n:
            say(
                "Closed equity   "
                + spark([1] + [x["equity"] for x in t["trades"]], 50),
                style=blue,
            )
        say(
            "Next open, one stock at full allocation. Excludes ongoing trades, FX and taxes. Selection bias applies.",
            style=muted,
        )
    if a.get("papers"):
        for i, paper in enumerate(a["papers"], 1):
            say()
            paragraph(f"[{i}]  ", paper["title"])
            say(
                "     "
                + " · ".join(
                    str(x)
                    for x in [
                        paper["year"],
                        paper["author"],
                        paper["venue"],
                        str(paper["cited"]) + " citations",
                        "open access" if paper["oa"] else "",
                        "no abstract" if not paper.get("abstract") else "",
                    ]
                    if x
                ),
                style=muted,
            )
            link(paper["url"])
    if a.get("literature"):
        v = a["literature"]
        cost = v.get("cost")
        say(
            "OpenAlex · "
            + v["retrieved"][:10]
            + " · "
            + (
                "cached, no new request"
                if v["cached"]
                else (
                    "reported allowance usage $" + str(cost)
                    if cost is not None
                    else "usage unavailable"
                )
            ),
            style=muted,
        )
    for n in a.get("news", []):
        section(
            n["symbol"],
            n.get("source", "EODHD")
            + " · "
            + n["retrieved"][:16].replace("T", " ")
            + " UTC"
            + (" · cached" if n["cached"] else ""),
        )
        if n.get("related"):
            say(
                "Related coverage. The company is not named in these titles.",
                style=muted,
            )
        if n.get("score"):
            s = n["score"]
            say(
                "Daily sentiment "
                + format(s["value"], "+.3f")
                + " · "
                + s["date"]
                + " · "
                + str(s["count"])
                + " mentions"
            )
        if n.get("polarity") is not None:
            v = n["polarity"]
            say(
                "Headline tone "
                + format(v, "+.3f")
                + " · "
                + str(n["n"])
                + " scored articles · scale −1 to +1",
                style=mint if v > 0 else red if v < 0 else muted,
            )
        else:
            say("No scored headlines in this sample.", style=muted)
        if not n["news"]:
            say("No recent headlines returned. Coverage is incomplete.", style=gold)
        for e in n["news"]:
            label = "[" + e["ref"] + "] " + e["date"] + "  " + e["title"]
            if e.get("url"):
                link(e["url"], label)
            else:
                say(label)
    if a.get("sources"):
        say()
        say(a["sources"], style=muted)
    commentary(a)
    if a.get("next"):
        say(a["next"], style=blue)


def compact_amount(x):
    if x is None:
        return "·"
    for suffix, k in [("T", 1e12), ("B", 1e9), ("M", 1e6), ("k", 1e3)]:
        if abs(x) >= k:
            return amount(x / k, 2) + suffix
    return amount(x)


def fundamental_table(f):
    q = f["quote"]
    v = q.get("fund") or {}
    section(
        q["symbol"],
        str(q.get("name") or "") + "  ·  " + str(q.get("sector") or q["ccy"]),
    )

    def pc(n):
        return amount(v[n] * 100, 1) + "%" if v.get(n) is not None else "·"

    table(
        ["P/E", "Fwd P/E", "EV/EBITDA", "Op margin", "ROE", "Sales YoY", "EPS YoY"],
        [
            [
                amount(v.get("pe")),
                amount(v.get("pe_forward")),
                amount(v.get("ev_ebitda")),
                pc("operating_margin"),
                pc("roe"),
                pc("revenue_growth"),
                pc("earnings_growth"),
            ]
        ],
    )
    if f.get("annual"):
        table(
            ["Year", "CCY", "Sales", "Earnings", "Free cash", "Debt", "Cash"],
            [
                [r["date"][:4], r["currency"]]
                + [
                    compact_amount(r.get(k))
                    for k in ("revenue", "earnings", "free_cash", "debt", "cash")
                ]
                for r in f["annual"][-4:]
            ],
        )
    say()
    say(f["readout"])
    say(
        "EODHD · "
        + str(q.get("fundDate") or "fundamentals date unknown")
        + " · "
        + f["source"]
        + " · blank metrics unavailable",
        style=muted,
    )


def simulation_table(v):
    band = v["band"][-1]
    section(
        v["symbol"],
        f'{v["paths"]:,} simulated paths · {v["days"]} sessions · start {amount(v["spot"])} {v["ccy"]}',
    )
    table(
        ["5th", "25th", "Median", "75th", "95th"],
        [
            [amount(price) for price in band],
            [percent(100 * (price / v["spot"] - 1)) for price in band],
        ],
    )
    say()
    say(
        "Lower   "
        + spark(v["bins"], 18)
        + "   Higher    "
        + amount(v["loss"], 1)
        + "% ended below the start",
        style=blue,
    )
    say(
        f'{v["periods"]} daily returns through {v["date"]} · 3-session bootstrap · before fees and FX',
        style=muted,
    )
    say(
        "Historical scenarios only. Unseen shocks and changes in market conditions can fall outside this range.",
        style=gold,
    )
