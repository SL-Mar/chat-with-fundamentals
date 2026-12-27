"""Bounded research plans. Each yield hands control back to the paired browser."""


def research_goal(c, question, include_news):
    text = question.lower()
    if not question or re.search(SECRET_PATTERN, question):
        raise RequestError("Enter a research question without credentials.")
    if re.search(
        r"\b(?:execute|orders?|broker|buy|sell|fill|trail|cancel|short (?:stocks?|setups?|positions?)|save plans?|risk limits|alerts?|schedule)\b",
        text,
    ):
        raise RequestError(
            "Computer runs read-only long equity research. Journal actions are in Help. Place orders manually with your broker."
        )
    opts = spec(text)
    horizon = re.search(r"\b(\d+)\s*[- ]?(?:trading )?(?:days?|sessions?|d)\b", text)
    if (horizon and not 1 <= int(horizon[1]) <= 30) or not 1000 <= opts[
        "paths"
    ] <= 50000:
        raise RequestError("Choose 1–30 sessions and 1,000–50,000 paths.")
    if re.search(
        r"\b(?:[4-9]|\d{2,}|four|five|six|seven|eight|nine|ten)\s+(?:us |paris )?(?:longs?|setups?|stocks?|candidates?|positions?|ideas?)\b",
        text,
    ):
        raise RequestError("Choose up to three stocks for one brief.")
    if re.search(
        r"\b(?:minutes?|intraday|hourly|\d+\s*(?:mins?|m|h|hrs?|hours?))\b", text
    ):
        raise RequestError(
            "Computer studies daily closes. Ask the desk for intraday candles, for example AAPL 15m candles."
        )
    if re.search(
        r"\b(?:small|large|mid)[ -]?caps?\b|\b(?:market cap|p/?e|price|rsi|dividend yield)\s*(?:above|below|under|over|between|[<>])",
        text,
    ):
        raise RequestError(
            "This screen supports market, sector, pullback and breakout filters. It cannot apply that valuation, size or price filter."
        )
    c.market_data()
    # Ignore ordinary trading words that are also listed tickers, unless fully qualified.
    lookup = re.sub(
        r"(?i)\b(?:swing|computer|risk|stock|news|plan|days|compare|watch|five|long|fund|data|hold|read|short|trade|screen|best|high|research|market|back|pick|look|week|check|earnings|more|today|three|four|first|second|third|only|next|test|find|cash|trend|down|path|time|when|lower|lead|open|from|flow|last|both|also|your|what|give|work|this|into|focus|close)\b(?![.-]\w)",
        " ",
        question,
    )
    # Resolve each side independently so that a ticker and a company name can be mixed.
    parts = re.split(r"(?i)\b(?:and|or|vs|versus|with)\b|[,;&]", lookup)
    names = list(
        dict.fromkeys(
            symbol for part in parts if part.strip() for symbol in c.symbols(part)
        )
    )
    explicit = re.findall(
        r"(?<![\w.])(?:\$[A-Za-z0-9-]+(?:\.[A-Za-z]+)?|[A-Za-z0-9-]+\.(?:US|PA)|[A-Z]{2,6})\b",
        question,
    )
    unknown = [
        x
        for x in explicit
        if x
        not in (
            "US",
            "USA",
            "USD",
            "EUR",
            "ATR",
            "RSI",
            "EPS",
            "SMA",
            "MA",
            "ETF",
            "CEO",
            "AI",
            "AND",
            "FOR",
            "THE",
            "VS",
            "PE",
            "MACD",
            "ROE",
            "EV",
            "EBITDA",
        )
        and not any(x.lstrip("$").upper() in (n, n.split(".")[0]) for n in names)
    ]
    if unknown:
        raise RequestError(
            "Unrecognized symbol or abbreviation · "
            + ", ".join(unknown[:3])
            + ". Use a full ticker from the local snapshot."
        )
    if not names and re.search(
        r"\b(?:them|these|those|this stock|it|both|first|second|third|the shortlist)\b|#[1-3]",
        text,
    ):
        names = c.references(text)
        if names and not re.search(
            r"\b(?:\d+|one|two|three|four|five|six)\s*[- ]?(?:trading )?(?:days?|sessions?|d)\b",
            text,
        ):
            opts["days"] = c.ctx.get("horizon", 5)
    screen = not names and bool(
        re.search(
            r"\b(?:screen\w*|longs?|ideas?|candidates?|setups?|opportunities|breakouts?|pullbacks?|shortlist|swing trades?|pick|find|stocks|positions)\b",
            text,
        )
    )
    if not screen and not names:
        raise RequestError(
            "Name a stock in the local snapshot, or ask “Find three longs for five days”."
        )
    if len(names) > 3 or opts["count"] > 3:
        raise RequestError("Choose up to three stocks per brief.")
    if re.search(r"\b(?:compare|versus|vs)\b", text) and len(names) == 1:
        raise RequestError("Name both stocks to compare. Try two full tickers.")
    news = (
        not c.demo
        and (
            include_news
            or bool(
                re.search(r"\b(news|headlines|sentiment|articles|catalysts?)\b", text)
            )
        )
        and not re.search(
            r"\b(?:offline|local only|no news|without (?:news|headlines))\b", text
        )
    )
    if not 1 <= opts["days"] <= 30:
        raise RequestError("Choose 1–30 sessions for Computer research.")
    return opts, names, news


