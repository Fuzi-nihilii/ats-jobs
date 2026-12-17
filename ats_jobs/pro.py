"""Pro hosted mode: search the full hiringdata-io/ats-job-search index (~14k boards / ~446k jobs) on Apify.

Needs APIFY_TOKEN in the environment. The token is only put into the Authorization header of the
request; it is never printed, logged or written anywhere.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable

ACTOR = "hiringdata-io~ats-job-search"
ACTOR_PAGE = "https://apify.com/hiringdata-io/ats-job-search"
RUN_URL = f"https://api.apify.com/v2/acts/{ACTOR}/run-sync-get-dataset-items"
PRICE_PER_JOB_USD = 0.004

NO_TOKEN_MESSAGE = (
    "Pro mode (--all-boards) needs an Apify API token, and APIFY_TOKEN is not set.\n"
    "- Free local mode searches the built-in starter boards or the companies you name with --boards, "
    "with no key and no cost. Example: ats-jobs search \"engineer\" --boards stripe,palantir,notion\n"
    f"- To search the whole hosted index (~14,000 company boards, ~446,000 jobs) in seconds, get a token at "
    f"{ACTOR_PAGE} and set APIFY_TOKEN. Price: $0.004 per returned job, $0 if nothing matches."
)


class ProError(Exception):
    pass


def _list(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, str):
        v = v.split(",")
    return [str(x).strip() for x in v if str(x).strip()]


def build_actor_input(keywords=None, locations=None, remote_only: bool = False, limit: int = 20,
                      exclude=None, posted_within_days: int | None = None) -> dict:
    """Map CLI/MCP arguments to the Actor's input schema."""
    inp: dict[str, Any] = {
        "keywords": _list(keywords),
        "locations": _list(locations),
        "remoteOnly": bool(remote_only),
        "maxResults": max(1, int(limit)),
    }
    if _list(exclude):
        inp["excludeKeywords"] = _list(exclude)
    if posted_within_days:
        inp["postedWithinDays"] = int(posted_within_days)
    return inp


def build_request(actor_input: dict, token: str, timeout_s: int = 300) -> urllib.request.Request:
    url = f"{RUN_URL}?timeout={int(timeout_s)}&format=json"
    return urllib.request.Request(
        url, data=json.dumps(actor_input).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "Accept": "application/json"},
    )


def has_token(env: dict | None = None) -> bool:
    env = os.environ if env is None else env
    return bool((env.get("APIFY_TOKEN") or "").strip())


def normalize_pro_rows(items: list[dict]) -> list[dict]:
    out = []
    for it in items or []:
        r = dict(it)
        r.setdefault("remote", bool(it.get("isRemote")))
        r.setdefault("url", it.get("jobUrl"))
        r.setdefault("posted_at", it.get("postedAt"))
        if "salary" not in r:
            from .fetch import format_salary
            r["salary"] = format_salary({"min": it.get("salaryMin"), "max": it.get("salaryMax"),
                                        "currency": it.get("salaryCurrency"), "period": it.get("salaryPeriod")})
        out.append(r)
    return out


def _default_transport(req: urllib.request.Request, timeout_s: int) -> bytes:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout_s + 30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        # Never echo request headers (they carry the token).
        if e.code in (401, 403):
            raise ProError(f"Apify rejected the token (HTTP {e.code}). Check APIFY_TOKEN.") from None
        raise ProError(f"Apify returned HTTP {e.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ProError(f"Could not reach Apify: {getattr(e, 'reason', type(e).__name__)}") from None


def search_all(keywords=None, locations=None, remote_only: bool = False, limit: int = 20, exclude=None,
               posted_within_days: int | None = None, dry_run: bool = False,
               transport: Callable[[urllib.request.Request, int], bytes] | None = None,
               env: dict | None = None, timeout_s: int = 300) -> dict:
    """Run the hosted search. Returns {ok, rows, ...}. With dry_run, builds the request but sends nothing."""
    actor_input = build_actor_input(keywords, locations, remote_only, limit, exclude, posted_within_days)
    if dry_run:
        return {"ok": True, "dryRun": True, "method": "POST", "url": f"{RUN_URL}?timeout={timeout_s}&format=json",
                "headers": {"Authorization": "Bearer <APIFY_TOKEN from env, not shown>",
                            "Content-Type": "application/json"},
                "body": actor_input, "tokenPresent": has_token(env)}
    if not has_token(env):
        return {"ok": False, "needsToken": True, "message": NO_TOKEN_MESSAGE, "rows": []}
    env = os.environ if env is None else env
    req = build_request(actor_input, env["APIFY_TOKEN"].strip(), timeout_s)
    raw = (transport or _default_transport)(req, timeout_s)
    try:
        items = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ProError("Apify response was not JSON.") from None
    if not isinstance(items, list):
        raise ProError("Unexpected Apify response (expected a list of jobs).")
    rows = normalize_pro_rows(items)
    return {"ok": True, "rows": rows, "input": actor_input,
            "estimatedCostUsd": round(len(rows) * PRICE_PER_JOB_USD, 4)}
