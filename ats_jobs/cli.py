"""Command line interface: ats-jobs search | boards | mcp | pro-dry-run."""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import __version__
from .boards import BoardSpecError, parse_boards, starter_list
from .fetch import fetch_boards
from .output import render
from .pro import NO_TOKEN_MESSAGE, ProError, has_token, search_all
from .search import dedupe, filter_jobs


def _add_search_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("keywords", nargs="*", help='keyword or phrase, e.g. "data engineer" (any keyword matches)')
    p.add_argument("--boards", "-b", action="append", default=None,
                   help="comma-separated boards: slug, ats:slug or board URL (default: built-in starter list)")
    p.add_argument("--location", "-l", action="append", default=None, help="location text, e.g. London")
    p.add_argument("--remote", action="store_true", help="remote jobs only")
    p.add_argument("--exclude", action="append", default=None, help="drop titles containing these words")
    p.add_argument("--limit", "-n", type=int, default=20, help="max rows to show (default 20)")
    p.add_argument("--format", "-f", choices=["table", "json", "csv"], default="table")
    p.add_argument("--all-boards", "--pro", dest="all_boards", action="store_true",
                   help="Pro: search the hosted full index (~14k boards / ~446k jobs) on Apify; needs APIFY_TOKEN")
    p.add_argument("--posted-within", type=int, default=None, metavar="DAYS", help="(Pro) posted in the last N days")
    p.add_argument("--dry-run", action="store_true", help="(Pro) print the request that would be sent, send nothing")
    p.add_argument("--stats", action="store_true", help="print per-board counts and timing to stderr")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="ats-jobs", description="Search jobs on public company career boards "
                                 "(Greenhouse, Lever, Ashby, Workable, Recruitee, Personio). Free local mode needs no key.")
    ap.add_argument("--version", action="version", version=f"ats-jobs {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("search", help="search jobs (free local mode by default)")
    _add_search_args(s)
    sub.add_parser("boards", help="list the built-in starter boards")
    sub.add_parser("mcp", help="run the local MCP server over stdio")
    return ap


def run_local(keywords, boards_specs, locations, remote, exclude, limit):
    boards = parse_boards(boards_specs)
    t0 = time.monotonic()
    rows, reports = fetch_boards(boards)
    fetched = time.monotonic() - t0
    matched = filter_jobs(dedupe(rows), keywords, locations, remote, exclude)
    return matched, reports, len(rows), fetched


def cmd_search(a: argparse.Namespace) -> int:
    if a.all_boards:
        if a.boards:
            print("note: --boards is ignored with --all-boards (Pro searches the full hosted index)", file=sys.stderr)
        if a.dry_run:
            res = search_all(a.keywords, a.location, a.remote, a.limit, a.exclude, a.posted_within, dry_run=True)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        if not has_token():
            print(NO_TOKEN_MESSAGE, file=sys.stderr)
            return 2
        try:
            res = search_all(a.keywords, a.location, a.remote, a.limit, a.exclude, a.posted_within)
        except ProError as e:
            print(f"Pro search failed: {e}", file=sys.stderr)
            return 1
        rows = res["rows"]
        print(render(rows, a.format))
        print(f"Pro: {len(rows)} jobs from the hosted index (estimated cost ${res['estimatedCostUsd']:.3f})",
              file=sys.stderr)
        return 0

    try:
        matched, reports, total, secs = run_local(a.keywords, a.boards, a.location, a.remote, a.exclude, a.limit)
    except BoardSpecError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    shown = matched[: max(0, a.limit)]
    print(render(shown, a.format))
    ok = [r for r in reports if "error" not in r]
    bad = [r for r in reports if "error" in r]
    print(f"\n{len(shown)} shown / {len(matched)} matched / {total} open jobs on {len(ok)} boards "
          f"· free local mode, no key · {secs:.2f}s", file=sys.stderr)
    for r in bad:
        print(f"  skipped {r['board']}: {r['error']}", file=sys.stderr)
    if a.stats:
        for r in reports:
            print("  " + json.dumps(r, ensure_ascii=False), file=sys.stderr)
    if not a.boards:
        print("  Tip: --boards stripe,palantir,notion to pick companies; --all-boards for the full ~14k-board index.",
              file=sys.stderr)
    return 0 if ok else 1


def cmd_boards() -> int:
    for b in starter_list():
        print(f"{b['ats'] + ':' + b['slug']:<26} {b['name']:<12} {b['boardUrl']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # allow `ats-jobs "engineer"` as shorthand for `ats-jobs search "engineer"`
    if argv and argv[0] not in ("search", "boards", "mcp", "-h", "--help", "--version"):
        argv = ["search"] + argv
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.cmd == "boards":
        return cmd_boards()
    if a.cmd == "mcp":
        from .mcp_server import serve
        return serve()
    if a.cmd == "search":
        return cmd_search(a)
    ap.print_help()
    return 0
