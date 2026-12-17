"""Keyword / location / remote filtering and sorting (newest first)."""
from __future__ import annotations

import re

LOCATION_ALIASES = {
    "us": ["united states", "usa", "u.s.", " us"],
    "usa": ["united states", "usa", "u.s."],
    "uk": ["united kingdom", "uk", "london", "england", "scotland"],
    "eu": ["europe", "eu", "germany", "france", "netherlands", "spain", "ireland", "poland"],
}


def _terms(xs) -> list[str]:
    if not xs:
        return []
    if isinstance(xs, str):
        xs = [xs]
    out = []
    for x in xs:
        for p in str(x).split(","):
            p = p.strip()
            if p:
                out.append(p)
    return out


def _phrase_re(phrase: str) -> re.Pattern:
    words = [re.escape(w) for w in phrase.lower().split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", re.I)


def matches_keywords(row: dict, keywords: list[str]) -> bool:
    if not keywords:
        return True
    hay = " ".join(str(row.get(k) or "") for k in ("title", "department", "team"))
    return any(_phrase_re(k).search(hay) for k in keywords)


def matches_location(row: dict, locations: list[str]) -> bool:
    if not locations:
        return True
    loc = " " + " ".join([row.get("location") or "", row.get("country") or ""]).lower() + " "
    for l in locations:
        needles = LOCATION_ALIASES.get(l.lower(), [l.lower()])
        if any(n in loc for n in needles):
            return True
    return False


def filter_jobs(rows: list[dict], keywords=None, locations=None, remote_only: bool = False,
                exclude=None) -> list[dict]:
    kws, locs, exc = _terms(keywords), _terms(locations), _terms(exclude)
    out = []
    for r in rows:
        if not matches_keywords(r, kws):
            continue
        if exc and any(_phrase_re(e).search(r.get("title") or "") for e in exc):
            continue
        if not matches_location(r, locs):
            continue
        if remote_only and not r.get("isRemote"):
            continue
        out.append(r)
    out.sort(key=lambda r: r.get("postedAt") or r.get("posted_at") or "", reverse=True)
    return out


def dedupe(rows: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rows:
        k = (r.get("ats"), r.get("jobUrl") or r.get("url"), r.get("jobId"))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out
