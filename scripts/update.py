#!/usr/bin/env python3
"""Fetch the Blue Ridge Parkway road status page from nps.gov and write data/status.json.

Standard library only. Writes the file when the NPS status changes, or every
HEARTBEAT_HOURS so the site can show the data is still being checked. Exits 1 if
the page can't be read or doesn't look right (the previous data is kept).
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.request
from html.parser import HTMLParser

URL = "https://www.nps.gov/blri/planyourvisit/roadclosures.htm"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "status.json")
HEARTBEAT_HOURS = 3
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36 parkway-closures-map")


def norm(s):
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


class Page(HTMLParser):
    """Collects table rows, headings, and list items (tagged with the heading above them)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.depth = [], 0
        self.row = self.cell = self.head = self.li = None
        self.section = ""          # heading text above the current position
        self.list_for = None       # heading whose first list we are inside
        self.used = set()          # headings whose first list has been read
        self.ldepth = 0
        self.headings, self.items, self.text = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            self.tables.append([])
        elif tag == "tr" and self.depth:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in ("br", "p", "div") and self.cell is not None:
            self.cell.append(" ")
        elif tag in ("h1", "h2", "h3", "h4"):
            self.head = []
        elif tag in ("ul", "ol"):
            self.ldepth += 1
            if self.ldepth == 1 and self.section and self.section not in self.used:
                self.list_for = self.section   # only the first list under a heading counts
        elif tag == "li":
            self.li = []

    def handle_endtag(self, tag):
        if tag == "table" and self.depth:
            self.depth -= 1
        elif tag == "tr" and self.row is not None:
            if self.depth:
                self.tables[-1].append(self.row)
            self.row = None
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(norm("".join(self.cell)))
            self.cell = None
        elif tag in ("h1", "h2", "h3", "h4") and self.head is not None:
            self.section = norm("".join(self.head))
            self.headings.append(self.section)
            self.head = None
        elif tag in ("ul", "ol") and self.ldepth:
            self.ldepth -= 1
            if self.ldepth == 0 and self.list_for:
                self.used.add(self.list_for)
                self.list_for = None
        elif tag == "li" and self.li is not None:
            if self.list_for:
                self.items.append((self.list_for, norm("".join(self.li))))
            self.li = None

    def handle_data(self, d):
        for buf in (self.cell, self.head, self.li):
            if buf is not None:
                buf.append(d)
        self.text.append(d)


def fetch():
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept": "text/html"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # network hiccup: wait and retry
            last = e
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f"couldn't load nps.gov ({last})")


def parse(src):
    p = Page()
    p.feed(src)
    rows = []
    data_tables = [t for t in p.tables if any(r and re.search(r"\d", r[0]) for r in t)]
    for ti, t in enumerate(data_tables[:2]):
        state = "VA" if ti == 0 else "NC"
        for r in t:
            if len(r) < 3 or not re.search(r"\d", r[0]):
                continue  # header row
            r = (r + ["", "", "", ""])[:4]
            rows.append({"state": state, "mp": r[0], "crossroads": r[1], "status": r[2], "note": r[3]})
    as_of = next((m.group(1) for h in p.headings
                  for m in [re.search(r"Road status as of\s*(.+?)\.?\s*$", h, re.I)] if m), "")
    full = norm(" ".join(p.text))
    m = re.search(r"Last updated:?\s*([A-Z][a-z]+ \d{1,2}, \d{4})", full)
    pick = lambda word: [t for s, t in p.items if word in s.lower() and t]
    return {
        "asOf": as_of,
        "lastUpdated": m.group(1) if m else "",
        "rows": rows,
        "facilities": pick("facility closures"),
        "trails": pick("trail and backcountry"),
    }


def check(d):
    rows = d["rows"]
    nums = [float(x) for r in rows for x in re.findall(r"\d+(?:\.\d+)?", r["mp"])]
    problems = []
    if len(rows) < 40:
        problems.append(f"only {len(rows)} table rows")
    if not {"VA", "NC"} <= {r["state"] for r in rows}:
        problems.append("missing the Virginia or North Carolina table")
    if not nums or min(nums) > 1 or max(nums) < 460:
        problems.append("mileposts don't span 0 to 469")
    if not d["asOf"]:
        problems.append("no 'Road status as of' line")
    if sum(1 for r in rows if r["status"]) < len(rows) * 0.9:
        problems.append("status column mostly empty")
    return problems


def changes(old, new):
    key = lambda r: re.sub(r"\s", "", r["mp"]) + "|" + r["crossroads"]
    fmt = lambda r: r["status"] + (" — " + r["note"] if r["note"] else "")
    before = {key(r): r for r in old.get("rows", [])}
    after = {key(r): r for r in new["rows"]}
    out = []
    for k, r in after.items():
        o = before.get(k)
        if not o:
            out.append({"mp": r["mp"], "crossroads": r["crossroads"], "from": "(not listed)", "to": fmt(r)})
        elif (o["status"], o["note"]) != (r["status"], r["note"]):
            out.append({"mp": r["mp"], "crossroads": r["crossroads"], "from": fmt(o), "to": fmt(r)})
    for k, o in before.items():
        if k not in after:
            out.append({"mp": o["mp"], "crossroads": o["crossroads"], "from": fmt(o), "to": "(no longer listed)"})
    for name in ("facilities", "trails"):
        a, b = set(old.get(name, [])), set(new[name])
        out += [{"mp": "", "crossroads": "Facility or trail", "from": "(not listed)", "to": t} for t in sorted(b - a)]
        out += [{"mp": "", "crossroads": "Facility or trail", "from": t, "to": "(no longer listed)"} for t in sorted(a - b)]
    return out


def main():
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    stamp = now.isoformat().replace("+00:00", "Z")
    try:
        old = json.load(open(OUT))
    except (OSError, ValueError):
        old = {}
    age = (now - dt.datetime.fromisoformat(old["checkedAt"].replace("Z", "+00:00"))).total_seconds() / 3600 \
        if old.get("checkedAt") else 1e9

    def write(d):
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.write("\n")

    try:
        new = parse(fetch())
        problems = check(new)
        if problems:
            raise RuntimeError("; ".join(problems))
    except Exception as e:
        msg = str(e)[:300]
        print("ERROR:", msg)
        if old and (old.get("lastError") != msg or age >= HEARTBEAT_HOURS):
            old.update(lastError=msg, checkedAt=stamp)
            write(old)
        sys.exit(1)

    same = all(old.get(k) == new[k] for k in ("asOf", "rows", "facilities", "trails"))
    closed = sum(1 for r in new["rows"] if "closed" in r["status"].lower())
    print(f"NPS status as of {new['asOf']}: {len(new['rows'])} rows, {closed} closed; "
          f"{len(new['facilities'])} facility and {len(new['trails'])} trail notices")
    if same:
        if old.get("lastError") or age >= HEARTBEAT_HOURS:
            old.pop("lastError", None)
            old["checkedAt"] = stamp
            write(old)
            print("No change; refreshed checkedAt")
        else:
            print("No change")
        return
    diff = changes(old, new) if old else []
    for c in diff:
        print(f"CHANGED MP {c['mp']} {c['crossroads']}: {c['from']} -> {c['to']}")
    write({**new, "changes": diff, "prevAsOf": old.get("asOf", ""), "checkedAt": stamp,
           "changedAt": stamp, "source": URL, "via": "github-actions"})


if __name__ == "__main__":
    main()
