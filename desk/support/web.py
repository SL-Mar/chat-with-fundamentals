"""A local browser session owns a single chat engine. JSON travels on anonymous pipes."""


def web_worker(exe, path, session, demo):
    import contextlib
    import secrets

    wire = sys.stdout

    def send(payload):
        wire.write(
            json.dumps(
                payload, allow_nan=False, ensure_ascii=False, separators=(",", ":")
            )
            + "\n"
        )
        wire.flush()

    def read():
        line = sys.stdin.readline()
        if not line:
            raise EOFError
        return json.loads(line)

    class WebConversation(Conversation):
        interactive = True
        flash_only = False
        saved_id = None
        replayed = None
        workflow = None
        step_token = None
        area = None
        insight = None

        # A desk owns a saved answer only when every embedded proposal belongs
        # to it too. Old combined digests stay in the archive, outside desk chat.
        def desk_messages(
            self,
            *,
            limit,
            before=2**62,
            message=None,
            all_threads=False,
            summaries=False,
        ):
            fields = (
                "json_extract(m.body,'$.artifact.kind'), json_extract(m.body,'$.artifact.ref')"
                if summaries
                else "m.body"
            )
            return self.db.execute(
                f"""SELECT m.id,m.at,m.question,{fields}
                FROM ot_messages m JOIN ot_threads t ON m.thread=t.id
                WHERE t.session=:session AND (:all_threads OR m.thread=:thread)
                AND m.id<:before AND (:message IS NULL OR m.id=:message)
                AND (:area IS NULL OR (
                    json_extract(m.body,'$.artifact.area')=:area
                    AND coalesce(json_extract(m.body,'$.deskView.area'),:area)=:area
                    AND NOT EXISTS(SELECT 1 FROM json_each(m.body,'$.insights') j
                        WHERE json_extract(j.value,'$.area') IS NOT :area)
                ))
                ORDER BY m.id DESC LIMIT :limit""",
                dict(
                    session=self.session,
                    thread=self.thread,
                    all_threads=all_threads,
                    before=before,
                    message=message,
                    area=self.area,
                    limit=limit,
                ),
            ).fetchall()

        def previous(self, limit=4):
            rows = self.desk_messages(limit=limit)
            return [(q, json.loads(body)) for _, _, q, body in reversed(rows)]

        def desk(self, area):
            data = desk_stack(self, area)
            self.desk_rows = data["cards"]
            self.insight = next(iter(data["cards"]), None)
            if area != self.area:
                self.area = area
                row = self.db.execute(
                    """SELECT id,context FROM ot_threads
                    WHERE session=? AND json_extract(context,'$.desk_area')=?
                    ORDER BY at DESC,id DESC LIMIT 1""",
                    (self.session, area),
                ).fetchone()
                self.thread, self.ctx = (
                    (row[0], json.loads(row[1])) if row else (None, {})
                )
            if not self.thread:
                self.ctx = {}
                self.focus_proposal()
            data["manual"] = [
                dict(id=i, at=stamp, question=question, kind=kind, ref=ref)
                for i, stamp, question, kind, ref in self.desk_messages(
                    limit=40, all_threads=True, summaries=True
                )
            ]
            data["status"] = self.status()
            return data

        def focus_proposal(self):
            if self.insight and self.insight.get("side"):
                # Preserve the ranking even when a name has daily bars only.
                symbols = [q["symbol"] for q in self.insight["picks"]]
                self.ctx.update(
                    desk_ref=self.insight["ref"],
                    list=symbols,
                    focus=[s for s in symbols if s in self.quotes],
                )

        def select_proposal(self, req, text=""):
            if not self.area:
                return
            ref = req.get("ref")
            reply = req.get("replyTo")
            prior = {}
            if reply is not None:
                rows = self.desk_messages(limit=1, message=reply, all_threads=True)
                if not rows:
                    raise RequestError("Open an answer in this workspace first.")
                prior = json.loads(rows[0][3]).get("artifact", {})
                ref = prior.get("ref")
            side = None
            if self.area != "shipping" and not re.search(
                r"\b(?:papers?|openalex|short.term|long.term)\b", text
            ):
                match = re.search(r"\b(short|long)s?\b", text)
                if match:
                    side = match[1]
            selected = next((x for x in self.desk_rows if x["ref"] == ref), None)
            if side and (not selected or selected.get("side") != side):
                selected = next(
                    (
                        x
                        for x in self.desk_rows
                        if x.get("latest") and x.get("side") == side
                    ),
                    None,
                )
            if not (side or ref):
                selected = next(iter(self.desk_rows), None)
            self.insight = selected
            if prior.get("context") and not side:
                # A manual screen has its own ranking, even when requested
                # while a scheduled proposal was open.
                self.ctx.update(prior["context"])
            elif selected and (req.get("ref") or side):
                self.focus_proposal()

        def discuss(self, text, answer):
            return discuss_locally(self, super().discuss, text, answer)

        def facts(self, answer):
            facts = super().facts(answer)
            if self.insight and answer.get("kind") in ("chat", "shipping", "desk_view"):
                facts["desk"] = {
                    k: self.insight.get(k)
                    for k in (
                        "area",
                        "headline",
                        "status",
                        "asof",
                        "view",
                        "strategy",
                        "action",
                        "reasons",
                        "side",
                        "picks",
                        "broker",
                        "exposure",
                    )
                }
            return facts

        def advance(self, req):
            if req["op"] == "research":
                if self.workflow:
                    self.workflow.close()
                self.workflow = research_steps(
                    self,
                    clean(req.get("text", ""), 2000).strip(),
                    req.get("news") is True,
                )
            elif not self.workflow or self.step_token != req.get("token"):
                raise RequestError("This research step has expired.")
            elif req.get("cancel"):
                self.workflow.close()
                self.workflow = None
                return dict(stopped=True, status=self.status())
            self.step_token = None
            try:
                progress = next(self.workflow)
            except StopIteration as finished:
                self.workflow = None
                return dict(message=self.snapshot(finished.value), status=self.status())
            except Exception:
                self.workflow = None
                raise
            self.step_token = secrets.token_hex(16)
            return dict(progress=dict(progress, token=self.step_token))

        def chart(self, sym, text, full=True):
            return super().chart(sym, text, True)

        def save(self, text, answer):
            if self.area:
                self.ctx["desk_area"] = self.area
                answer["artifact"] = owner_artifact(self.area, text, answer)
                answer["artifact"]["context"] = {
                    k: self.ctx[k]
                    for k in ("focus", "list", "last_kind", "interval", "horizon")
                    if k in self.ctx
                }
                selected = answer.get("deskView") or self.insight
                if selected and selected["area"] == self.area:
                    answer["artifact"]["ref"] = selected["ref"]
            self.saved_id = super().save(text, answer)
            return self.saved_id

        def replay(self, a):
            self.replayed = a

        def route(self, question):
            if self.area:
                report = desk_question(self, question, self.insight)
                if report:
                    return report
                ticker = re.fullmatch(
                    r"([A-Z0-9._-]+\.(?:US|PA))\s+(?:(?:\d+(?:d|w|mo))\s+)?(?:chart|candles)",
                    question.strip(),
                    re.I,
                )
                symbol = ticker[1].upper() if ticker else None
                if not symbol and re.fullmatch(
                    r"(?:show |draw )?(?:chart|candles)(?: for)? (?:the )?(?:first|second|third|fourth|fifth|#[1-5])(?: one)?[?.]?",
                    question.strip(),
                    re.I,
                ):
                    refs = self.references(question.lower())
                    if len(refs) == 1:
                        symbol = refs[0]
                if symbol and symbol not in self.quotes and not self.demo:
                    chart = price_only_chart(self, symbol, question)
                    self.ctx["focus"] = [symbol]
                    return dict(
                        kind="candles",
                        charts=[chart],
                        sources="Daily prices from the local archive.",
                    )
            a = super().route(question)
            if (
                a["kind"] == "stock"
                and len(a.get("quotes", [])) == 1
                and not a.get("drafts")
            ):
                sym = a["quotes"][0]["symbol"]
                a["charts"] = [self.chart(sym, "1d")]
                self.ctx["interval"] = "1d"
            return a

        def item(self, row):
            i, stamp, q, body = row
            a = json.loads(body)
            if a.get("insights"):
                digest_tables(self.db)
                for x in a["insights"]:
                    tracked_results(self, x)
                    row = self.db.execute(
                        "SELECT action,rating,note FROM sq_actions WHERE session=? AND ref=?",
                        (self.session, x["ref"]),
                    ).fetchone()
                    if row:
                        x["state"] = dict(decision=row[0], rating=row[1], note=row[2])
            for c in a.get("charts", []):
                c.pop("file", None)
            if a.get("compare") or a.get("scan"):
                a["metrics"] = comparison_summary(a["quotes"])
            return dict(id=i, at=stamp, question=q, body=a)

        def memory(self, text):
            if self.area and text in (
                "history",
                "chats",
                "artifacts",
                "artefacts",
                "library",
                "list",
            ):
                for i, _, q, kind, _ in self.desk_messages(
                    limit=20, all_threads=True, summaries=True
                ):
                    line(f"#{i}  ", kind + " · " + one_line(q, 80))
                say("Type show followed by an answer number.", style=muted)
                return True
            resume = re.fullmatch(r"resume (?:chat |answer |artifact )?#?(\d+)", text)
            if (
                self.area
                and resume
                and not self.db.execute(
                    "SELECT 1 FROM ot_threads WHERE session=? AND id=? AND json_extract(context,'$.desk_area')=?",
                    (self.session, int(resume[1]), self.area),
                ).fetchone()
            ):
                raise RequestError("Open the workspace that owns this conversation.")
            return super().memory(text)

        def snapshot(self, n):
            rows = self.desk_messages(limit=1, message=n, all_threads=True)
            if not rows:
                raise RequestError("This answer is unavailable in this workspace.")
            return self.item(rows[0])

        def timeline(self, before=2**62):
            rows = self.desk_messages(limit=9, before=before)
            items = []
            total = 0
            for r in rows[:8]:
                if items and total + len(r[3]) > 9500000:
                    break
                items.append(self.item(r))
                total += len(r[3])
            return dict(items=items[::-1], more=len(rows) > len(items))

        def status(self):
            last = self.desk_messages(limit=1, summaries=True)
            costs = reply_json(
                subprocess.check_output(self.cmd + ["cost"], text=True, timeout=10)
            )
            mode = (
                "tools"
                if os.getenv("SLMAR_QUANT_NO_AI") == "1"
                else (
                    "flash"
                    if self.deepseek and self.flash_only
                    else "auto"
                    if self.deepseek
                    else "local"
                )
            )
            examples = (
                ("MC.PA", "AIR.PA", "TTE.PA")
                if self.area == "fr"
                else ("ATLAS.US", "SWING-DEMO.US", "AAPL.US", "MSFT.US", "SPY.US")
            )
            suffix = ".PA" if self.area == "fr" else ".US"
            return dict(
                threads=[],
                thread=self.thread,
                mode=mode,
                demo=self.demo,
                modelDown=self.model_down,
                lockedAI=disabled,
                day=costs["day"],
                month=costs["month"],
                pending=costs["pending"],
                hasKey=bool(credential()),
                sample=sample,
                focus=self.ctx.get("focus", []),
                shortlist=self.ctx.get("list", []),
                examples=[k for k in examples if k in self.quotes][:3]
                or [k for k in self.quotes if k.endswith(suffix)][:2],
                latest=last[0][0] if last else None,
            )

        def delete_answer(self, req):
            msg = req.get("id")
            if type(msg) != int or not 1 <= msg < 2**63:
                raise RequestError("Invalid answer.")
            quant_tables(self.db)
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                row = self.db.execute(
                    """SELECT m.thread FROM ot_messages m JOIN ot_threads t ON m.thread=t.id
                    WHERE m.id=? AND m.at=? AND t.session=? AND json_extract(m.body,'$.artifact.area')=?""",
                    (msg, req.get("at"), self.session, self.area),
                ).fetchone()
                if not row:
                    raise RequestError(
                        "That answer has already been removed or belongs to a different session."
                    )
                tid = row[0]
                self.db.execute("DELETE FROM ot_messages WHERE id=?", (msg,))
                self.db.execute(
                    "DELETE FROM sq_feedback WHERE session=? AND ref=?",
                    (self.session, "brief-" + str(msg)),
                )
                first = self.db.execute(
                    "SELECT question FROM ot_messages WHERE thread=? ORDER BY id LIMIT 1",
                    (tid,),
                ).fetchone()
                if first:
                    self.db.execute(
                        "UPDATE ot_threads SET title=?,context=?,at=(SELECT max(at) FROM ot_messages WHERE thread=?) WHERE id=?",
                        (
                            one_line(first[0], 90),
                            json.dumps(dict(desk_area=self.area)),
                            tid,
                            tid,
                        ),
                    )
                else:
                    self.db.execute("DELETE FROM ot_threads WHERE id=?", (tid,))
            if self.thread == tid:
                self.ctx = {}
                if not first:
                    self.thread = None
            return dict(removed=True, status=self.status())

        def website(self, req):
            op = req.get("op")
            if op == "stack":
                return self.desk(req.get("area"))
            if op == "risk":
                if (
                    self.demo
                    or req.get("confirmed") is not True
                    or self.area not in BENCHMARK_NEWS
                ):
                    raise RequestError("Confirm the EODHD checks for a market desk.")

                def current_basket():
                    fresh = current_cards(
                        self.path.parent, self.db, dt.datetime.now(UTC)
                    )
                    card = next(
                        (
                            x
                            for x in fresh
                            if x["area"] == self.area and x["ref"] == req.get("ref")
                        ),
                        None,
                    )
                    if (
                        not card
                        or card.get("ref") != req.get("ref")
                        or [p["symbol"] for p in card["picks"]] != req.get("symbols")
                    ):
                        raise RequestError("The basket changed. Reopen this desk.")
                    return card

                card = current_basket()
                refresh_risk(self.db, card, confirmed=True)
                updated = current_basket()
                title = "Event check · " + ", ".join(req["symbols"])
                if db_publication(self.db, card["ref"]):
                    updated["warning"] = (
                        "Manual reassessment. The published decision stays on record."
                    )
                message = self.save(
                    title,
                    dict(
                        kind="desk_view",
                        lead=title,
                        deskView=updated,
                        sources=updated["action"],
                    ),
                )
                return dict(message=self.snapshot(message), status=self.status())
            if op in ("sidebar", "watch"):
                return market_sidebar(self, req)
            if op in ("trend_detail", "trend_batch"):
                # A question must not switch the user's active market or thread.
                import copy

                view = copy.copy(self)
                view.area = req.get("area")
                view.desk_rows = desk_stack(view, view.area)["cards"]
                return trend_request(view, req)
            if op in ("trends", "pin_trend", "archive_trend"):
                return trend_request(self, req)
            if op == "universe":
                return universe_page(self, req)
            if op == "saved":
                return dict(message=self.snapshot(int(req["id"])))
            if (
                op in ("ask", "research")
                and req.get("area") in DESK_NAMES
                and req["area"] != self.area
            ):
                self.desk(req["area"])
            if op == "research":
                self.select_proposal(req)
            if op in ("advance", "research"):
                return self.advance(req)
            if self.workflow and op not in ("older", "download"):
                self.workflow.close()
                self.workflow = None
            if op == "delete_answer":
                return self.delete_answer(req)
            if op in ("desks", "assess", "decision", "rating", "remove_tile"):
                return desk_request(self, req)
            if op in (
                "equities",
                "factors",
                "outcomes",
                "comment",
                "opening",
                "daily_prices",
            ):
                return markets_request(self, req)
            if op == "download":
                if req.get("id"):
                    c = self.snapshot(int(req["id"]))["body"]["charts"][
                        int(req["index"])
                    ]
                else:
                    c = self.chart(sample, "1d")
                return dict(
                    html=self.chart_document(c),
                    name=c["quote"]["symbol"] + "-" + c["interval"] + ".html",
                )
            if op == "older":
                return self.timeline(int(req["before"]))
            if op == "state":
                result = self.timeline()
            elif op == "provider":
                mode = req["mode"]
                if mode not in ("flash", "auto", "tools", "local") or (
                    disabled and mode != "tools"
                ):
                    raise RequestError("Model unavailable in this run.")
                if mode in ("flash", "auto"):
                    if os.getenv("CWF_LOCAL"):
                        raise RequestError("CWF uses local models only.")
                    if self.demo:
                        raise RequestError("Cloud reviews are disabled in simulation.")
                    if req.get("confirm") is not True:
                        raise RequestError("Confirm paid reviews first.")
                    os.environ.pop("SLMAR_QUANT_NO_AI", None)
                    try:
                        self.routing_info("deepseek on")
                    except Exception:
                        if old_mode == "tools":
                            os.environ["SLMAR_QUANT_NO_AI"] = "1"
                        raise
                    self.flash_only = mode == "flash"
                else:
                    self.deepseek = False
                    self.router_config.clear()
                    if mode == "tools":
                        os.environ["SLMAR_QUANT_NO_AI"] = "1"
                    else:
                        os.environ.pop("SLMAR_QUANT_NO_AI", None)
                self.model_down = False
                result = {}
            elif op == "ask":
                question = clean(req.get("text", ""), 2000).strip()
                if not question:
                    raise RequestError("Enter a question.")
                lower = question.lower().strip().lstrip("/")
                self.saved_id = None
                self.replayed = None
                if lower in (
                    "digest",
                    "morning digest",
                    "shipping",
                    "shipping intelligence",
                    "us market",
                    "fr market",
                    "followed",
                ):
                    return desk_request(
                        self,
                        dict(
                            op="assess",
                            area={
                                "us market": "us",
                                "fr market": "fr",
                                "shipping intelligence": "shipping",
                                "shipping": "shipping",
                            }.get(
                                lower,
                                lower if lower == "followed" else self.area or "all",
                            ),
                        ),
                    )
                if lower == "deepseek on":
                    raise RequestError(
                        "Choose a paid review mode in the model menu first."
                    )
                if lower == "connect" and os.getenv("CWF_LOCAL"):
                    return dict(note="EODHD is connected locally." if credential() else "Open the EODHD connection in the CWF sidebar.")
                if lower == "connect" and self.demo:
                    raise RequestError("Simulation uses synthetic data.")
                if lower in ("cost", "costs"):
                    ledger = reply_json(
                        subprocess.check_output(
                            self.cmd + ["cost"], text=True, timeout=5
                        )
                    )
                    count = self.db.execute(
                        "SELECT service, count(*) FROM ot_source_usage WHERE service LIKE 'EODHD %' AND substr(at,1,10)=? GROUP BY service",
                        (dt.datetime.now(UTC).date().isoformat(),),
                    ).fetchall()
                    result = dict(
                        costs=dict(
                            summary=self.costs(),
                            calls=ledger["calls"][:12],
                            requests=count,
                        )
                    )
                else:
                    self.select_proposal(req, lower)
                    self.ask(question)
                    if lower.startswith("resume ") or lower in ("new", "new chat"):
                        result = self.timeline()
                    elif self.saved_id:
                        result = dict(message=self.snapshot(self.saved_id))
                    elif self.replayed is not None:
                        result = dict(
                            message=self.snapshot(int(re.search(r"\d+$", lower)[0]))
                        )
                    else:
                        result = dict(note=capture.getvalue().strip())
            else:
                raise RequestError("Unknown request.")
            if result.get("items") == [] and sample:
                if not self.ctx.get("focus"):
                    self.ctx["focus"] = [sample]
                result["example"] = self.chart(sample, "1d")
            result["status"] = self.status()
            return result

    # Pause the original journal workflow at each existing prompt. Private
    # responses never become chat messages, log entries or shell arguments.
    def prompt(label, secret=False):
        token = secrets.token_hex(12)
        response = dict(
            prompt=dict(
                label=label.rstrip(" ›"),
                private=secret,
                preview=capture.getvalue().strip()[-3200:],
                token=token,
            )
        )
        while True:
            send(response)
            r = read()
            if r.get("op") == "state":
                continue
            if r.get("op") != "reply" or r.get("token") != token or r.get("cancel"):
                raise RequestError("Cancelled.")
            return clean(r.get("value", ""), 2048)

    globals()["input"] = prompt
    getpass.getpass = lambda label: prompt(label, True)
    disabled = os.getenv("SLMAR_QUANT_NO_AI") == "1"
    with contextlib.redirect_stdout(io.StringIO()):
        c = WebConversation(exe, path, session, demo)
        # No implicit import of external archives for CWF. The user can
        # refresh the encrypted snapshot explicitly in the local terminal.
        if not os.getenv("CWF_LOCAL"):
            try:
                c.sync()
            except Exception:
                pass
        c.market_data()
        sample = next(
            (k for k in ("SWING-DEMO.US", "SPY.US", "AAPL.US") if k in c.quotes),
            next(iter(c.quotes), ""),
        )
    while True:
        try:
            req = read()
            old_mode = "tools" if os.getenv("SLMAR_QUANT_NO_AI") == "1" else "local"
            with contextlib.redirect_stdout(io.StringIO()) as capture:
                result = c.website(req)
            send(result)
        except EOFError:
            return
        except Exception as e:
            send(dict(error=safe_public_error(e)))
