"""Fetch and normalize public ATS job-board APIs using only the Python standard library.

Only official, unauthenticated public job-board endpoints are used (the same ones the
hosted hiringdata-io/ats-job-search Actor uses):
- Greenhouse  https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true
- Lever       https://api.lever.co/v0/postings/{slug}?mode=json   (robots.txt crawl-delay 1s)
- Ashby       https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true
- Workable    https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true
- Recruitee   https://{slug}.recruitee.com/api/offers/
- Personio    https://{slug}.jobs.personio.de/xml?language=en   (falls back to .com)

No proxies, no retries that work around rate limits: HTTP 429 stops that host.
Output rows use the same field names as the hosted Actor, plus short aliases
(remote, url, posted_at, salary) for quick reading.
"""
from __future__ import annotations

import gzip
import html
import json
import re
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from . import __version__
from .boards import BOARD_URL, Board

USER_AGENT = f"ats-jobs/{__version__} (public job-board APIs only; +https://apify.com/hiringdata-io/ats-job-search)"
TIMEOUT_S = 30
HOST_MIN_INTERVAL = {"api.lever.co": 1.0, "api.eu.lever.co": 1.0}
DEFAULT_MIN_INTERVAL = 0.2


class BoardError(Exception):
    def __init__(self, board: str, message: str, status: int | None = None):
        super().__init__(f"{board}: {message}")
        self.board, self.message, self.status = board, message, status


class NotFound(BoardError):
    pass


