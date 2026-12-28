"""Offline regression checks for the daily chart, database indicator and saved blocks."""

from pathlib import Path
import os
import runpy
import sqlite3
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[2]
fixture = runpy.run_path(str(root / "examples/try_cwf.py"))["fixture"]


def check_volume(page):
    node = page.locator
    # Uniform overlap for an ordinary bar and all shares in one bin for a flat bar.
    assert page.evaluate("""() => {
        const {profile, weighted} = window.cwfVolume;
        const bars = [[1704205800,10,100,null,10,12,10],[1704206100,11,50,null,11,11,11]];
        const m = profile(bars, 1);
        const flat = (t,p,v) => [t,p,v,null,p,p,p];
        const intraday = [flat(1704205800,10,100), flat(1704206100,14,300),
                          flat(1704292200,17,100)];
        return m.total===150 && m.peak===1 && m.bins.join(",")==="50,100" &&
          profile([[1,10,200,null,10,null,null]],1)===null &&
          profile([flat(1,10,0)],1)===null &&
          weighted(intraday,0,true).map(p=>p.value).join(",")==="10,13,17" &&
          weighted(intraday,1,false).at(-1).value===14.75 &&
          Math.abs(weighted(bars,0,false)[0].value-32/3)<1e-12;
    }""")
    profile = node('[data-study="profile"]')
    node('[data-period="22"]').click()
    expect(profile).to_have_attribute("data-bars", "22")
    assert profile.get_attribute("data-peak")
    node('[data-period="63"]').click()
    expect(profile).to_have_attribute("data-bars", "63")
    for study in ("profile", "vol", "vwap"):
        toggle = node(f'[data-study="{study}"]')
        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", "false")
        toggle.click()
        expect(toggle).to_have_attribute("aria-pressed", "true")
    anchor = node(".pick-anchor")
    vwap = node('[data-study="vwap"]')
    start = vwap.get_attribute("data-start")
    assert start
    anchor.click()
    expect(node(".anchor-help")).to_be_visible()
    page.keyboard.press("Escape")
    expect(node(".anchor-help")).to_be_hidden()
    anchor.click()
    node("#brief-plot #chart").click(position={"x": 130, "y": 80})
    expect(vwap).not_to_have_attribute("data-start", start)
    expect(node(".anchor-help")).to_be_hidden()
    expect(node("#modal")).to_be_hidden()
    print(
        "PASS volume allocation, profile zoom, session reset, toggles and VWAP anchor",
        flush=True,
    )


def check_intraday(page):
    # Two local dates. The second session has two flat hours with
    # unequal volumes. A correct daily reset and aggregation give 13.
    page.set_viewport_size({"width": 1440, "height": 900})
    bars = []
    for start in [1704205800, 1704292200]:
        for i in range(24):
            p, v = (10, 100) if i < 12 else (14, 300)
            if start == 1704205800:
                p = 12
            bars.append([start + i * 300, p, v, None, p, p, p])
    page.route("**/api/intraday", lambda r: r.fulfill(json=bars[::-1]))
    node = page.locator
    node('[data-act="blockPicker"]').first.click()
    node('[data-act="pickBlock"][data-id="candles"]').click()
    node("#bSymbol").fill("SPY.US")
    node("#bInterval").select_option("5m")
    node('[data-act="commitBlock"]').click()
    view = node("[data-kind=candles]")
    for period, count in (("5m", 48), ("15m", 16), ("30m", 8), ("1h", 4)):
        if period != "5m":
            view.locator("[data-grain]").select_option(period)
        expect(view.locator("[data-study=profile]")).to_have_attribute(
            "data-bars", str(count)
        )
        expect(view.locator("[data-study=vwap]")).to_contain_text("VWAP ≈ 13.00")
        expect(view.locator(".pick-anchor")).to_have_count(0)
    print("PASS SPY session VWAP at 5, 15, 30 and 60 minutes", flush=True)


