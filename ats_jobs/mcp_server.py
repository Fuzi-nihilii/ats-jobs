"""Minimal MCP server over stdio (JSON-RPC 2.0, newline-delimited JSON), standard library only.

Implements initialize, notifications/initialized, ping, tools/list and tools/call.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any

from . import __version__
from .boards import BoardSpecError, parse_boards, starter_list
from .fetch import fetch_boards
from .pro import ACTOR_PAGE, NO_TOKEN_MESSAGE, ProError, has_token, search_all
from .search import dedupe, filter_jobs

SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2025-06-18"

COMPACT_FIELDS = ["title", "company", "location", "remote", "salary", "url", "posted_at", "ats"]

TOOLS = [
    {
        "name": "list_starter_boards",
        "description": "List the built-in company job boards (Greenhouse, Lever, Ashby, Workable, Recruitee, Personio) that the free local "
                       "search uses when no boards are given. No API key needed.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "search_company_jobs",
        "description": "Free local mode: fetch live jobs straight from public Greenhouse/Lever/Ashby/Workable/Recruitee/Personio boards and "
                       "filter them. No API key, no cost. Without `boards`, searches the built-in starter list "
                       "of well-known tech companies. `boards` accepts slugs, ats:slug or board URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keywords": {"type": "array", "items": {"type": "string"},
                             "description": "Title/department keywords; any matches. Empty = all jobs."},
                "boards": {"type": "array", "items": {"type": "string"},
                           "description": "e.g. [\"stripe\", \"lever:palantir\", \"https://jobs.ashbyhq.com/notion\"]"},
                "locations": {"type": "array", "items": {"type": "string"}},
                "remoteOnly": {"type": "boolean", "default": False},
                "excludeKeywords": {"type": "array", "items": {"type": "string"}},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 20},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
    {
        "name": "search_all_jobs",
        "description": "Pro hosted mode: search the full hiringdata-io/ats-job-search index (~14,000 company boards, "
                       "~446,000 jobs) on Apify. Needs APIFY_TOKEN in the server environment; costs $0.004 per "
                       "returned job, $0 if no results. Without a token it returns instructions instead of results.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keywords": {"type": "array", "items": {"type": "string"}},
                "locations": {"type": "array", "items": {"type": "string"}},
                "remoteOnly": {"type": "boolean", "default": False},
                "excludeKeywords": {"type": "array", "items": {"type": "string"}},
                "postedWithinDays": {"type": "integer", "minimum": 1, "maximum": 365},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 20},
                "dryRun": {"type": "boolean", "default": False,
                           "description": "Return the Actor request that would be sent, without calling Apify."},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "openWorldHint": True},
    },
]


def _compact(r: dict) -> dict:
    return {k: r.get(k) for k in COMPACT_FIELDS}


def _text(obj: Any, is_error: bool = False) -> dict:
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=2)
    res: dict = {"content": [{"type": "text", "text": text}]}
    if not isinstance(obj, str):
        res["structuredContent"] = obj
    if is_error:
        res["isError"] = True
    return res


def call_tool(name: str, args: dict | None) -> dict:
    args = args or {}
    if name == "list_starter_boards":
        boards = starter_list()
        return _text({"count": len(boards), "boards": boards,
                      "note": "Free local mode. Use ats:slug with search_company_jobs, or omit boards to search all."})
    if name == "search_company_jobs":
        try:
            boards = parse_boards(args.get("boards"))
        except BoardSpecError as e:
            return _text(f"Invalid boards: {e}", is_error=True)
        limit = int(args.get("limit") or 20)
        t0 = time.monotonic()
        rows, reports = fetch_boards(boards)
        matched = filter_jobs(dedupe(rows), args.get("keywords"), args.get("locations"),
                              bool(args.get("remoteOnly")), args.get("excludeKeywords"))
        secs = round(time.monotonic() - t0, 2)
        ok = [r for r in reports if "error" not in r]
        if not ok:
            return _text({"error": "No board could be fetched", "boards": reports}, is_error=True)
        return _text({"mode": "free-local", "cost": "$0 (no key)", "boardsFetched": len(ok),
                      "openJobsScanned": len(rows), "matched": len(matched), "returned": len(matched[:limit]),
                      "seconds": secs, "boards": reports, "jobs": [_compact(r) for r in matched[:limit]],
                      "tip": f"Need all ~14k boards / ~446k jobs? Use search_all_jobs (Pro, {ACTOR_PAGE})."})
    if name == "search_all_jobs":
        limit = int(args.get("limit") or 20)
        kw = dict(keywords=args.get("keywords"), locations=args.get("locations"),
                  remote_only=bool(args.get("remoteOnly")), limit=limit, exclude=args.get("excludeKeywords"),
                  posted_within_days=args.get("postedWithinDays"))
        if args.get("dryRun"):
            return _text(search_all(**kw, dry_run=True))
        if not has_token():
            return _text({"mode": "pro-hosted", "needsToken": True, "message": NO_TOKEN_MESSAGE})
        try:
            res = search_all(**kw)
        except ProError as e:
            return _text(f"Pro search failed: {e}", is_error=True)
        rows = res["rows"]
        return _text({"mode": "pro-hosted", "returned": len(rows), "estimatedCostUsd": res["estimatedCostUsd"],
                      "jobs": [_compact(r) for r in rows]})
    raise KeyError(name)


def handle(msg: dict) -> dict | None:
    """Handle one JSON-RPC message; return a response dict or None for notifications."""
    mid = msg.get("id")
    method = msg.get("method")
    is_notification = "id" not in msg

    def ok(result):
        return None if is_notification else {"jsonrpc": "2.0", "id": mid, "result": result}

    def err(code, message):
        return None if is_notification else {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

    if method == "initialize":
        params = msg.get("params") or {}
        want = params.get("protocolVersion")
        proto = want if want in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return ok({"protocolVersion": proto, "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "ats-jobs", "version": __version__},
                   "instructions": "Free local job search over public Greenhouse/Lever/Ashby/Workable/Recruitee/Personio boards (no key). "
                                   "search_all_jobs is the Pro hosted full index and needs APIFY_TOKEN."})
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        try:
            return ok(call_tool(name, params.get("arguments")))
        except KeyError:
            return err(-32602, f"Unknown tool: {name}")
        except Exception as e:  # keep the server alive on unexpected errors
            return ok(_text(f"Tool failed: {type(e).__name__}: {e}", is_error=True))
    if method and method.startswith("notifications/"):
        return None
    return err(-32601, f"Method not found: {method}")


def serve(stdin=None, stdout=None) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            stdout.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                     "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            stdout.flush()
            continue
        msgs = msg if isinstance(msg, list) else [msg]
        responses = [r for r in (handle(m) for m in msgs if isinstance(m, dict)) if r is not None]
        for r in responses:
            stdout.write(json.dumps(r, ensure_ascii=False) + "\n")
        if responses:
            stdout.flush()
    return 0
