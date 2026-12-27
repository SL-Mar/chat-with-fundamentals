"""Local artifact renderer for owner research. Never runs a model or places an order."""


def discuss_locally(self, local, text, answer):
    # Try the local model on every request. Never escalate an empty,
    # invalid or rejected model response, or retry a paid dispatch.
    fallback = self.deepseek
    self.deepseek = False
    self.model_down = False
    self.ollama_offline = False
    try:
        local(text, answer)
    finally:
        self.deepseek = fallback
    if self.ollama_offline and fallback and self.router_ready():
        evidence = self.review_evidence(answer)
        if evidence:
            answer["fallback"] = "Ollama unavailable · OpenRouter fallback"
            self.review(evidence, answer)


def owner_artifact(area, question, answer):
    # The answer holds the underlying datasets. Store the rendering plan with the
    # same message, so a saved artifact never re-fetches or re-bills its sources.
    kinds = (
        ("computer", "Swing report"),
        ("charts", "Price chart"),
        ("simulations", "Monte Carlo"),
        ("funds", "Financials"),
        ("papers", "Research papers"),
        ("news", "News"),
        ("tests", "Backtest"),
        ("deskView", "Desk report"),
        ("insights", "Desk report"),
        ("quotes", "Market table"),
        ("book", "Journal"),
        ("regions", "Market breadth"),
        ("shipping", "Shipping report"),
    )
    kind = next((label for key, label in kinds if answer.get(key)), "Research note")
    if len(answer.get("quotes", [])) > 1 and not answer.get("computer"):
        kind = "Comparison"
    body = dict(area=area, kind=kind, title=question[:160], origin="owner")
    if answer.get("computer"):
        steps = answer["computer"]["steps"]
        body["network"] = [
            dict(
                id=str(i),
                name=name,
                line=step["result"],
                parents=[str(i - 1)] if i else [],
            )
            for i, (name, step) in enumerate(
                zip(
                    ["Screen", "Prices", "Financials", "Risk"]
                    + (["News"] if len(steps) > 5 else [])
                    + ["Review"],
                    steps,
                )
            )
        ]
    return body


def shipping_report(c, text, card):
    if not card:
        raise ValueError("Waiting for the first shipping observation.")
    readings = card.get("readings", [])
    q = text.casefold()
    filters = [
        (
            r"gibraltar|dover|traffic|transit|tanker|corridor",
            r"Gibraltar|Dover|Suez|Strait|Cape|Canal",
        ),
        (r"export|supply", r"export"),
        (r"brent|spread|oil|diesel|fuel|energy", r"Brent|diesel|WTI|spread"),
    ]
    match = next((f for term, f in filters if re.search(term, q)), None)
    selected = [r for r in readings if not match or re.search(match, r["label"], re.I)]
    test = card.get("test")
    if (
        re.search(r"valid|promot|reject|protocol|test|disprov|confirm|invalid", q)
        and test
    ):
        lead = test["state"] + " · " + test["protocol"] + " " + test["result"]
    elif match and selected:
        lead = " · ".join(
            f"{r['label']} {r['change']:+g} {r['unit']} through {r['end']}"
            for r in selected[:3]
        )
    else:
        lead = card["headline"] + " " + card["action"]
    return dict(
        kind="shipping",
        shipping=dict(readings=selected, test=test),
        lead=lead,
        sources=" ".join(card["evidence"])[:1600],
    )


def desk_question(c, question, card):
    """Use the active hypothesis as evidence for natural follow-ups."""
    text = question.lower().strip(" ?.")
    if not card:
        return None
    if (
        c.area in ("fr", "us")
        and re.search(r"\b(shorts?|longs?|liquidity|borrow|spread|ranking)\b", text)
        and not re.search(
            r"\.(us|pa)\b|chart|backtest|news|papers|monte carlo|^fill |^exit |^book|^cancel |^trail |^save |^find three",
            text,
        )
    ):
        return dict(
            kind="desk_view",
            lead=card["headline"],
            deskView=card,
            sources=card["view"] + " " + card["action"],
        )
    if c.area == "shipping" and not re.search(
        r"\.(?:us|pa)\b|openalex|academic papers|scholarly articles|research papers|^papers |^book$|^positions$|^fill |^exit |^cancel |^trail |^save plans?|monte carlo|candles|fundamentals|tickers?|stocks?",
        text,
    ):
        return shipping_report(c, question, card)
    if re.search(
        r"\b(?:why|risks?|bearish|catalysts?|invalidation|hypothesis|go.no.go|no.go|conviction|decision|rationale|what do you think|long proposals)\b",
        text,
    ) and not re.search(
        r"\.(?:us|pa)\b|chart|fundamental|simulat|backtest|news|articles|papers|positions|limits|book|plans?|earnings|trade|^fill |^exit |^cancel |^trail ",
        text,
    ):
        return dict(
            kind="desk_view",
            lead=card["headline"],
            sources=card["view"] + " " + card["action"],
            deskView=card,
        )
    return None
