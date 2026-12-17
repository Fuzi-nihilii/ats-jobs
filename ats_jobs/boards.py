"""Built-in starter list of public company job boards, plus board-spec parsing."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

SUPPORTED_ATS = ("greenhouse", "lever", "ashby", "workable", "recruitee", "personio")

# Curated companies whose public boards were reachable without a key (verified live).
STARTER_BOARDS: list[dict] = [
    {"ats": "greenhouse", "slug": "stripe", "name": "Stripe"},
    {"ats": "greenhouse", "slug": "airbnb", "name": "Airbnb"},
    {"ats": "greenhouse", "slug": "figma", "name": "Figma"},
    {"ats": "greenhouse", "slug": "anthropic", "name": "Anthropic"},
    {"ats": "greenhouse", "slug": "gitlab", "name": "GitLab"},
    {"ats": "greenhouse", "slug": "databricks", "name": "Databricks"},
    {"ats": "lever", "slug": "palantir", "name": "Palantir"},
    {"ats": "lever", "slug": "zoox", "name": "Zoox"},
    {"ats": "lever", "slug": "gopuff", "name": "Gopuff"},
    {"ats": "ashby", "slug": "openai", "name": "OpenAI"},
    {"ats": "ashby", "slug": "notion", "name": "Notion"},
    {"ats": "ashby", "slug": "linear", "name": "Linear"},
    {"ats": "ashby", "slug": "ramp", "name": "Ramp"},
    {"ats": "ashby", "slug": "perplexity", "name": "Perplexity"},
    {"ats": "workable", "slug": "huggingface", "name": "Hugging Face"},
    {"ats": "workable", "slug": "keywords-intl1", "name": "Keywords Studios"},
    {"ats": "recruitee", "slug": "tether", "name": "Tether"},
    {"ats": "recruitee", "slug": "lenskartcareers", "name": "Lenskart"},
    {"ats": "personio", "slug": "personio", "name": "Personio"},
    {"ats": "personio", "slug": "1komma5grad", "name": "1KOMMA5°"},
]

BOARD_URL = {
    "greenhouse": "https://job-boards.greenhouse.io/{slug}",
    "lever": "https://jobs.lever.co/{slug}",
    "ashby": "https://jobs.ashbyhq.com/{slug}",
    "workable": "https://apply.workable.com/{slug}",
    "recruitee": "https://{slug}.recruitee.com",
    "personio": "https://{slug}.jobs.personio.de",
}


@dataclass(frozen=True)
class Board:
    ats: str | None  # None = detect by trying each ATS
    slug: str
    name: str | None = None

    @property
    def key(self) -> str:
        return f"{self.ats or '?'}:{self.slug}"


class BoardSpecError(ValueError):
    pass


_SLUG_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _from_url(s: str) -> Board | None:
    raw = s if re.match(r"^https?://", s) else "https://" + s
    u = urlparse(raw)
    host = (u.hostname or "").lower()
    parts = [p for p in u.path.split("/") if p]
    m = re.match(r"^([a-z0-9-]+)\.recruitee\.com$", host)
    if m:
        return Board("recruitee", m.group(1))
    m = re.match(r"^([a-z0-9-]+)\.jobs\.personio\.(de|com)$", host)
    if m:
        return Board("personio", m.group(1))
    if not parts:
        return None
    slug = parts[0]
    if host == "apply.workable.com":
        return Board("workable", slug)
    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io", "boards-api.greenhouse.io"):
        if host == "boards-api.greenhouse.io":
            # /v1/boards/{slug}/jobs
            if len(parts) >= 3 and parts[0] == "v1" and parts[1] == "boards":
                slug = parts[2]
            else:
                return None
        return Board("greenhouse", slug)
    if host in ("jobs.lever.co", "api.lever.co"):
        if host == "api.lever.co" and len(parts) >= 3:
            slug = parts[2]
        return Board("lever", slug)
    if host in ("jobs.ashbyhq.com", "api.ashbyhq.com"):
        if host == "api.ashbyhq.com":
            if len(parts) >= 3 and parts[1] == "job-board":
                slug = parts[2]
            else:
                return None
        return Board("ashby", slug)
    return None


def parse_board(spec: str) -> Board:
    """Accepts 'stripe', 'greenhouse:stripe', or a public board URL."""
    s = (spec or "").strip()
    if not s:
        raise BoardSpecError("empty board spec")
    host0 = re.sub(r"^https?://", "", s).split("/")[0].lower()
    if "://" in s or ("/" in s and "." in host0) or re.search(r"\.(recruitee\.com|jobs\.personio\.(de|com))$", host0):
        b = _from_url(s)
        if not b:
            raise BoardSpecError(f"unsupported board URL: {spec} (supported: Greenhouse, Lever, Ashby, Workable, Recruitee, Personio)")
        return b
    if ":" in s:
        ats, slug = s.split(":", 1)
        ats = ats.strip().lower()
        slug = slug.strip()
        if ats not in SUPPORTED_ATS:
            raise BoardSpecError(f"unknown ATS '{ats}' in '{spec}' (use greenhouse, lever, ashby, workable, recruitee or personio)")
        if not _SLUG_OK.match(slug):
            raise BoardSpecError(f"invalid board slug in '{spec}'")
        for b in STARTER_BOARDS:
            if b["ats"] == ats and b["slug"] == slug.lower():
                return Board(ats, b["slug"], b["name"])
        return Board(ats, slug.lower())
    if not _SLUG_OK.match(s):
        raise BoardSpecError(f"invalid board '{spec}'")
    for b in STARTER_BOARDS:
        if b["slug"] == s.lower() or b["name"].lower() == s.lower():
            return Board(b["ats"], b["slug"], b["name"])
    return Board(None, s.lower())


def parse_boards(specs: list[str] | str | None) -> list[Board]:
    if not specs:
        return [Board(b["ats"], b["slug"], b["name"]) for b in STARTER_BOARDS]
    if isinstance(specs, str):
        specs = [x for x in re.split(r"[,\s]+", specs) if x]
    out: list[Board] = []
    for item in specs:
        for piece in [x for x in re.split(r"[,\s]+", item) if x]:
            b = parse_board(piece)
            if b not in out:
                out.append(b)
    return out


def starter_list() -> list[dict]:
    return [dict(b, boardUrl=BOARD_URL[b["ats"]].format(slug=b["slug"])) for b in STARTER_BOARDS]
