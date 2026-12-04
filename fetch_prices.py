"""Fetch today's and tomorrow's Tibber prices and write site/prices.json.

Only prices are written out: no address, home id or consumption data,
because the resulting page is public.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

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
        return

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


if __name__ == "__main__":
    main()
