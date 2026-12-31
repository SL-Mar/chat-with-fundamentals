"""Exercise price preview, isolated snapshots and desktop data on a temporary synthetic profile."""

import datetime as dt
import gzip
import http.client
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit


def create_store(home):
    store = home / "views.sqlite"
    with sqlite3.connect(store) as db:
        db.executescript("""
        CREATE TABLE sets(id TEXT PRIMARY KEY,name TEXT,area TEXT,size INTEGER,years INTEGER,ordering TEXT,formed TEXT);
        INSERT INTO sets VALUES('us','US 1000','us',1000,10,'liquidity','2026-03-16'),
                               ('fr','FR 600','fr',600,10,'liquidity','2026-03-16');
        CREATE TABLE members(universe TEXT,symbol TEXT,position INTEGER,sector TEXT,PRIMARY KEY(universe,symbol));
        INSERT INTO members VALUES('us','TEST.US',0,'Test'),('fr','DEMO.PA',0,'Test');
        CREATE TABLE series_data(symbol TEXT,kind TEXT,start TEXT,finish TEXT,requested TEXT,checked TEXT,n INTEGER,tail TEXT,data BLOB,PRIMARY KEY(symbol,kind));
        CREATE TABLE cache(source TEXT,symbol TEXT,asof TEXT,body TEXT,PRIMARY KEY(source,symbol));
        """)
    return store


def check(exe, home):
    env = dict(PATH=os.defpath, HOME=str(home), CWF_HOME=str(home),
               SLMAR_QUANT_HOME=str(home), CWF_NO_PUBLIC_QUOTES="1",
               CWF_NO_MODEL="1", CWF_NO_QUOTES="1")
    store = create_store(home)
    rates = home / "rates.sqlite"
    with sqlite3.connect(rates) as db:
        db.executescript("""
        CREATE TABLE series(name TEXT,date TEXT,value REAL);
        INSERT INTO series VALUES ('US3M.GBOND','2026-03-16',4.22), ('US2Y.GBOND','2026-03-16',3.81),
            ('US10Y.GBOND','2026-03-16',4.13), ('US30Y.GBOND','2099-01-05',9.90);
        """)
    (home / "markets.json").write_text(json.dumps({"us": str(rates)}))

    def archive(*args, expected=True, payload=None):
        proc = subprocess.run([exe, "--price-archive", *args], env=env, cwd=home,
                              input=json.dumps(payload), text=True, capture_output=True, timeout=10)
        assert (proc.returncode == 0) == expected, proc.stderr[:120]
        return json.loads(proc.stdout) if expected else proc.stderr

    quote = archive("preview", "both")
    assert quote["units"] == 12 and quote["requests"] == 4
    us = quote["markets"][1]
    day = dt.date.fromisoformat(us["target"])
    rows = []
    date = day
    while len(rows) < 85:
        if date.weekday() < 5:
            rows.insert(0, [date.isoformat(), 12, 100, 12, 11, 13, 10])
        date -= dt.timedelta(days=1)
    with sqlite3.connect(store) as db:
        db.execute("INSERT INTO series_data VALUES(?,?,?,?,?,?,?,?,?)",
                   ("TEST.US", "D", rows[0][0], rows[-1][0], rows[0][0], day.isoformat()+"-22",
                    len(rows), json.dumps(rows[-23:]), gzip.compress(json.dumps(rows).encode())))
    # The quote is stale and the profile has no provider credentials.
    assert "Review a new estimate" in archive("confirm", "both", expected=False, payload=quote)
    fresh = archive("preview", "both")
    assert fresh["units"] == 11 and fresh["quote"] != quote["quote"]
    out = home / "private.sqlite"
    frozen = archive("freeze", "us", str(out))
    assert frozen["series"] == frozen["members"] == 1
    archive("freeze", "us", str(out), expected=False)
    with sqlite3.connect(out) as db:
        assert {k for (k,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} == {
            "members", "series_data", "manifest"}
        assert db.execute("SELECT content_sha256 FROM manifest").fetchone()[0] == frozen["contentSha256"]
    app = subprocess.Popen([exe,"--desktop","--port","0","--no-browser"], env=env, cwd=home,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        app.stdout.readline()
        url = urlsplit(app.stdout.readline().strip())
        assert url.hostname == "127.0.0.1" and url.fragment

        def post(op, data, code=200):
            conn = http.client.HTTPConnection(url.hostname, url.port, timeout=10)
            try:
                conn.request("POST", "/api/" + op, json.dumps(data), {
                    "Origin":"http://" + url.netloc, "X-CWF-Session":url.fragment,
                    "Content-Type":"application/json"})
                result=conn.getresponse()
                answer=json.loads(result.read())
                assert result.status == code, (op,result.status,answer.get("error"))
                return answer
            finally:
                conn.close()

        assert post("universes", {"action":"pricePreview","id":"both"}) == fresh
        post("universes", {"action":"priceStart","id":"both","plan":fresh}, 400)
        request = {"action":"stationBars","id":"us"}
        history = post("universes", dict(request, symbol="TEST.US"))
        assert history["dailyCurrent"] and not history["hourlyCurrent"] and len(history["daily"]) == 85
        simulation = dict(action="researchScenarios", id="us", symbol="TEST.US")
        study = post("universes", simulation)
        assert study["current"] and study["date"] == day.isoformat() and study["adjusted"]
        assert study["spot"] == 12 and study["periods"] == 84 and study["paths"] == 10_000
        assert [x["days"] for x in study["horizons"]] == [5, 21, 63]
        assert all(x["unchanged"] == 10_000 for x in study["horizons"])
        post("universes", dict(simulation, symbol="DEMO.PA"), 400)
        post("universes", dict(simulation, id="fr", symbol="DEMO.PA"), 400)
        post("universes", dict(request, symbol="DEMO.PA"), 400)
        daily = post("universes", dict(request, interval="1D"))
        assert len(daily["rows"]["TEST.US"]) == 85 and daily["next"] is None
        hour = post("universes", dict(request, interval="1H"))
        assert hour["rows"] == {} and hour["omitted"] == ["TEST.US"]
        curve = post("station_rates", {})
        assert [x["name"] for x in curve["rates"]] == ["US 3M","US 2Y","US 10Y"]
        response = post("headline_sentiment", {"model":"qwen3:8b",
            "items":[{"title":"Example earnings","subject":"Example"}]})
        assert response == {"labels":["Unrated"],"engine":"unavailable"}
        post("quit",{"confirmed":True})
        assert app.wait(timeout=10) == 0
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(timeout=10)
    print("PASS offline price CLI, stale confirmation, frozen export, desktop coverage, research Monte Carlo, scan omissions, matched rates and missing-model fallback")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(str(Path(sys.argv[1]).resolve()), Path(folder))