def exercise(page, folder, url):
    errors = []
    calls = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    origin = url.split("/#")[0]

    def offline(route):
        if route.request.url.startswith(origin + "/"):
            calls.append(route.request.url.split("/")[-1])
            route.continue_()
        else:
            route.abort()

    page.route("**/*", offline)
    page.set_default_timeout(9000)
    node = page.locator

    def button(action, key=None):
        selector = f'[data-act="{action}"]'
        if key is not None:
            selector += f'[data-id="{key}"]'
        return node(selector).first

    with sqlite3.connect(folder / "fr.sqlite") as db:
        last = db.execute("SELECT max(date) FROM sessions").fetchone()[0]
        db.execute("DELETE FROM sessions WHERE date = ?", (last,))
    page.goto(url + "/brief")
    expect(node("#flowStatus")).to_contain_text("FR stale")
    node("#flowStatus").click()
    expect(node(".flow-list")).to_contain_text("Stale")
    expect(node('.flow-list [data-id="prices:CAC.PA"]')).to_be_visible()
    # Simulate the independent archive importer finishing while CWF stays open.
    with sqlite3.connect(folder / "fr.sqlite") as db:
        db.execute("INSERT INTO sessions VALUES(?)", (last,))
    button("close").click()
    node("#quickRefresh").click()
    expect(node(".market.active .market-date")).to_contain_text(last)
    expect(node("#flowStatus")).not_to_contain_text("FR stale")
    expect(node("#notice")).to_contain_text("No credits used")
    assert "data" not in calls
    print(
        "PASS stale archive detected and refreshed without spending credits", flush=True
    )

    button("area", "us").click()
    first = node(".brief-row.current").get_attribute("data-brief-stock")
    page.keyboard.press("ArrowDown")
    expect(node(".brief-row.current")).not_to_have_attribute("data-brief-stock", first)
    page.keyboard.press("ArrowUp")
    expect(node(".brief-row.current")).to_have_attribute("data-brief-stock", first)
    node(".event-dot").first.click()
    expect(node(".catalyst-list a").first).to_be_visible()
    button("close").click()
    check_volume(page)
    levels = node(".zones[data-count]")
    levels.wait_for()
    assert int(levels.get_attribute("data-count")) > 2
    assert int(levels.get_attribute("data-shown")) > 0
    levels.click()
    expect(node("#modalHeading")).to_have_text("Support and resistance")
    expect(node(".sr-row")).to_have_count(int(levels.get_attribute("data-count")))
    node("#srGrade").select_option("2")
    expect(node("#srGrade")).to_have_value("2")
    assert (
        not node('.sr-row:not([data-strength="Major"])')
        .filter(has_text="On chart")
        .count()
    )
    node("#srGrade").select_option("0")
    previous = int(levels.get_attribute("data-shown"))
    node("#srDense").check()
    expect(node("#srDense")).to_be_checked()
    assert int(levels.get_attribute("data-shown")) >= previous
    button("toggleZones").click()
    expect(levels).to_have_attribute("data-shown", "0")
    expect(node(".zones")).to_have_attribute("aria-pressed", "false")
    chart = node("#brief-plot #chart")
    chart.click(button="right", position={"x": 180, "y": 61})
    node(".alert-at").click()
    tag = node(".alert-tag .drag-alert")
    expect(tag).to_be_visible()
    original = tag.inner_text()
    tag.click()
    expect(tag).to_have_text(original)
    pos = tag.bounding_box()
    page.mouse.move(pos["x"] + 9, pos["y"] + 8)
    page.mouse.down()
    page.mouse.move(pos["x"] + 9, pos["y"] + 60, steps=8)
    page.mouse.up()
    expect(tag).not_to_have_text(original)
    node(".alert-tag [data-act=removeAlert]").click()
    expect(tag).to_have_count(0)
    assert node("#research").is_hidden()
    print("PASS news, levels, direct alert creation, drag and removal", flush=True)

    button("newView").click()
    query = node("#compose textarea")
    query.fill("Compare LUMEN.US and ASTER.US over 60 sessions.")
    query.press("Enter")
    node(".pair-stats").wait_for()
    node('[data-plot="ratio"]').click()
    expect(node('[data-plot="ratio"]')).to_have_class("active")
    button("pairDays", "0:120").click()
    expect(button("pairDays", "0:120")).to_have_class("active")
    node("[data-plot=spread]").wait_for()
    button("blockPicker").click()
    button("pickBlock", "note").click()
    button("commitBlock").click()
    expect(node(".view-block")).to_have_count(2)
    corner = node(".resizer").first
    corner.scroll_into_view_if_needed()
    box = corner.bounding_box()
    page.mouse.move(box["x"] + 8, box["y"] + 8)
    page.mouse.down()
    page.mouse.move(box["x"] - 440, box["y"] - 45, steps=12)
    page.mouse.up()
    sized = node(".view-block.fixed[data-kind=pairs]")
    expect(sized).to_have_count(1)
    expect(sized).not_to_have_attribute("data-span", "6")
    node("[data-kind=note] .block-trash").click()
    expect(node(".view-block")).to_have_count(1)
    button("undo").click()
    expect(node(".view-block")).to_have_count(2)
    page.reload()
    node("#viewList [data-act=view]").first.click()
    expect(node(".view-block")).to_have_count(2)
    expect(sized).to_have_count(1)
    expect(sized).not_to_have_attribute("data-span", "6")
    print(
        "PASS spread, ratio, period, resize, remove, undo and persistence", flush=True
    )

    # A current archive can still lack the last bar for a particular View symbol.
    with sqlite3.connect(folder / "us.sqlite") as db:
        db.execute(
            "DELETE FROM bars WHERE code='LUMEN' AND date=(SELECT MAX(date) FROM sessions)"
        )
    node("#quickRefresh").click()
    node(".pair-stats").wait_for()
    node("#flowStatus").click()
    expect(node(".flow-view")).to_contain_text("LUMEN.US")
    expect(node(".flow-view")).to_contain_text("Stale")
    expect(node('.flow-view [data-id="prices:LUMEN.US"]')).to_be_visible()
    expect(node(".flow-view")).not_to_contain_text("ASTER.US")
    button("close").click()
    print("PASS one stale leg identified in an otherwise current market", flush=True)

    page.set_viewport_size({"width": 390, "height": 844})
    node("#dbMobile [data-act=flows]").click()
    expect(node(".flow-list")).to_contain_text("SPY.US")
    assert page.evaluate(
        "document.querySelector('dialog').scrollWidth <= document.querySelector('dialog').clientWidth + 1"
    )
    button("close").click()
    node("#dbMobile [data-act=refreshLocal]").click()
    expect(node("#notice")).to_contain_text("No credits used")
    assert "data" not in calls
    print("PASS phone status popover, refresh and no external calls", flush=True)
    check_intraday(page)
    assert not errors, errors[:2]