def research_steps(c, question, include_news):
    opts, names, include_news = research_goal(c, question, include_news)
    before = c.data.calls
    old_context = c.ctx.copy()
    saved = False
    try:
        c.local_route = False
        days, paths = opts["days"], opts["paths"]
        plan = [
            "Check daily prices" if names else "Screen for long setups",
            "Check market breadth and daily charts",
            "Read financial snapshots",
            f"Simulate {days} sessions and backtest the setup",
        ]
        if include_news:
            plan.append("Search recent headlines and sentiment")
        plan.append("Write and save the research brief")
        log, gaps = [], []
        a = dict(
            kind="research",
            quotes=[],
            charts=[],
            funds=[],
            simulations=[],
            tests=[],
            computer=dict(
                steps=log,
                days=days,
                paths=paths,
                gaps=gaps,
                news=include_news,
                demo=c.demo,
            ),
        )

        def stage():
            return dict(plan=plan, done=list(log), calls=c.data.calls - before)

        def record(summary):
            log.append(dict(name=plan[len(log)], result=summary))

        def collect(key, sym, label, action):
            try:
                result = action()
                a[key].append(result)
                return result
            except (RequestError, ValueError, subprocess.SubprocessError) as err:
                gaps.append(sym + " · " + label + " · " + safe_public_error(err))

        yield stage()
        if names:
            a["quotes"] = [why(c.quotes[n].copy()) for n in names]
            record(", ".join(names))
        else:
            found = c.scan(question.lower(), with_drafts=False)
            a["scan"] = scan = found["scan"]
            a["quotes"] = found["quotes"]
            names = [q["symbol"] for q in a["quotes"]]
            days = scan["days"]
            a["computer"]["days"] = days
            plan[3] = f"Simulate {days} sessions and backtest the setup"
            record(
                f'{scan["scanned"]} checked · {scan["matched"]} matched · {len(names)} selected'
            )
        a["compare"] = len(names) > 1
        a["sources"] = (
            "Synthetic practice data."
            if c.demo
            else "EODHD daily closes and financial snapshots from the local database. Verify earnings dates and other events separately."
        )
        if a.get("scan"):
            a[
                "sources"
            ] += " The screen requires positive 21- and 63-session returns. Ranking uses 21-session return relative to ATR as a percentage of price."
        if names:
            c.ctx.update(focus=names, horizon=days, interval="1d")
            if len(names) > 1 or not c.ctx.get("list"):
                c.ctx["list"] = names
            a["lead"] = f"{days}-session swing review"
            yield stage()
            a.update(c.pulse([], headlines=False))
            for q in a["quotes"]:
                sym = q["symbol"]
                chart = collect(
                    "charts", sym, "daily chart", lambda: c.chart(sym, "1d")
                )
                if chart:
                    chart["bars"] = chart["bars"][-253:]
                    q["recent"] = [b["close"] for b in chart["bars"][-21:]]
                if q.get("status") not in ("Current", "Demo"):
                    gaps.append(
                        f'{sym} · {q["status"]} prices as of {q["date"]}. Refresh the snapshot.'
                    )
            record(f'{len(a["charts"])} charts · {len(a["regions"])} markets')
            yield stage()
            for sym in names:
                f = collect("funds", sym, "financials", lambda: c.details(sym))
                if f and not (f["quote"].get("fund") or f.get("annual")):
                    gaps.append(sym + " · No financial figures on file.")
            record(f'{len(a["funds"])} snapshots checked')
            yield stage()
            for q in a["quotes"]:
                sym = q["symbol"]
                rule = opts["rule"] or (
                    "Breakout" if q.get("trend") == "Breakout" else "Pullback"
                )
                collect(
                    "simulations",
                    sym,
                    "simulation",
                    lambda: c.tool("simulate", symbol=sym, days=days, paths=paths),
                )
                collect(
                    "tests",
                    sym,
                    "backtest",
                    lambda: c.tool("test", symbol=sym, rule=rule, days=days),
                )
            record(
                f'{len(a["simulations"])} simulations · {paths:,} paths each · {len(a["tests"])} historical tests'
            )
            if include_news:
                yield stage()
                coverage = c.pulse(names)
                a["news"] = coverage["news"]
                if coverage.get("warning"):
                    gaps.append(coverage["warning"])
                record(
                    f'{sum(len(v["news"]) for v in a["news"])} headlines · {c.data.calls-before} EODHD requests'
                )
        else:
            plan[1:] = plan[-1:]
            a["lead"] = "No stocks passed the screen"
            a["next"] = "Check snapshot dates or broaden the filters."
            a["computer"]["news"] = False
        yield stage()
        a["eodhd_requests"] = c.data.calls - before
        if names and os.getenv("SLMAR_QUANT_NO_AI") != "1":
            c.discuss(question, a)
        record(
            a.get("model", {}).get("id")
            or ("Review unavailable" if a.get("model_error") else "Data tools only")
        )
        c.ctx["last_kind"] = "research"
        result = c.save(question, a)
        saved = True
        return result
    finally:
        if not saved:
            c.ctx = old_context
