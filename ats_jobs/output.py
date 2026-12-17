"""Render job rows as table, JSON or CSV."""
from __future__ import annotations

import csv
import io
import json
import shutil
import unicodedata

CSV_FIELDS = ["title", "company", "location", "remote", "salary", "url", "posted_at", "ats"]


def _w(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _cut(s: str, n: int) -> str:
    if _w(s) <= n:
        return s
    out, w = "", 0
    for c in s:
        cw = 2 if unicodedata.east_asian_width(c) in "WF" else 1
        if w + cw > n - 1:
            break
        out += c
        w += cw
    return out + "…"


def _pad(s: str, n: int) -> str:
    return s + " " * max(0, n - _w(s))


def _cell(r: dict, k: str) -> str:
    if k == "remote":
        return "yes" if r.get("remote", r.get("isRemote")) else "no"
    if k == "posted_at":
        v = r.get("posted_at") or r.get("postedAt") or ""
        return str(v)[:10]
    if k == "url":
        return str(r.get("url") or r.get("jobUrl") or "")
    v = r.get(k)
    return "" if v is None else str(v)


def to_table(rows: list[dict], width: int | None = None) -> str:
    if not rows:
        return "(no matching jobs)"
    width = width or shutil.get_terminal_size((140, 20)).columns
    cols = ["title", "company", "location", "remote", "salary", "posted_at", "ats"]
    caps = {"title": 44, "company": 18, "location": 30, "remote": 6, "salary": 26, "posted_at": 10, "ats": 10}
    data = [[_cut(_cell(r, c).replace("\n", " "), caps[c]) for c in cols] for r in rows]
    widths = [max(_w(c), *(_w(d[i]) for d in data)) for i, c in enumerate(cols)]
    lines = ["  ".join(_pad(c, widths[i]) for i, c in enumerate(cols)).rstrip()]
    lines.append("  ".join("-" * w for w in widths))
    for d, r in zip(data, rows):
        lines.append("  ".join(_pad(x, widths[i]) for i, x in enumerate(d)).rstrip())
        lines.append("    " + _cell(r, "url"))
    return "\n".join(lines)


def to_json(rows: list[dict]) -> str:
    return json.dumps(rows, ensure_ascii=False, indent=2)


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_FIELDS)
    for r in rows:
        w.writerow([_cell(r, k) for k in CSV_FIELDS])
    return buf.getvalue()


def render(rows: list[dict], fmt: str) -> str:
    return {"table": to_table, "json": to_json, "csv": to_csv}[fmt](rows)
