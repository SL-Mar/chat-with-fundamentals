"""Public observations only. Keep dates, source fingerprints and compact extracts."""

import csv, io, re, json, hashlib, math, os
from datetime import datetime, date, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.request import urlopen, Request, ProxyHandler, build_opener
from urllib.parse import quote
from .markets import LocalOnlyRedirect
from urllib.error import HTTPError
from xml.etree import ElementTree

DAY = timedelta(days=1)
EIA = {
    "Diesel": ("EER_EPD2DXL0_PF4_RGC_DPG.D", "$/GAL"),
    "Brent": ("RBRTE.D", "$/BBL"),
    "Exports": ("WDIEXUS2.W", "MBBL/D"),
}
URL = {
    **{
        k: "https://api.eia.gov/v2/seriesid/PET."
        + spec[0]
        + "?api_key=DEMO_KEY&length=80"
        for k, spec in EIA.items()
    },
    "WTI": "https://eodhd.com/api/commodities/historical/WTI?api_token=demo&interval=daily&fmt=json",
    "PortWatch": "https://hub.arcgis.com/api/download/v1/items/3da2b9ca97684916b75c4013f95d18ab/csv?redirect=true&layers=0",
    "GDELT": "https://api.gdeltproject.org/api/v2/doc/doc?query=%28%22product%20tanker%22%20OR%20%22Red%20Sea%22%20OR%20%22Strait%20of%20Hormuz%22%29%20sourcelang%3Aenglish&mode=artlist&format=json&timespan=24h&maxrecords=30&sort=datedesc",
    "Headlines": "https://news.google.com/rss/search?q=%28%22product+tanker%22+OR+%22diesel+exports%22+OR+%22Red+Sea%22+OR+%22Strait+of+Hormuz%22%29+shipping+when:3d&hl=en-US&gl=US&ceid=US:en",
    "gCaptain": "https://gcaptain.com/feed/",
    "Shipping": "https://www.hellenicshippingnews.com/category/shipping-news/international-shipping-news/feed/",
}
NEWS = ["GDELT", "Headlines", "Shipping", "gCaptain"]
LANES = [
    "Gibraltar Strait",
    "Dover Strait",
    "Suez Canal",
    "Bab el-Mandeb Strait",
    "Cape of Good Hope",
    "Strait of Hormuz",
]
LAG = {"Diesel": 11, "Brent": 11, "WTI": 11, "Exports": 17, "PortWatch": 16}


def utc():
    return datetime.now(timezone.utc).replace(microsecond=0)


def stamp():
    return utc().isoformat()


def download(k):
    cap = 22000000 if k == "PortWatch" else 2400000
    if k in EIA:
        key = os.environ.get("EIA_API_KEY", "").strip()
        address = URL[k]
        if key:
            address = address.replace("DEMO_KEY", quote(key, safe=""))
            response = build_opener(ProxyHandler({}), LocalOnlyRedirect()).open(
                address, timeout=24
            )
        else:
            response = urlopen(address, timeout=24)
    else:
        response = urlopen(
            Request(URL[k], headers={"User-Agent": "SLMar-Quant/0.1"}), timeout=24
        )
    with response as r:
        data = r.read(cap + 1)
        if len(data) > cap:
            raise ValueError("oversize")
        return data


def eia(raw, k):
    expected, unit = EIA[k]
    out = {}
    for row in json.loads(raw)["response"]["data"]:
        if row["series"] != expected.split(".")[0] or row["units"] != unit:
            raise ValueError("Unexpected EIA series or unit")
        if row["value"] is None:
            continue
        d = date.fromisoformat(row["period"]).isoformat()
        if d in out:
            raise ValueError("Duplicate EIA observation")
        out[d] = float(row["value"])
    return out


def parse(k, raw, now):
    if k in NEWS:
        raw = raw.decode("utf-8-sig")
        if "<!DOCTYPE" in raw.upper() or "<!ENTITY" in raw.upper():
            raise ValueError("DTD unsupported")
        if k == "GDELT":
            rows = [
                (
                    datetime.strptime(x["seendate"], "%Y%m%dT%H%M%SZ").replace(
                        tzinfo=timezone.utc
                    ),
                    x["title"],
                    x["url"],
                    x["domain"],
                )
                for x in json.loads(raw)["articles"]
            ]
        else:
            rows = [
                (
                    parsedate_to_datetime(i.findtext("pubDate")),
                    i.findtext("title", ""),
                    i.findtext("link", ""),
                    i.findtext("source")
                    or ("gCaptain" if k == "gCaptain" else "Hellenic Shipping News"),
                )
                for i in ElementTree.fromstring(raw).findall(".//item")
                if i.findtext("pubDate")
            ]
        out = []
        for dt, title, link, pub in sorted(rows, reverse=True):
            if not (now - 3 * DAY <= dt <= now and link.startswith("https://")):
                continue
            if re.search(
                r"tanker|diesel|distillate|red sea|refiner|suez|hormuz|bab.el.mandeb|oil product|gulf coast",
                title,
                re.I,
            ):
                out.append(
                    dict(
                        date=dt.astimezone(timezone.utc).isoformat(),
                        title=" ".join(title.split())[:220],
                        url=link[:2000],
                        publisher=pub[:75],
                    )
                )
        return out[:10]
    if k == "PortWatch":
        series = {lane: {} for lane in LANES}
        for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
            lane = row["portname"]
            if lane not in series:
                continue
            d = row["date"].replace("/", "-")[:10]
            if (
                d < (now.date() - 110 * DAY).isoformat()
                or not row["n_tanker"].isdigit()
            ):
                continue
            if d in series[lane]:
                raise ValueError("Duplicate transit")
            series[lane][d] = int(row["n_tanker"])
    elif k == "WTI":
        a = json.loads(raw)
        if "West Texas" not in a["meta"]["name"] or a["meta"]["interval"] != "daily":
            raise ValueError("Wrong contract")
        series = {
            k: {
                i["date"]: float(i["value"])
                for i in a["data"][:95]
                if i["value"] is not None
            }
        }
    else:
        series = {k: eia(raw, k)}
    for label, values in series.items():
        valid = {
            d: v
            for d, v in sorted(values.items())
            if date.fromisoformat(d) <= now.date() and math.isfinite(v) and v >= 0
        }
        if len(valid) < 6:
            raise ValueError("Insufficient history")
        series[label] = dict(list(valid.items())[-85:])
    return series


def collect(k):
    try:
        raw = download(k)
        obs = parse(k, raw, utc())
        latest = (
            max((s["date"][:10] for s in obs), default=None)
            if k in NEWS
            else min(max(series) for series in obs.values())
        )
        state = (
            "current"
            if k in NEWS or (utc().date() - date.fromisoformat(latest)).days <= LAG[k]
            else "stale"
        )
        return dict(
            status=state,
            at=stamp(),
            last=latest,
            data=obs,
            sha256=hashlib.sha256(raw).hexdigest(),
        )
    except Exception as e:
        msg = "HTTP " + str(e.code) if isinstance(e, HTTPError) else type(e).__name__
        return dict(status="failed", at=stamp(), last=None, error=msg)
