"""Fetch today's and tomorrow's Tibber prices and write site/prices.json.

Only prices are written out: no address, home id or consumption data,
because the resulting page is public.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

URL = "https://api.tibber.com/v1-beta/gql"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site", "prices.json")
FIELDS = "total energy tax startsAt level"


def query(resolution):
    arg = f"(resolution: {resolution})" if resolution else ""
    return (
        "{ viewer { homes { currentSubscription { status priceInfo%s {"
        " today { %s } tomorrow { %s } } } } } }" % (arg, FIELDS, FIELDS)
    )


def gql(token, q):
    req = urllib.request.Request(
        URL,
        data=json.dumps({"query": q}).encode(),
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "tibber-prices-page/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.load(r)
    if body.get("errors"):
        raise RuntimeError("; ".join(e.get("message", "?") for e in body["errors"]))
    return body["data"]


def main():
    token = os.environ.get("TIBBER_TOKEN", "").strip()
    if not token:
        sys.exit("TIBBER_TOKEN is not set (add it under Settings > Secrets and variables > Actions).")

    data, resolution = None, None
    for res in ("QUARTER_HOURLY", None):  # fall back if the API rejects the argument
        try:
            data, resolution = gql(token, query(res)), res or "HOURLY"
            break
        except (RuntimeError, urllib.error.HTTPError) as e:
            print(f"Query with resolution={res} failed: {e}", file=sys.stderr)
    if data is None:
        sys.exit("Could not fetch prices from Tibber.")

    info = None
    for home in data["viewer"]["homes"]:
        sub = home.get("currentSubscription") or {}
        if sub.get("priceInfo") and sub["priceInfo"].get("today"):
            info = sub["priceInfo"]
            break
    if info is None:
        sys.exit("No home with an active subscription and price data was found.")

    slots = []
    for day in ("today", "tomorrow"):
        for p in info.get(day) or []:
            slots.append({
                "t": p["startsAt"],
                "p": round(p["total"], 5),
                "e": round(p["energy"], 5),
                "x": round(p["tax"], 5),
                "l": p.get("level"),
            })
    slots.sort(key=lambda s: s["t"])

    old = None
    if os.path.exists(OUT):
        try:
            with open(OUT, encoding="utf-8") as f:
                old = json.load(f)
        except ValueError:
            old = None
    if old and old.get("prices") == slots:
        print("Prices unchanged.")
    else:
        write_prices(slots, resolution)

    try:
        update_history(token)
    except Exception as e:  # history is a bonus: never break the daily prices
        print(f"History update failed: {e}", file=sys.stderr)


def write_prices(slots, resolution):
    out = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "resolution": resolution,
        "currency": "EUR",
        "prices": slots,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"Wrote {len(slots)} slots ({resolution}).")


HIST = os.path.join(os.path.dirname(OUT), "history.json")
RANGE_Q = (
    "{ viewer { homes { currentSubscription { priceInfo {"
    " range(resolution: HOURLY, last: %d%s) {"
    " pageInfo { hasPreviousPage startCursor } nodes { startsAt total } } } } } } }"
)


def ams_today():
    # Amsterdam is UTC+1 in winter, UTC+2 in summer; a 2-hour shift is close enough for "which day"
    return (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%d")


def update_history(token, days=1100, page=744):
    """Keep monthly statistics of hourly prices in site/history.json.

    Months already stored are kept, so the history grows even if Tibber
    only returns part of the past year.
    """
    old = {}
    if os.path.exists(HIST):
        try:
            with open(HIST, encoding="utf-8") as f:
                old = json.load(f)
        except ValueError:
            old = {}
    if old.get("fetched") == ams_today():
        print("History already updated today.")
        return

    nodes, cursor = [], None
    while len(nodes) < days * 24:
        before = f', before: "{cursor}"' if cursor else ""
        data = gql(token, RANGE_Q % (page, before))
        rng = None
        for home in data["viewer"]["homes"]:
            pi = ((home.get("currentSubscription") or {}).get("priceInfo") or {})
            if pi.get("range") and pi["range"].get("nodes"):
                rng = pi["range"]
                break
        if not rng:
            break
        nodes = rng["nodes"] + nodes
        if not rng["pageInfo"].get("hasPreviousPage"):
            break
        cursor = rng["pageInfo"]["startCursor"]
    print(f"History: {len(nodes)} hourly prices from Tibber.")

    by_month = {}
    for n in nodes:
        if n.get("total") is None:
            continue
        by_month.setdefault(n["startsAt"][:7], []).append(n["total"])

    months = {m["m"]: m for m in old.get("months", [])}
    current = ams_today()[:7]
    for m, v in by_month.items():
        v.sort()
        if len(v) < 24 * 7 and m != current and m in months:
            continue  # keep a fuller month we stored earlier
        months[m] = {
            "m": m,
            "avg": round(sum(v) / len(v), 5),
            "min": round(v[0], 5),
            "max": round(v[-1], 5),
            "p10": round(v[int(0.1 * (len(v) - 1))], 5),
            "p90": round(v[int(0.9 * (len(v) - 1))], 5),
            "n": len(v),
        }
    by_day = {}
    for n in nodes:
        if n.get("total") is not None:
            by_day.setdefault(n["startsAt"][:10], []).append(n["total"])
    today = ams_today()
    recent = [d for d in sorted(by_day) if d < today and len(by_day[d]) >= 23][-30:]
    day_stats = [{
        "d": d,
        "avg": round(sum(by_day[d]) / len(by_day[d]), 5),
        "min": round(min(by_day[d]), 5),
        "max": round(max(by_day[d]), 5),
    } for d in recent]

    out = {"fetched": ams_today(), "unit": "EUR/kWh, hourly all-in prices",
           "months": sorted(months.values(), key=lambda x: x["m"]),
           "days": day_stats}
    with open(HIST, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"Wrote history for {len(out['months'])} months.")


if __name__ == "__main__":
    main()
