# ats-jobs

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-fuzi-nihilii-ats-jobs-989217b4/badge.svg)](https://www.tensorblock.co/mcp/servers/github-fuzi-nihilii-ats-jobs-989217b4)

[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/fuzi-nihilii/ats-jobs)

[![Fuzi-nihilii/ats-jobs MCP server](https://glama.ai/mcp/servers/Fuzi-nihilii/ats-jobs/badges/score.svg)](https://glama.ai/mcp/servers/Fuzi-nihilii/ats-jobs)

Search jobs across 6 ATS career sites (Greenhouse, Lever, Ashby, Workable, Recruitee, Personio) locally with zero API keys, via CLI or local MCP server.

`ats-jobs` reads the public job-board endpoints that companies publish for their own career pages, filters the results on your machine, and prints them as a table, JSON or CSV. It uses only the Python standard library.

## Install

```bash
pip install git+https://github.com/Fuzi-nihilii/ats-jobs.git
```

Or run it without installing:

```bash
uvx --from git+https://github.com/Fuzi-nihilii/ats-jobs.git ats-jobs search "engineer"
```

Requires Python 3.9 or newer.

## Quick start (no API key)

```console
$ ats-jobs search "engineer" --limit 12
```

Without `--boards`, the search covers 20 built-in company boards across all 6 ATS platforms. Real output from one run:

```text
title                                         company     location                        remote  salary                    posted_at   ats
--------------------------------------------  ----------  ------------------------------  ------  ------------------------  ----------  ----------
AI Support Engineer, Ads - San Francisco      OpenAI      San Francisco                   no      USD 180,000–260,000/year  2026-12-17  ashby
    https://jobs.ashbyhq.com/openai/9a625bed-2432-43c2-a31e-05e862633819
Chip Packaging Engineer                       Anthropic   San Francisco, CA | New York …  no      USD 405,000–485,000/year  2026-12-17  greenhouse
    https://job-boards.greenhouse.io/anthropic/jobs/5513899008
Senior/Staff Embedded Software Engineer       Zoox        Foster City, CA                 no      USD 195,000–301,000/year  2026-12-17  lever
    https://jobs.lever.co/zoox/aa14b0e1-2089-4ce8-b711-c737b8e980f4
...

12 shown / 1614 matched / 6689 open jobs on 20 boards · free local mode, no key · 6.18s
```

More examples:

```bash
ats-jobs search "data engineer" --boards stripe,palantir,notion
ats-jobs search engineer --boards huggingface,tether,personio --remote
ats-jobs search designer --boards https://jobs.ashbyhq.com/ramp --location "New York" --format csv
ats-jobs boards            # list the built-in boards
```

| Option | Meaning |
|---|---|
| `--boards`, `-b` | Comma-separated boards: a built-in name, `ats:slug`, or a board URL |
| `--location`, `-l` | Location text, e.g. `London` (`US`, `UK`, `EU` are expanded) |
| `--remote` | Remote jobs only |
| `--exclude` | Drop titles containing these words |
| `--limit`, `-n` | Maximum rows to show (default 20) |
| `--format`, `-f` | `table` (default), `json` or `csv` |
| `--all-boards`, `--pro` | Search the hosted full index (see below) |

Keywords match whole words or phrases in the job title, department or team. Several keywords are combined with OR. Results are sorted newest first.

## Supported ATS platforms

| ATS | Public endpoint used | `--boards` examples |
|---|---|---|
| Greenhouse | `boards-api.greenhouse.io/v1/boards/{slug}/jobs` | `stripe`, `greenhouse:figma`, `https://job-boards.greenhouse.io/figma` |
| Lever | `api.lever.co/v0/postings/{slug}` | `palantir`, `lever:zoox`, `https://jobs.lever.co/palantir` |
| Ashby | `api.ashbyhq.com/posting-api/job-board/{slug}` | `notion`, `ashby:linear`, `https://jobs.ashbyhq.com/ramp` |
| Workable | `apply.workable.com/api/v1/widget/accounts/{slug}` | `huggingface`, `workable:keywords-intl1`, `https://apply.workable.com/huggingface` |
| Recruitee | `{slug}.recruitee.com/api/offers/` | `tether`, `recruitee:lenskartcareers`, `https://tether.recruitee.com` |
| Personio | `{slug}.jobs.personio.de/xml` (falls back to `.com`) | `personio:personio`, `https://personio.jobs.personio.de` |

A bare slug that is not in the built-in list is tried on each platform in turn. Use `ats:slug` to be explicit.

Output fields match the hosted Actor (`title`, `company`, `ats`, `jobUrl`, `location`, `isRemote`, `salaryMin`, `salaryMax`, `salaryCurrency`, `postedAt`, ...) and add the short aliases `remote`, `url`, `posted_at` and `salary`.

## MCP server for AI agents

```bash
ats-jobs mcp
```

The server speaks MCP over stdio and exposes three tools:

| Tool | Cost | What it does |
|---|---|---|
| `list_starter_boards` | free | List the built-in boards |
| `search_company_jobs` | free | Live search on named boards, or on the built-in list |
| `search_all_jobs` | paid | Hosted full index; needs `APIFY_TOKEN`, otherwise returns setup instructions |

### Cursor

Add to `~/.cursor/mcp.json` (or `.cursor/mcp.json` in a project):

```json
{
  "mcpServers": {
    "ats-jobs": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Fuzi-nihilii/ats-jobs.git", "ats-jobs", "mcp"]
    }
  }
}
```

### Claude Desktop

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "ats-jobs": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Fuzi-nihilii/ats-jobs.git", "ats-jobs", "mcp"]
    }
  }
}
```

If you installed with pip, `"command": "ats-jobs", "args": ["mcp"]` works too. To let `search_all_jobs` use the hosted index, add `"env": { "APIFY_TOKEN": "..." }` to the server entry.

## Searching the full index (optional)

The free local mode is meant for the companies you name. To search about 14,000 company boards and 446,000 jobs at once, add `--all-boards` (CLI) or call `search_all_jobs` (MCP). Both use the hosted [hiringdata-io/ats-job-search](https://apify.com/hiringdata-io/ats-job-search) Actor on Apify and read `APIFY_TOKEN` from the environment. The price is $0.004 per returned job, and nothing is charged when there are no results.

```bash
export APIFY_TOKEN=...
ats-jobs search "data engineer" --all-boards --remote --limit 20
```

## Politeness

Only official public job-board endpoints are requested, directly and without proxies. Requests to the same host are spaced out, Lever's published 1-second crawl delay is respected, and an HTTP 429 response stops requests to that host.

## Development

```bash
python -m unittest discover -s tests -v
python scripts/mcp_e2e.py
```

## License

MIT