def check_confirmation(page, url):
    # The server is still in practice mode. Simulate a connected UI and
    # intercept every import in the test browser. No real key is used.
    origin = url.split("/#")[0]
    requests = []

    def route(r):
        if not r.request.url.startswith(origin + "/"):
            return r.abort()
        if r.request.url.endswith("/api/init"):
            response = r.fetch()
            return r.fulfill(json={**response.json(), "example": False, "eodhd": True})
        if r.request.url.endswith("/api/data"):
            requests.append(r.request.post_data_json)
            return r.fulfill(json=[])
        return r.continue_()

    page.route("**/*", route)
    page.goto(url)
    node = page.locator
    node("#flowStatus b").wait_for()
    node("#flowStatus").click()
    news = node('.flow-list [data-id="news:CAC.PA"]')
    expect(news).to_have_text("Review · 5 credits")
    news.click()
    expect(node("#runPurchase")).to_be_visible()
    assert requests == []
    node("#modal [data-act=close]").click()
    node("#flowStatus").click()
    node("#oneClick").check()
    expect(news).to_have_text("Load now · 5 credits")
    news.click()
    expect(node("#modal")).to_contain_text("No recent headlines returned")
    assert requests == [
        dict(
            action="news", target="CAC.PA", units=5, key="", confirmed=True, cache=True
        )
    ]
    page.reload()
    node("#flowStatus b").wait_for()
    node("#flowStatus").click()
    expect(node("#oneClick")).not_to_be_checked()
    assert len(requests) == 1
    print("PASS optional single-click confirmation with a mock feed", flush=True)