class _Polite:
    """Per-host spacing; honours Lever's published crawl-delay."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.last: dict[str, float] = {}
        self.host_locks: dict[str, threading.Lock] = {}
        self.blocked: set[str] = set()

    def wait(self, host: str) -> None:
        with self.lock:
            hl = self.host_locks.setdefault(host, threading.Lock())
        with hl:
            gap = HOST_MIN_INTERVAL.get(host, DEFAULT_MIN_INTERVAL)
            prev = self.last.get(host)
            if prev is not None:
                d = gap - (time.monotonic() - prev)
                if d > 0:
                    time.sleep(d)
            self.last[host] = time.monotonic()


_POLITE = _Polite()


def http_get_text(url: str) -> str:
    host = urlparse(url).hostname or ""
    if host in _POLITE.blocked:
        raise BoardError(url, "host asked us to slow down earlier (HTTP 429); not retrying", 429)
    _POLITE.wait(host)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/xml;q=0.9, */*;q=0.5",
                                              "Accept-Encoding": "gzip"})
    # Direct connection only: ignore any *_proxy environment variables.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=TIMEOUT_S) as r:
            body = r.read()
            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                body = gzip.decompress(body)
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            raise NotFound(url, f"board not found (HTTP {e.code})", e.code) from None
        if e.code == 429:
            _POLITE.blocked.add(host)
            raise BoardError(url, "rate limited (HTTP 429); stopping", 429) from None
        raise BoardError(url, f"HTTP {e.code}", e.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise BoardError(url, f"network error: {getattr(e, 'reason', e)}") from None
    return body.decode("utf-8", errors="replace")


def http_get_json(url: str) -> Any:
    try:
        return json.loads(http_get_text(url))
    except ValueError:
        raise BoardError(url, "response was not JSON") from None


# ------------------------------------------------------------------ helpers

_TAG = re.compile(r"<[^>]+>")


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    s = html.unescape(s)
    s = re.sub(r"(?i)<\s*(br|/p|/div|/li|/h\d)\s*/?>", "\n", s)
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def iso(v: Any) -> str | None:
    if v in (None, ""):
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, tz=timezone.utc).isoformat()
        s = str(v).strip().replace(" UTC", "+00:00")
        if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
            return s + "T00:00:00+00:00"
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except (ValueError, OSError, OverflowError):
        return None


_SAL = re.compile(
    r"(?P<cur>[$€£])\s?(?P<a>\d{2,3}(?:[,.]\d{3})+|\d{2,3}(?:\.\d)?\s?[kK])\s*(?:-|–|—|to)\s*(?P=cur)?\s?(?P<b>\d{2,3}(?:[,.]\d{3})+|\d{2,3}(?:\.\d)?\s?[kK])"
)
_CUR = {"$": "USD", "€": "EUR", "£": "GBP"}


def _num(s: str) -> float | None:
    s = s.strip().lower().replace(" ", "")
    try:
        if s.endswith("k"):
            return float(s[:-1]) * 1000
        return float(re.sub(r"[,.](?=\d{3}\b)", "", s))
    except ValueError:
        return None


def salary_from_text(text: str) -> dict | None:
    m = _SAL.search(text or "")
    if not m:
        return None
    a, b = _num(m.group("a")), _num(m.group("b"))
    if not a or not b or a > b or a < 10000:
        return None
    return {"min": a, "max": b, "currency": _CUR[m.group("cur")], "period": "year", "source": "description"}


def _f(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _period(p: Any) -> str | None:
    if not p:
        return None
    p = str(p).lower().replace("1 ", "").replace("per-", "").replace("-salary", "").strip()
    return {"yearly": "year", "annual": "year", "annually": "year", "monthly": "month", "hourly": "hour",
            "weekly": "week", "daily": "day"}.get(p, p) or None


def format_salary(sal: dict | None) -> str | None:
    if not sal or not (sal.get("min") or sal.get("max")):
        return None
    cur = sal.get("currency") or ""
    def n(x: float | None) -> str:
        if x is None:
            return ""
        return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.2f}"
    lo, hi = n(sal.get("min")), n(sal.get("max"))
    rng = f"{lo}–{hi}" if lo and hi and lo != hi else (lo or hi)
    period = _period(sal.get("period"))
    per = f"/{period}" if period else ""
    return f"{cur} {rng}{per}".strip()


_SLUG_SUFFIX = re.compile(r"[-_](?:careers?|jobs|hiring|team|hq)$", re.I)


def pretty_slug(slug: str) -> str:
    """Turn a board slug into a readable company name: 'blue-bottle-careers' -> 'Blue Bottle'."""
    s = (slug or "").strip()
    prev = None
    while prev != s:
        prev, s = s, _SLUG_SUFFIX.sub("", s)
    words = [w for w in re.split(r"[-_]+", s) if w]
    out = []
    for w in words:
        if w.isdigit() and out:
            continue  # trailing disambiguators such as 'acme-2'
        if w[0].isdigit():
            out.append(w)
        else:
            out.append(w if (w.isupper() or any(c.isupper() for c in w[1:])) else w[:1].upper() + w[1:])
    return " ".join(out) or slug


REMOTE_RE = re.compile(r"\b(remote|anywhere|distributed|work from home|wfh)\b", re.I)


def _clean_locs(locs: list) -> list[str]:
    out = []
    for x in locs or []:
        if x and str(x).strip() and str(x).strip().upper() not in ("N/A", "NA", "-", "TBD"):
            if str(x).strip() not in out:
                out.append(str(x).strip())
    return out


def _row(board: Board, company: str | None, *, job_id, title, department, team, locations, country,
         is_remote, workplace, employment, posted, updated, url, apply_url, salary, job_slug=None) -> dict:
    locs = _clean_locs(locations)
    loc_text = " | ".join(locs)
    wt = (workplace or "").lower() or None
    remote = is_remote
    if remote is None:
        remote = bool(REMOTE_RE.search(loc_text)) or wt == "remote"
    if not wt and remote:
        wt = "remote"
    sal = salary or {}
    slug = job_slug or board.slug
    return {
        "title": (title or "").strip() or None,
        "company": (company or "").strip() or board.name or pretty_slug(board.slug),
        "companySlug": slug,
        "ats": board.ats,
        "jobUrl": url,
        "applyUrl": apply_url or url,
        "location": loc_text or None,
        "locations": locs,
        "country": country or None,
        "isRemote": bool(remote),
        "workplaceType": wt,
        "employmentType": employment or None,
        "department": department or None,
        "team": team or None,
        "salaryMin": _f(sal.get("min")),
        "salaryMax": _f(sal.get("max")),
        "salaryCurrency": sal.get("currency") or None,
        "salaryPeriod": _period(sal.get("period")) if sal else None,
        "postedAt": posted,
        "updatedAt": updated,
        "jobId": str(job_id) if job_id is not None else None,
        "boardUrl": BOARD_URL[board.ats].format(slug=slug) if board.ats in BOARD_URL else None,
        # short aliases
        "remote": bool(remote),
        "url": url,
        "posted_at": posted,
        "salary": format_salary(sal),
    }


# ------------------------------------------------------------------ parsers (pure, unit-testable)

def parse_greenhouse(data: dict, board: Board) -> tuple[str | None, list[dict]]:
    if not isinstance(data, dict) or "jobs" not in data:
        raise NotFound(board.key, "not a Greenhouse board")
    rows, company = [], None
    for j in data.get("jobs") or []:
        company = company or j.get("company_name")
        locs = [(j.get("location") or {}).get("name")] + [o.get("name") for o in j.get("offices") or [] if o.get("name")]
        desc = html_to_text(j.get("content"))
        rows.append(_row(board, company, job_id=j.get("id"), title=j.get("title"),
                         department=", ".join(d.get("name") for d in j.get("departments") or [] if d.get("name")),
                         team=None, locations=locs, country=None, is_remote=None, workplace=None, employment=None,
                         posted=iso(j.get("first_published")), updated=iso(j.get("updated_at")),
                         url=j.get("absolute_url"), apply_url=j.get("absolute_url"),
                         salary=salary_from_text(desc)))
    return company, rows


def parse_lever(data: list, board: Board) -> tuple[str | None, list[dict]]:
    if not isinstance(data, list):
        raise NotFound(board.key, "not a Lever board")
    rows = []
    for j in data:
        c = j.get("categories") or {}
        sr = j.get("salaryRange") or {}
        sal = None
        if sr.get("min") or sr.get("max"):
            sal = {"min": sr.get("min"), "max": sr.get("max"), "currency": sr.get("currency"),
                   "period": sr.get("interval"), "source": "ats"}
        wt = (j.get("workplaceType") or "").lower() or None
        rows.append(_row(board, board.name, job_id=j.get("id"), title=j.get("text"), department=c.get("department"),
                         team=c.get("team"), locations=c.get("allLocations") or [c.get("location")],
                         country=j.get("country"), is_remote=True if wt == "remote" else None, workplace=wt,
                         employment=c.get("commitment"), posted=iso(j.get("createdAt")), updated=None,
                         url=j.get("hostedUrl"), apply_url=j.get("applyUrl"), salary=sal))
    return board.name, rows


def parse_ashby(data: dict, board: Board) -> tuple[str | None, list[dict]]:
    if not isinstance(data, dict) or "jobs" not in data:
        raise NotFound(board.key, "not an Ashby board")
    rows = []
    for j in data.get("jobs") or []:
        if j.get("isListed") is False:
            continue
        sal = None
        for part in (j.get("compensation") or {}).get("summaryComponents") or []:
            if (part.get("compensationType") or "").lower() == "salary":
                sal = {"min": part.get("minValue"), "max": part.get("maxValue"), "currency": part.get("currencyCode"),
                       "period": part.get("interval"), "source": "ats"}
                break
        locs = [j.get("location")] + [s.get("location") for s in j.get("secondaryLocations") or []]
        addr = (j.get("address") or {}).get("postalAddress") or {}
        wt = (j.get("workplaceType") or "").lower() or None
        is_remote = (wt == "remote") if wt else (bool(j.get("isRemote")) if j.get("isRemote") is not None else None)
        rows.append(_row(board, board.name, job_id=j.get("id"), title=j.get("title"), department=j.get("department"),
                         team=j.get("team"), locations=locs, country=addr.get("addressCountry"),
                         is_remote=is_remote, workplace=wt, employment=j.get("employmentType"),
                         posted=iso(j.get("publishedAt")), updated=None, url=j.get("jobUrl"),
                         apply_url=j.get("applyUrl"), salary=sal))
    return board.name, rows


def parse_workable(data: dict, board: Board) -> tuple[str | None, list[dict]]:
    if not isinstance(data, dict) or "jobs" not in data:
        raise NotFound(board.key, "not a Workable board")
    company = (data.get("name") or "").strip() or None
    rows = []
    for j in data.get("jobs") or []:
        locs = [", ".join(x for x in [l.get("city"), l.get("region"), l.get("country")] if x)
                for l in j.get("locations") or [] if not l.get("hidden")]
        if not locs:
            locs = [", ".join(x for x in [j.get("city"), j.get("state"), j.get("country")] if x)]
        remote = bool(j.get("telecommuting"))
        rows.append(_row(board, company, job_id=j.get("shortcode"), title=j.get("title"),
                         department=j.get("department"), team=j.get("function"), locations=locs,
                         country=j.get("country"), is_remote=remote, workplace="remote" if remote else None,
                         employment=j.get("employment_type"), posted=iso(j.get("published_on") or j.get("created_at")),
                         updated=None, url=j.get("url"), apply_url=j.get("application_url"), salary=None))
    return company, rows


def parse_recruitee(data: dict, board: Board) -> tuple[str | None, list[dict]]:
    if not isinstance(data, dict) or "offers" not in data:
        raise NotFound(board.key, "not a Recruitee board")
    rows, company = [], None
    for j in data.get("offers") or []:
        company = company or (j.get("company_name") or "").strip() or None
        s = j.get("salary") or {}
        sal = None
        if s.get("min") or s.get("max"):
            sal = {"min": _num(str(s["min"])) if s.get("min") else None,
                   "max": _num(str(s["max"])) if s.get("max") else None,
                   "currency": s.get("currency"), "period": s.get("period"), "source": "ats"}
        locs = [l.get("name") or ", ".join(x for x in [l.get("city"), l.get("country")] if x)
                for l in j.get("locations") or []]
        wt = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else "onsite" if j.get("on_site") else None
        rows.append(_row(board, company, job_id=j.get("id"), title=j.get("title"), department=j.get("department"),
                         team=None, locations=locs or [j.get("location")], country=j.get("country_code"),
                         is_remote=bool(j.get("remote")), workplace=wt, employment=j.get("employment_type_code"),
                         posted=iso(j.get("published_at") or j.get("created_at")), updated=iso(j.get("updated_at")),
                         url=j.get("careers_url"), apply_url=j.get("careers_apply_url"), salary=sal))
    return company, rows


def parse_personio(xml_text: str, board: Board, host: str | None = None) -> tuple[str | None, list[dict]]:
    if not isinstance(xml_text, str) or "<workzag-jobs" not in xml_text[:1000]:
        raise NotFound(board.key, "not a Personio board")
    try:
        root = ET.fromstring(xml_text.encode("utf-8"))
    except ET.ParseError:
        raise NotFound(board.key, "Personio response was not valid XML") from None
    host = host or f"{board.slug}.jobs.personio.de"
    rows, subs = [], []
    for p in root.findall("position"):
        g = lambda k: (p.findtext(k) or "").strip() or None  # noqa: E731
        if g("subcompany"):
            subs.append(g("subcompany"))
        offices = [g("office")] + [(o.text or "").strip() for o in p.findall("additionalOffices/office")]
        desc = " ".join(html_to_text(d.findtext("value")) for d in p.findall("jobDescriptions/jobDescription"))
        pid = g("id")
        url = f"https://{host}/job/{pid}"
        rows.append(_row(board, None, job_id=pid, title=g("name"), department=g("department"),
                         team=g("recruitingCategory"), locations=list(dict.fromkeys(o for o in offices if o)),
                         country=None, is_remote=None, workplace=None,
                         employment=" / ".join(x for x in [g("employmentType"), g("schedule")] if x) or None,
                         posted=iso(g("createdAt")), updated=None, url=url, apply_url=url + "#apply",
                         salary=salary_from_text(desc)))
    # Personio's XML has no board name; one subcompany shared by every job is a reasonable stand-in
    # when the board is not in the starter list.
    company = subs[0] if subs and len(subs) == len(rows) and len(set(subs)) == 1 else None
    if company and not board.name:
        for r in rows:
            r["company"] = company
    return company, rows


def board_endpoint(ats: str, slug: str) -> str:
    if ats == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    if ats == "lever":
        return f"https://api.lever.co/v0/postings/{slug}?mode=json"
    if ats == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true"
    if ats == "workable":
        return f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true"
    if ats == "recruitee":
        return f"https://{slug}.recruitee.com/api/offers/"
    if ats == "personio":
        return f"https://{slug}.jobs.personio.de/xml?language=en"
    raise BoardError(f"{ats}:{slug}", f"unsupported ATS {ats}")


_PARSERS = {"greenhouse": parse_greenhouse, "lever": parse_lever, "ashby": parse_ashby,
            "workable": parse_workable, "recruitee": parse_recruitee, "personio": parse_personio}


def _load(ats: str, slug: str, getter=None) -> tuple[Any, str | None]:
    """Download one board. Returns (payload, host). getter (tests) may return parsed JSON or XML text."""
    if getter is not None:
        return getter(board_endpoint(ats, slug)), None
    if ats != "personio":
        return http_get_json(board_endpoint(ats, slug)), None
    last: BoardError | None = None
    for host in (f"{slug}.jobs.personio.de", f"{slug}.jobs.personio.com"):
        try:
            text = http_get_text(f"https://{host}/xml?language=en")
            if "<workzag-jobs" in text[:1000]:
                return text, host
            last = NotFound(host, "not a Personio board")
        except NotFound as e:
            last = e
    raise last or NotFound(slug, "board not found")


def fetch_board(board: Board, getter=None) -> tuple[Board, list[dict]]:
    """Fetch one board. If the ATS is unknown, try each supported ATS in turn (stops at first hit)."""
    candidates = [board.ats] if board.ats else ["greenhouse", "ashby", "lever", "workable", "recruitee", "personio"]
    last: BoardError | None = None
    for ats in candidates:
        b = Board(ats, board.slug, board.name)
        try:
            data, host = _load(ats, board.slug, getter)
            if ats == "personio":
                _, rows = parse_personio(data, b, host)
            else:
                if isinstance(data, str):
                    data = json.loads(data)
                _, rows = _PARSERS[ats](data, b)
            if not board.ats and not rows:
                # empty board on this ATS: could be a same-slug board elsewhere; keep looking
                last = NotFound(b.key, "empty board")
                continue
            return b, rows
        except NotFound as e:
            last = e
            continue
        except ValueError:
            last = NotFound(b.key, "unexpected response")
            continue
    raise last or NotFound(board.key, "board not found")


def fetch_boards(boards: list[Board], workers: int = 4, getter=None) -> tuple[list[dict], list[dict]]:
    """Returns (rows, board_reports). Board failures are reported, not fatal."""
    rows: list[dict] = []
    reports: list[dict] = []

    def one(b: Board):
        t0 = time.monotonic()
        try:
            rb, r = fetch_board(b, getter)
            return b, rb, r, None, time.monotonic() - t0
        except BoardError as e:
            return b, b, [], e, time.monotonic() - t0

    with ThreadPoolExecutor(max_workers=max(1, min(workers, 6))) as ex:
        for b, rb, r, err, dt in ex.map(one, boards):
            rep = {"board": b.key, "ats": rb.ats, "slug": b.slug, "jobs": len(r), "seconds": round(dt, 2)}
            if err is not None:
                rep["error"] = err.message
            else:
                rep["resolved"] = rb.key
            reports.append(rep)
            rows.extend(r)
    return rows, reports
