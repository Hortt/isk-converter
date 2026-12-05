#!/usr/bin/env python3
"""Scrapes PLEX pack prices from the official EVE Online Store and writes prices.json.

Standard library only. Runs on a schedule in GitHub Actions.
If parsing fails (the store changed its markup) it exits with code 1,
leaving the previous prices.json untouched.
"""
import datetime
import json
import pathlib
import re
import sys
import urllib.request

STORE_URL = "https://store.eveonline.com/en"
OUT = pathlib.Path(__file__).resolve().parent.parent / "prices.json"

# Sane range for the USD price of 1 PLEX — used to tell $18.75 from $1875
# when the cents are glued to the dollars in the markup.
PER_PLEX_MIN, PER_PLEX_MAX = 0.01, 0.06


def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def to_text(fragment):
    # <sup>50</sup> after the dollars = cents
    fragment = re.sub(r"<sup[^>]*>\s*(\d{1,2})\s*</sup>", r".\1", fragment, flags=re.I)
    fragment = re.sub(r"<[^>]+>", " ", fragment)
    return re.sub(r"\s+", " ", fragment)


def fix_price(raw, plex):
    """'487.50' -> 487.5; '4875' for 1500 PLEX -> 48.75; '315' for 12000 -> 315."""
    raw = raw.replace(",", "")
    if "." in raw:
        return float(raw)
    n = int(raw)
    cands = [float(n)] + ([n / 100] if n >= 100 else [])
    ok = [c for c in cands if PER_PLEX_MIN <= c / plex <= PER_PLEX_MAX]
    return ok[0] if ok else None


PRICE_RE = re.compile(r"\$\s*(\d[\d,]*(?:\.\d{1,2})?)")


def pick_prices(text, plex):
    vals = [fix_price(m, plex) for m in PRICE_RE.findall(text)]
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    price = vals[0]
    old = next((v for v in vals[1:] if v > price), None)
    return price, old


def parse_anchors(page):
    packs = {}
    a_re = re.compile(
        r'<a\b[^>]*?href="([^"]*?/product/([^"/]*plex[^"/]*)/[^"]*)"[^>]*>(.*?)</a>',
        re.S | re.I)
    for href, slug, inner in a_re.findall(page):
        m = re.match(r"^(\d+(?:-\d{3})*)-plex(?:-|$)", slug)
        if not m:
            continue
        plex = int(m.group(1).replace("-", ""))
        got = pick_prices(to_text(inner), plex)
        if not got:
            continue
        price, old = got
        url = href if href.startswith("http") else "https://store.eveonline.com" + href
        packs.setdefault(plex, {"plex": plex, "price": price, "old_price": old, "url": url})
    return packs


def parse_text_fallback(page):
    packs = {}
    text = to_text(page)
    for m in re.finditer(r"(\d[\d,]{2,6})\s*PLEX\b(.{0,140}?)(\$\s*\d[\d,]*(?:\.\d{1,2})?(?:\s*\$\s*\d[\d,]*(?:\.\d{1,2})?)?)", text):
        plex = int(m.group(1).replace(",", ""))
        got = pick_prices(m.group(3), plex)
        if got and plex not in packs:
            packs[plex] = {"plex": plex, "price": got[0], "old_price": got[1], "url": STORE_URL}
    return packs


def main():
    page = fetch(STORE_URL)
    packs = parse_anchors(page)
    if len(packs) < 3:
        packs = parse_text_fallback(page)
    if len(packs) < 3:
        print("Could not parse PLEX packs (found: %d)" % len(packs), file=sys.stderr)
        sys.exit(1)

    result = sorted(packs.values(), key=lambda p: p["plex"])
    for p in result:
        p["price"] = round(p["price"], 2)
        if p["old_price"] is not None:
            p["old_price"] = round(p["old_price"], 2)

    # sanity check: price per PLEX must be plausible
    for p in result:
        pp = p["price"] / p["plex"]
        if not (PER_PLEX_MIN <= pp <= PER_PLEX_MAX):
            print("Suspicious price: %r" % p, file=sys.stderr)
            sys.exit(1)

    new = {"currency": "USD", "source": STORE_URL, "packs": result}

    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
            if old.get("packs") == new["packs"]:
                print("Prices unchanged")
                return
        except Exception:
            pass

    new["updated"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Packs written:", len(result))


if __name__ == "__main__":
    main()