def check_live(page, url):
    # Intercept the data stream in the browser. The practice server also
    # disallows live requests even if the UI marks a key as present.
    page.set_default_timeout(10000)
    origin = url.split("/#")[0]

    def isolate(r):
        if not r.request.url.startswith(origin + "/"):
            return r.abort()
        if r.request.url.endswith("/api/init"):
            response = r.fetch()
            return r.fulfill(json={**response.json(), "example": False, "eodhd": True})
        if r.request.url.endswith("/api/live"):
            raise AssertionError("Unexpected network request")
        return r.continue_()

    page.route("**/*", isolate)
    page.add_init_script("""(() => {
        const real = window.fetch;
        let api;
        Object.defineProperty(window,"cwfLive",{get:()=>api,set(module){
            const bind=module.bind;
            module.bind=(node,series,symbol,opts)=>{
                window.prices=series;
                window.scale=opts.chart.timeScale();
                window.hist=opts.chart.panes()[0].getSeries().find(s=>s.seriesType()==="Histogram");
                window.saved=JSON.stringify([series.data(),window.hist.data()]);
                window.newDay=new Date(Date.parse(opts.rows.at(-1)[0])+86400000).toISOString().slice(0,10);
                return bind(node,series,symbol,opts);
            };
            api=module;
        }});
        window.subs = [];
        window.historyCalls = [];
        window.fetch = (url, opts) => {
            if(url==="/api/minute_history"){
                window.historyCalls.push(JSON.parse(opts.body));
                return new Promise(resolve=>{
                    window.respondHistory=(rows)=>{
                        const bar = {time:minuteStart-60,open:94,high:94,low:94,close:94,volume:1212};
                        resolve(new Response(JSON.stringify(rows || [bar,{...bar,time:minuteStart+120}])));
                    };
                });
            }
            if (url === "/api/live_status" && window.activeStream) {
                return Promise.resolve(Response.json({move_from:window.activeStream}));
            }
            if (url !== "/api/live") return real(url, opts);
            const req = JSON.parse(opts.body);
            window.subs.push(req);
            if (window.activeStream && window.activeStream !== req.move_from) {
                return Promise.resolve(Response.json({
                    error:"Stream in use.",move_from:window.activeStream
                },{status:409}));
            }
            const body = new ReadableStream({start(controller) {
                window.emit = (data) => {
                    const bytes = new TextEncoder().encode(JSON.stringify(data)+"\\n");
                    controller.enqueue(bytes.slice(0,4));
                    controller.enqueue(bytes.slice(4));
                };
                let ended=false;
                window.endStream=()=>{if(!ended)controller.close();ended=true;};
                opts.signal.addEventListener("abort",()=>{window.stopped=true;window.endStream()});
            }});
            return Promise.resolve(new Response(body));
        };
    })()""")
    page.goto(url + "/brief")
    node = page.locator
    expect(node("#connection")).to_have_text("EODHD key found")
    trigger = node(".live-trigger")
    trigger.click()
    expect(node("[data-start-live]")).to_be_visible()
    assert page.evaluate("window.subs") == []
    node("[data-start-live]").click()
    strip = node(".live-strip")
    expect(strip).to_contain_text("Connecting")
    assert page.evaluate("window.subs") == [
        dict(
            symbol=node(".brief-row.current").get_attribute("data-brief-stock"),
            confirmed=True,
            demo=False,
            interval="1D",
        )
    ]
    saved_quote = node(".price-head .quote").inner_text()
    page.evaluate("emit({state:'waiting'})")
    expect(strip).to_contain_text("No trades received")
    expect(node(".socket-rtt")).to_have_text("Checking socket…")
    page.evaluate("emit({state:'waiting',socket:{rttMs:165,checkedAt:Date.now()}})")
    expect(node(".socket-rtt")).to_have_text("Ping 165 ms")
    expect(node(".event-age")).to_have_count(0)
    page.evaluate("emit({state:'waiting',socket:{rttMs:165,checkedAt:Date.now()-16000}})")
    expect(node(".socket-rtt")).to_have_text("Checking socket…")
    assert page.evaluate("JSON.stringify([prices.data(),hist.data()])===saved")
    page.evaluate("""() => {
        window.tick = {state:'trade',start:Date.now()-4000,price:98,size:23,
                       t:Date.now(),volume:23,vwap:98,session:'open',
                       bar:{time:newDay,open:98,high:98,low:98,close:98,volume:23,trades:1}};
        window.minuteStart=Math.floor(Date.now()/60000)*60-120;
        tick.minutes=[{...tick.bar,time:minuteStart}];
        emit(tick)
    }""")
    expect(node("[data-scale=minute]")).to_have_attribute("aria-pressed", "true")
    expect(node(".minute-layer")).to_be_visible()
    expect(node(".minute-values")).to_contain_text("C 98.00")
    expect(node(".minute-values")).to_contain_text("Vol 23")
    expect(node(".minute-caption")).to_contain_text("Last trade predates connection")
    expect(node(".minute-recent")).to_be_visible()
    expect(node("#reading")).to_be_hidden()
    assert page.evaluate("window.historyCalls.length===0")
    node(".minute-plot").click(button="right", position={"x": 120, "y": 50})
    expect(node(".alert-at")).to_have_count(0)
    page.mouse.move(2, 2)
    expect(strip).to_contain_text("1 trade · Waiting for next")
    expect(node("#reading")).to_contain_text("Partial")
    expect(node(".price-head .quote")).to_have_text("98.00")
    page.wait_for_function("""() => {
        const x=scale.timeToCoordinate(newDay);
        return x!==null && x>0 && x<scale.width()-40;
    }""")
    assert page.evaluate("""() => {
        const [p,h]=JSON.parse(saved);
        return prices.data().length===p.length+1 && hist.data().length===h.length+1 &&
            hist.data().at(-1).value===23 && prices.data().at(-1).close===98;
    }""")
    page.evaluate("""() => {
        tick={...tick,price:95,volume:100,vwap:96.5,
              bar:{time:newDay,open:98,high:102,low:91,close:95,volume:100,trades:4}};
        tick.minutes=[{...tick.bar,time:minuteStart}];
        emit(tick); emit(tick);
    }""")
    expect(strip).to_contain_text("VWAP 96.50")
    expect(strip).to_contain_text("4 trades")
    expect(strip).to_contain_text("Vol 100")
    expect(node("#reading")).to_contain_text("H 102.00")
    expect(node("#reading")).to_contain_text("L 91.00")
    expect(node(".price-head .quote")).to_have_text("95.00")
    assert page.evaluate("""() => {
        const last=prices.data().at(-1);
        return prices.data().length===JSON.parse(saved)[0].length+1 &&
             last.open===98 && last.high===102 && last.low===91 && last.close===95 &&
             hist.data().at(-1).value===100;
    }""")
    expect(node(".minute-values")).to_contain_text("H 102.00")
    expect(node(".minute-values")).to_contain_text("L 91.00")
    expect(node(".minute-values")).to_contain_text("Vol 100")
    node("[data-scale=base]").click()
    expect(node("#reading")).to_be_visible()
    expect(node(".minute-layer")).to_be_hidden()
    node("[data-scale=minute]").click()
    expect(node(".minute-values")).to_contain_text("Vol 100")
    assert page.evaluate("window.subs.length===1 && window.historyCalls.length===0")
    page.evaluate("""() => {
        const bar={time:minuteStart+120,open:97,high:97,low:97,close:97,volume:2,trades:1};
        tick={...tick,price:97,volume:102,size:2,bar:{...tick.bar,close:97,volume:102,trades:5},
              minutes:[...tick.minutes,bar]};
        emit(tick);
    }""")
    expect(node(".minute-caption")).to_contain_text("2 observed minutes")
    expect(node(".minute-values")).to_contain_text("C 97.00")
    expect(node(".minute-values")).to_contain_text("Vol 2")
    expect(strip).to_contain_text("Vol 102")
    # Let the price cross 60 seconds with no new chart frame.
    page.evaluate("emit({...tick,t:Date.now()-59250,socket:{checkedAt:Date.now(),rttMs:91}})")
    expect(strip).to_contain_text("Last trade")
    expect(node(".event-age")).to_contain_text("1m")
    expect(node(".socket-rtt")).to_have_text("Ping 91 ms")
    expect(node(".switch-feed")).to_be_visible()
    expect(node("#reading")).to_contain_text("Partial")
    page.evaluate("emit({state:'reconnecting'})")
    expect(strip).to_contain_text("will restart")
    expect(node(".event-age")).to_have_count(0)
    expect(node(".socket-rtt")).to_have_count(0)
    expect(node(".price-head .quote")).to_have_text(saved_quote)
    assert page.evaluate("JSON.stringify([prices.data(),hist.data()])===saved")
    page.evaluate("emit({...tick,t:Date.now()})")
    expect(strip).to_contain_text("5 trades")
    trigger.click()
    expect(strip).to_be_hidden()
    assert page.evaluate("window.stopped")
    assert page.evaluate("JSON.stringify([prices.data(),hist.data()])===saved")
    print(
        "PASS single trade, candle OHLC, volume, heartbeat and exact restore",
        flush=True,
    )
    expect(node(".minute-layer")).to_have_count(0)
    trigger.click()
    node("[data-minute-history]").check()
    node("[data-start-live]").click()
    page.evaluate("emit({state:'waiting'});emit(tick);emit(tick)")
    page.wait_for_function("window.historyCalls.length===1")
    page.evaluate("window.respondHistory()")
    expect(node(".minute-caption")).to_contain_text("1 recent bar")
    expect(node(".minute-caption")).to_contain_text("2 observed minutes")
    expect(node(".minute-values")).to_contain_text("C 97.00")
    expect(strip).to_contain_text("Vol 102")
    assert page.evaluate(
        "window.historyCalls.length===1 && historyCalls[0].interval==='1m' && historyCalls[0].confirmed"
    )
    trigger.click()
    print(
        "PASS 1m updates, quiet minute, switching, opt-in and delayed history overlap",
        flush=True,
    )
    # The stream moves only after confirmation, and only from the observed
    # owner. An intervening switch requires a separate click.
    before = len(page.evaluate("window.subs"))
    page.evaluate("window.activeStream='owner1'")
    trigger.click()
    expect(node(".live-transfer")).to_contain_text("Another CWF window")
    expect(node("[data-start-live]")).to_have_text("Move live here")
    node('dialog [data-act="close"]').click()
    assert len(page.evaluate("window.subs")) == before
    trigger.click()
    expect(node("[data-start-live]")).to_have_text("Move live here")
    page.evaluate("window.activeStream='owner2'")
    node("[data-start-live]").click()
    expect(node(".live-retry")).to_have_text("Move live here")
    expect(node(".minute-layer")).to_have_count(0)
    assert page.evaluate("window.subs.at(-1).move_from") == "owner1"
    assert page.evaluate("window.historyCalls.length") == 1
    node(".live-retry").click()
    expect(trigger).to_have_text("Stop live")
    assert page.evaluate("window.subs.at(-1).move_from") == "owner2"
    page.evaluate("emit(tick)")
    expect(node(".minute-values")).to_contain_text("C 97.00")
    page.evaluate("emit({state:'moved'}); window.endStream()")
    expect(strip).to_contain_text("Live moved")
    expect(trigger).to_have_text("Live")
    expect(node(".minute-layer")).to_have_count(0)
    expect(node(".price-head .quote")).to_have_text(saved_quote)
    assert page.evaluate("JSON.stringify([prices.data(),hist.data()])===saved")
    page.evaluate("window.activeStream=null")
    print("PASS confirmed transfer, stale dialog and chart restore", flush=True)
    # A quiet feed may replay only its last print, from a closed minute.
    # An explicit history load can fill in the range without counting it twice.
    trigger.click()
    node("[data-start-live]").click()
    page.evaluate("""() => {
        const received = Date.now();
        window.priorTime = Math.floor(received/60000)*60-900;
        window.prior={state:'reference',t:received-900000,received,value:98,samples:1};
        emit(prior);emit(prior)
    }""")
    expect(node(".minute-idle")).to_contain_text("already 15m 00s old")
    expect(node(".event-age")).to_contain_text("15m")
    page.evaluate("emit({...prior,socket:{checkedAt:Date.now(),rttMs:180}})")
    expect(node(".socket-rtt")).to_have_text("Ping 180 ms")
    assert node(".event-age").get_attribute("data-price-time") == str(page.evaluate("prior.t"))
    expect(node(".event-age")).to_contain_text("15m")
    expect(strip).to_have_class("live-strip quiet")
    expect(strip).to_contain_text("Last trade 98.00")
    expect(node(".switch-feed")).to_contain_text("Switch to midpoint")
    expect(node(".minute-values")).to_have_attribute("data-time", "")
    expect(node(".price-head .quote")).to_have_text(saved_quote)
    assert page.evaluate("JSON.stringify([prices.data(),hist.data()])===saved")
    expect(node(".minute-recent")).to_contain_text("1 EODHD request")
    assert page.evaluate("window.historyCalls.length") == 1
    stream_count = len(page.evaluate("window.subs"))
    node(".minute-recent").click()
    page.mouse.move(2, 2)
    expect(node(".minute-recent")).to_be_hidden()
    page.evaluate("""() => {
        emit(prior);
        respondHistory([{time:priorTime,open:96,high:101,low:95,close:98,volume:1600}])
    }""")
    expect(node(".minute-caption")).to_contain_text("1 recent bar")
    expect(node(".minute-values")).to_contain_text("H 101.00")
    expect(node(".minute-values")).to_contain_text("Vol 1,600")
    expect(strip).not_to_contain_text("Vol")
    expect(strip).not_to_contain_text("VWAP")
    expect(node(".minute-idle")).to_be_hidden()
    assert page.evaluate("window.historyCalls.length") == 2
    assert len(page.evaluate("window.subs")) == stream_count
    page.evaluate("emit({...tick,t:Date.now(),received:Date.now(),socket:{unverified:true}})")
    expect(node(".socket-rtt")).to_have_text("Ping unconfirmed")
    expect(node(".event-age")).to_contain_text("ago")
    expect(strip).to_have_class("live-strip")
    print("PASS independent price age, ping, loss of confirmation and reconnect", flush=True)
    expect(strip).to_contain_text("Vol 102")
    expect(node(".minute-values")).to_contain_text("C 97.00")
    expect(node(".switch-feed")).to_have_count(0)
    trigger.click()
    print("PASS quiet feed history on demand without restarting or double counting", flush=True)
    trigger.click()
    node("[data-start-live]").click()
    page.evaluate("window.stopped=false;emit(prior)")
    node(".switch-feed").click()
    expect(strip).to_contain_text("Connecting")
    assert page.evaluate("window.stopped && window.subs.at(-1).midpoint")
    page.evaluate("emit({...prior,samples:2})")
    expect(node(".minute-idle")).to_contain_text("2 older updates")
    expect(strip).to_contain_text("Last midpoint 98.00")
    expect(node(".switch-feed")).to_contain_text("Switch to trades")
    node(".switch-feed").click()
    expect(strip).to_contain_text("Connecting")
    assert page.evaluate("!window.subs.at(-1).midpoint && window.historyCalls.length===2")
    trigger.click()
    print("PASS old snapshot, age, fresh start and explicit feed switch", flush=True)
    # Quote candles stay independent of trades and history, even if a
    # subscriber previously selected the optional trade history checkbox.
    trigger.click()
    node("[data-minute-history]").check()
    node('[data-basis="midpoint"]').click()
    expect(node("[data-minute-history]")).to_be_hidden()
    node("[data-start-live]").click()
    expect(trigger).to_have_text("Stop live")
    assert page.evaluate("window.subs.at(-1).midpoint === true")
    page.evaluate("emit({state:'waiting'})")
    expect(strip).to_contain_text("Waiting for bid and ask")
    expect(node(".minute-recent")).to_be_hidden()
    page.evaluate("""() => {
        const t=Date.now();
        window.quote={state:'quote',t,socket:{rttMs:172,checkedAt:t},bid:100,ask:100.02,bidSize:8,askSize:9,
            updates:1,mid:100.01,minutes:[{time:Math.floor(t/60000)*60,
            open:100.01,high:100.01,low:100.01,close:100.01,updates:1}]};
        emit(quote);
    }""")
    expect(node(".minute-caption")).to_contain_text("Indicative midpoint")
    expect(node(".midpoint-label")).to_have_text("Mid 100.01")
    expect(strip).to_contain_text("Bid 100.00 × 8")
    expect(strip).to_contain_text("Ask 100.02 × 9")
    expect(strip).to_contain_text("Spread 0.02")
    expect(node(".socket-rtt")).to_have_text("Ping 172 ms")
    expect(node(".event-age")).to_contain_text("ago")
    page.evaluate("""() => {
        Object.assign(quote,{t:quote.t+10,bid:100.03,ask:100.04,mid:100.035,updates:5});
        Object.assign(quote.minutes[0],{high:100.05,low:99.98,close:100.035,updates:5});
        emit(quote);emit(quote);
    }""")
    expect(node(".minute-values")).to_contain_text("H 100.05")
    expect(node(".minute-values")).to_contain_text("L 99.98")
    expect(node(".minute-values")).to_contain_text("C 100.035")
    expect(node(".minute-values")).to_contain_text("Quotes 5")
    expect(node(".minute-values")).not_to_contain_text("Vol")
    expect(strip).not_to_contain_text("VWAP")
    assert page.evaluate("window.historyCalls.length===2")
    assert page.evaluate("JSON.stringify([prices.data(),hist.data()])===saved")
    node("[data-scale=base]").click()
    expect(node(".midpoint-label")).to_be_hidden()
    expect(node(".price-head .quote")).to_have_text(saved_quote)
    node("[data-scale=minute]").click()
    page.evaluate("emit({...quote,t:Date.now()-96000})")
    expect(node(".midpoint-label")).to_contain_text("Last mid")
    page.evaluate("emit({state:'reconnecting'})")
    expect(strip).to_contain_text("Midpoint candles will restart")
    expect(node(".minute-values")).to_contain_text("Waiting for bid and ask")
    trigger.click()
    expect(node(".midpoint-label")).to_have_count(0)
    expect(node(".price-head .quote")).to_have_text(saved_quote)
    assert page.evaluate("JSON.stringify([prices.data(),hist.data()])===saved")
    print("PASS midpoint candle, spread, no trade history, stale quote and restore", flush=True)
    trigger.click()
    node("[data-start-live]").click()
    page.evaluate("window.stopped=false;emit({state:'denied'})")
    expect(strip).to_contain_text("denied")
    node(".row-read").nth(1).click()
    page.wait_for_function("window.stopped")
    expect(node(".live-strip")).to_be_hidden()
    print(
        "PASS opt-in, partial messages, stale trades, refusal and disconnect on change",
        flush=True,
    )


def main(exe):
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("SLMAR_QUANT_", "EODHD_", "CWF_", "OPENROUTER_"))
        }
        fixture(folder, exe, env)
        env.update(CWF_NO_MODEL="1", CWF_EXAMPLE="1")
        proc = subprocess.Popen(
            [exe, "--no-browser", "--port", "0"],
            env=env,
            text=True,
            stdout=subprocess.PIPE,
        )
        try:
            proc.stdout.readline()
            url = proc.stdout.readline().strip()
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                exercise(page, folder, url)
                check_confirmation(browser.new_page(), url)
                check_live(browser.new_page(), url)
                browser.close()
        finally:
            proc.terminate()
            proc.wait()


if __name__ == "__main__":
    main(str(Path(sys.argv[1]).resolve()))
