import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ats_jobs import boards as B
from ats_jobs import fetch as F
from ats_jobs import mcp_server as M
from ats_jobs import output as O
from ats_jobs import pro as P
from ats_jobs import search as S
from ats_jobs.cli import main as cli_main

GH = {"jobs": [
    {"id": 1, "title": "Senior Data Engineer", "company_name": "Stripe",
     "location": {"name": "Remote, US"}, "offices": [{"name": "US"}],
     "departments": [{"name": "Data"}], "first_published": "2026-12-10T10:00:00-05:00",
     "updated_at": "2026-12-11T10:00:00-05:00", "absolute_url": "https://stripe.com/jobs/1",
     "content": "&lt;p&gt;Pay range &lt;b&gt;$150,000&lt;/b&gt; - $200,000 per year&lt;/p&gt;"},
    {"id": 2, "title": "Product Designer", "company_name": "Stripe", "location": {"name": "Dublin"},
     "departments": [], "first_published": "2026-12-01T10:00:00Z",
     "absolute_url": "https://stripe.com/jobs/2", "content": "&lt;p&gt;No pay listed&lt;/p&gt;"},
], "meta": {"total": 2}}

LEVER = [
    {"id": "a1", "text": "Backend Engineer", "categories": {"location": "New York, NY", "team": "Dev",
     "allLocations": ["New York, NY"], "commitment": "Full-time"}, "createdAt": 1797523200000,
     "country": "US", "workplaceType": "hybrid", "hostedUrl": "https://jobs.lever.co/palantir/a1",
     "applyUrl": "https://jobs.lever.co/palantir/a1/apply"},
    {"id": "a2", "text": "Data Engineer", "categories": {"location": "Remote", "team": "Data"},
     "createdAt": 1797000000000, "workplaceType": "remote",
     "salaryRange": {"min": 120000, "max": 160000, "currency": "USD", "interval": "per-year-salary"},
     "hostedUrl": "https://jobs.lever.co/palantir/a2", "applyUrl": "https://jobs.lever.co/palantir/a2/apply"},
]

ASHBY = {"jobs": [
    {"id": "n1", "title": "Research Engineer", "department": "Engineering", "location": "San Francisco",
     "secondaryLocations": [{"location": "Remote (US)"}], "workplaceType": "Hybrid", "isRemote": True,
     "publishedAt": "2026-12-09T21:42:33.618+00:00", "jobUrl": "https://jobs.ashbyhq.com/notion/n1",
     "applyUrl": "https://jobs.ashbyhq.com/notion/n1/application", "isListed": True,
     "compensation": {"summaryComponents": [{"compensationType": "Salary", "interval": "1 YEAR",
                      "currencyCode": "USD", "minValue": 180000, "maxValue": 240000}]}},
    {"id": "n2", "title": "Hidden Role", "isListed": False, "location": "X"},
], "apiVersion": "1"}


def rows_all():
    b = lambda ats, slug, name: B.Board(ats, slug, name)
    return (F.parse_greenhouse(GH, b("greenhouse", "stripe", "Stripe"))[1]
            + F.parse_lever(LEVER, b("lever", "palantir", "Palantir"))[1]
            + F.parse_ashby(ASHBY, b("ashby", "notion", "Notion"))[1])


class TestBoards(unittest.TestCase):
    def test_starter_list_spans_six_ats(self):
        ats = {b["ats"] for b in B.STARTER_BOARDS}
        self.assertEqual(ats, {"greenhouse", "lever", "ashby", "workable", "recruitee", "personio"})
        for a in ats:
            self.assertGreaterEqual(sum(1 for b in B.STARTER_BOARDS if b["ats"] == a), 1)
        self.assertTrue(14 <= len(B.STARTER_BOARDS) <= 24)
        self.assertEqual(len(B.parse_boards(None)), len(B.STARTER_BOARDS))

    def test_parse_specs(self):
        self.assertEqual(B.parse_board("stripe"), B.Board("greenhouse", "stripe", "Stripe"))
        self.assertEqual(B.parse_board("Notion").ats, "ashby")
        self.assertEqual(B.parse_board("lever:Zoox"), B.Board("lever", "zoox", "Zoox"))
        self.assertEqual(B.parse_board("lever:someother"), B.Board("lever", "someother"))
        self.assertEqual(B.parse_board("unknownco"), B.Board(None, "unknownco"))
        self.assertEqual(B.parse_board("https://jobs.ashbyhq.com/ramp"), B.Board("ashby", "ramp"))
        self.assertEqual(B.parse_board("https://job-boards.greenhouse.io/figma"), B.Board("greenhouse", "figma"))
        self.assertEqual(B.parse_board("jobs.lever.co/palantir/abc"), B.Board("lever", "palantir"))
        self.assertEqual(B.parse_board("https://apply.workable.com/huggingface/"), B.Board("workable", "huggingface"))
        self.assertEqual(B.parse_board("tether.recruitee.com"), B.Board("recruitee", "tether"))
        self.assertEqual(B.parse_board("https://lenskartcareers.recruitee.com/o/brand-lead"), B.Board("recruitee", "lenskartcareers"))
        self.assertEqual(B.parse_board("https://zollsoft.jobs.personio.de/"), B.Board("personio", "zollsoft"))
        self.assertEqual(B.parse_board("personio:zollsoft"), B.Board("personio", "zollsoft"))
        with self.assertRaises(B.BoardSpecError):
            B.parse_board("workday:acme")
        with self.assertRaises(B.BoardSpecError):
            B.parse_board("https://example.com/careers")

    def test_parse_boards_comma_and_dedupe(self):
        got = B.parse_boards(["stripe, palantir", "stripe"])
        self.assertEqual([b.key for b in got], ["greenhouse:stripe", "lever:palantir"])


class TestParsers(unittest.TestCase):
    def test_greenhouse(self):
        company, rows = F.parse_greenhouse(GH, B.Board("greenhouse", "stripe"))
        self.assertEqual(company, "Stripe")
        r = rows[0]
        self.assertEqual(r["title"], "Senior Data Engineer")
        self.assertEqual(r["location"], "Remote, US | US")
        self.assertTrue(r["remote"])
        self.assertEqual(r["salary"], "USD 150,000–200,000/year")
        self.assertEqual(r["posted_at"], "2026-12-10T15:00:00+00:00")
        self.assertEqual(r["url"], "https://stripe.com/jobs/1")
        self.assertIsNone(rows[1]["salary"])
        self.assertFalse(rows[1]["remote"])

    def test_lever(self):
        _, rows = F.parse_lever(LEVER, B.Board("lever", "palantir", "Palantir"))
        self.assertEqual(rows[0]["company"], "Palantir")
        self.assertEqual(rows[0]["workplaceType"], "hybrid")
        self.assertFalse(rows[0]["remote"])
        self.assertTrue(rows[1]["remote"])
        self.assertEqual(rows[1]["salary"], "USD 120,000–160,000/year")
        self.assertTrue(rows[0]["posted_at"].startswith("2026-"))

    def test_ashby_skips_unlisted_and_normalizes_period(self):
        _, rows = F.parse_ashby(ASHBY, B.Board("ashby", "notion", "Notion"))
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual(r["location"], "San Francisco | Remote (US)")
        self.assertFalse(r["remote"])  # workplaceType Hybrid wins, same as hosted Actor
        self.assertEqual(r["salary"], "USD 180,000–240,000/year")
        self.assertEqual(r["salaryPeriod"], "year")

    def test_field_names_match_hosted_actor(self):
        for r in rows_all():
            for k in ("title", "company", "location", "remote", "salary", "url", "posted_at", "ats"):
                self.assertIn(k, r)
            for k in ("jobUrl", "isRemote", "postedAt", "companySlug", "locations"):
                self.assertIn(k, r)

    def test_bad_payloads(self):
        with self.assertRaises(F.NotFound):
            F.parse_lever({"error": "x"}, B.Board("lever", "x"))
        with self.assertRaises(F.NotFound):
            F.parse_ashby({"oops": 1}, B.Board("ashby", "x"))

    def test_autodetect_tries_next_ats(self):
        calls = []

        def getter(url):
            calls.append(url)
            if "greenhouse" in url:
                raise F.NotFound(url, "board not found (HTTP 404)", 404)
            if "ashby" in url:
                return ASHBY
            raise AssertionError("should not reach lever")
        b, rows = F.fetch_board(B.Board(None, "notion"), getter)
        self.assertEqual(b.ats, "ashby")
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(calls), 2)

    def test_fetch_boards_reports_failures(self):
        def getter(url):
            if "missing" in url:
                raise F.NotFound(url, "board not found (HTTP 404)", 404)
            return GH
        rows, reports = F.fetch_boards([B.Board("greenhouse", "stripe"), B.Board("greenhouse", "missing")], getter=getter)
        self.assertEqual(len(rows), 2)
        self.assertEqual(reports[1]["error"], "board not found (HTTP 404)")


class TestFilters(unittest.TestCase):
    def test_keyword_whole_word(self):
        rows = rows_all()
        got = S.filter_jobs(rows, ["engineer"])
        self.assertEqual({r["title"] for r in got},
                         {"Senior Data Engineer", "Backend Engineer", "Data Engineer", "Research Engineer"})
        self.assertEqual(S.filter_jobs(rows, ["engine"]), [])

    def test_keyword_matches_department_or_team(self):
        got = S.filter_jobs(rows_all(), ["data"])
        self.assertIn("Senior Data Engineer", {r["title"] for r in got})

    def test_location_remote_exclude_and_sort(self):
        rows = rows_all()
        self.assertEqual([r["title"] for r in S.filter_jobs(rows, locations=["dublin"])], ["Product Designer"])
        self.assertEqual({r["title"] for r in S.filter_jobs(rows, remote_only=True)},
                         {"Senior Data Engineer", "Data Engineer"})
        self.assertNotIn("Senior Data Engineer", {r["title"] for r in S.filter_jobs(rows, exclude=["senior"])})
        dates = [r["posted_at"] for r in S.filter_jobs(rows)]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_dedupe(self):
        rows = rows_all()
        self.assertEqual(len(S.dedupe(rows + rows)), len(rows))


class TestOutput(unittest.TestCase):
    def test_formats(self):
        rows = rows_all()
        t = O.to_table(rows)
        self.assertIn("title", t.splitlines()[0])
        self.assertIn("https://stripe.com/jobs/1", t)
        self.assertEqual(len(json.loads(O.to_json(rows))), len(rows))
        csv_lines = O.to_csv(rows).splitlines()
        self.assertEqual(csv_lines[0], "title,company,location,remote,salary,url,posted_at,ats")
        self.assertEqual(len(csv_lines), len(rows) + 1)
        self.assertEqual(O.to_table([]), "(no matching jobs)")


class TestPro(unittest.TestCase):
    def test_build_actor_input(self):
        inp = P.build_actor_input(["data engineer"], "London, Berlin", True, 10, ["intern"], 7)
        self.assertEqual(inp, {"keywords": ["data engineer"], "locations": ["London", "Berlin"], "remoteOnly": True,
                               "maxResults": 10, "excludeKeywords": ["intern"], "postedWithinDays": 7})
        self.assertEqual(P.build_actor_input(limit=0)["maxResults"], 1)

    def test_no_token_guidance_without_network(self):
        def boom(*a, **k):
            raise AssertionError("network must not be used")
        res = P.search_all(["engineer"], env={}, transport=boom)
        self.assertFalse(res["ok"])
        self.assertTrue(res["needsToken"])
        self.assertIn("https://apify.com/hiringdata-io/ats-job-search", res["message"])
        self.assertIn("$0.004", res["message"])

    def test_dry_run_never_sends(self):
        def boom(*a, **k):
            raise AssertionError("network must not be used")
        res = P.search_all(["engineer"], remote_only=True, limit=5, dry_run=True, env={}, transport=boom)
        self.assertTrue(res["dryRun"])
        self.assertEqual(res["body"]["maxResults"], 5)
        self.assertIn("hiringdata-io~ats-job-search", res["url"])
        self.assertNotIn("secret", json.dumps(res))

    def test_request_uses_bearer_header_and_maps_rows(self):
        seen = {}

        def fake_transport(req, timeout):
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            seen["body"] = json.loads(req.data.decode())
            return json.dumps([{"title": "Data Engineer", "company": "Motive", "ats": "greenhouse",
                                "jobUrl": "https://x/1", "isRemote": True, "postedAt": "2026-12-15T00:00:00+00:00",
                                "salaryMin": 150000, "salaryMax": 200000, "salaryCurrency": "USD",
                                "salaryPeriod": "year"}]).encode()
        res = P.search_all(["data engineer"], limit=1, env={"APIFY_TOKEN": "fake-test-token"}, transport=fake_transport)
        self.assertTrue(res["ok"])
        self.assertTrue(seen["url"].startswith("https://api.apify.com/v2/acts/hiringdata-io~ats-job-search/run-sync-get-dataset-items"))
        self.assertNotIn("fake-test-token", seen["url"])
        self.assertEqual(seen["auth"], "Bearer fake-test-token")
        self.assertEqual(seen["body"]["keywords"], ["data engineer"])
        r = res["rows"][0]
        self.assertEqual((r["remote"], r["url"], r["salary"]), (True, "https://x/1", "USD 150,000–200,000/year"))
        self.assertEqual(res["estimatedCostUsd"], 0.004)
        self.assertNotIn("fake-test-token", json.dumps(res))

    def test_cli_all_boards_without_token(self):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch("sys.stderr", err):
            os.environ.pop("APIFY_TOKEN", None)
            code = cli_main(["search", "engineer", "--all-boards"])
        self.assertEqual(code, 2)
        self.assertIn("APIFY_TOKEN is not set", err.getvalue())


class TestMcp(unittest.TestCase):
    def test_initialize_and_notification(self):
        r = M.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(r["result"]["protocolVersion"], "2024-11-05")
        self.assertIn("tools", r["result"]["capabilities"])
        r = M.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
        self.assertEqual(r["result"]["protocolVersion"], M.DEFAULT_PROTOCOL)
        self.assertIsNone(M.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_tools_list(self):
        r = M.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual([t["name"] for t in r["result"]["tools"]],
                         ["list_starter_boards", "search_company_jobs", "search_all_jobs"])
        for t in r["result"]["tools"]:
            self.assertEqual(t["inputSchema"]["type"], "object")

    def test_search_company_jobs_with_fake_fetch(self):
        fake_rows = rows_all()
        with mock.patch.object(M, "fetch_boards", return_value=(fake_rows, [{"board": "x", "jobs": len(fake_rows)}])):
            r = M.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                          "params": {"name": "search_company_jobs", "arguments": {"keywords": ["engineer"], "limit": 2}}})
        sc = r["result"]["structuredContent"]
        self.assertEqual(sc["matched"], 4)
        self.assertEqual(sc["returned"], 2)
        self.assertEqual(set(sc["jobs"][0]), set(M.COMPACT_FIELDS))

    def test_search_all_jobs_without_token(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("APIFY_TOKEN", None)
            r = M.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                          "params": {"name": "search_all_jobs", "arguments": {}}})
        self.assertTrue(r["result"]["structuredContent"]["needsToken"])

    def test_unknown_method_and_tool(self):
        self.assertEqual(M.handle({"jsonrpc": "2.0", "id": 5, "method": "nope"})["error"]["code"], -32601)
        self.assertEqual(M.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                                   "params": {"name": "nope"}})["error"]["code"], -32602)

    def test_serve_loop_parse_error(self):
        out = io.StringIO()
        M.serve(io.StringIO('not json\n{"jsonrpc":"2.0","id":9,"method":"ping"}\n'), out)
        lines = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual(lines[0]["error"]["code"], -32700)
        self.assertEqual(lines[1], {"jsonrpc": "2.0", "id": 9, "result": {}})


WORKABLE = {"name": "Hugging Face", "jobs": [
    {"title": "Open-Source Machine Learning Engineer - EMEA Remote", "shortcode": "81B46579FE",
     "employment_type": "Full-time", "telecommuting": True, "department": "Open Source", "function": "Engineering",
     "url": "https://apply.workable.com/j/81B46579FE", "application_url": "https://apply.workable.com/j/81B46579FE/apply",
     "published_on": "2026-05-29", "created_at": "2026-05-29", "country": "France", "city": "Paris",
     "locations": [{"country": "France", "city": "Paris", "region": "Ile-de-France", "hidden": False}]},
    {"title": "Account Executive", "shortcode": "AAAA", "telecommuting": False, "published_on": "2026-06-01",
     "country": "United States", "city": "New York", "state": "NY", "locations": [],
     "url": "https://apply.workable.com/j/AAAA"},
]}

RECRUITEE = {"offers": [
    {"id": 77, "title": "AI Researcher", "company_name": "Tether Operations Limited", "department": "Research",
     "remote": True, "hybrid": False, "on_site": False, "location": "Remote job",
     "locations": [{"name": "Remote job"}], "country_code": "CH", "employment_type_code": "fulltime_permanent",
     "published_at": "2026-12-17 14:56:34 UTC", "updated_at": "2026-12-17 15:03:36 UTC",
     "careers_url": "https://tether.recruitee.com/o/ai-researcher", "careers_apply_url": "https://tether.recruitee.com/o/ai-researcher/c/new",
     "salary": {"min": "90000", "max": "120000", "currency": "EUR", "period": "year"}},
]}

PERSONIO = """<?xml version="1.0" encoding="UTF-8"?>
<workzag-jobs>
<position>
    <id>2901011</id>
    <subcompany>1KOMMA5 Technology GmbH</subcompany>
    <office>Hamburg</office>
    <additionalOffices><office>Berlin</office></additionalOffices>
    <department>Logistik</department>
    <recruitingCategory>Holding</recruitingCategory>
    <name>(Junior) Operations Manager Supply Chain (m/w/d)</name>
    <jobDescriptions><jobDescription><name>x</name><value>&lt;p&gt;Gehalt 45.000 - 55.000&lt;/p&gt;</value></jobDescription></jobDescriptions>
    <employmentType>permanent</employmentType>
    <schedule>full-time</schedule>
    <createdAt>2026-11-23T13:38:05+00:00</createdAt>
</position>
</workzag-jobs>
"""


class TestNewAtsParsers(unittest.TestCase):
    def test_workable(self):
        company, rows = F.parse_workable(WORKABLE, B.Board("workable", "huggingface"))
        self.assertEqual(company, "Hugging Face")
        self.assertEqual(len(rows), 2)
        r = rows[0]
        self.assertEqual(r["company"], "Hugging Face")
        self.assertEqual(r["location"], "Paris, Ile-de-France, France")
        self.assertTrue(r["remote"])
        self.assertEqual(r["posted_at"], "2026-05-29T00:00:00+00:00")
        self.assertEqual(r["jobId"], "81B46579FE")
        self.assertEqual(rows[1]["location"], "New York, NY, United States")
        self.assertEqual(r["boardUrl"], "https://apply.workable.com/huggingface")

    def test_recruitee(self):
        company, rows = F.parse_recruitee(RECRUITEE, B.Board("recruitee", "tether"))
        self.assertEqual(company, "Tether Operations Limited")
        r = rows[0]
        self.assertEqual(r["company"], "Tether Operations Limited")
        self.assertTrue(r["remote"])
        self.assertEqual(r["workplaceType"], "remote")
        self.assertEqual(r["salary"], "EUR 90,000–120,000/year")
        self.assertEqual(r["posted_at"], "2026-12-17T14:56:34+00:00")
        self.assertEqual(r["url"], "https://tether.recruitee.com/o/ai-researcher")

    def test_personio(self):
        company, rows = F.parse_personio(PERSONIO, B.Board("personio", "someboard"))
        self.assertEqual(company, "1KOMMA5 Technology GmbH")
        r = rows[0]
        self.assertEqual(r["company"], "1KOMMA5 Technology GmbH")  # single shared subcompany
        self.assertEqual(r["location"], "Hamburg | Berlin")
        self.assertEqual(r["employmentType"], "permanent / full-time")
        self.assertEqual(r["url"], "https://someboard.jobs.personio.de/job/2901011")
        self.assertEqual(r["posted_at"], "2026-11-23T13:38:05+00:00")
        _, rows2 = F.parse_personio(PERSONIO, B.Board("personio", "1komma5grad", "1KOMMA5°"))
        self.assertEqual(rows2[0]["company"], "1KOMMA5°")  # starter name wins over subcompany

    def test_personio_rejects_non_personio(self):
        with self.assertRaises(F.NotFound):
            F.parse_personio("<html>not found</html>", B.Board("personio", "x"))
        with self.assertRaises(F.NotFound):
            F.parse_workable({"error": 1}, B.Board("workable", "x"))
        with self.assertRaises(F.NotFound):
            F.parse_recruitee([], B.Board("recruitee", "x"))

    def test_autodetect_reaches_new_ats(self):
        def getter(url):
            if "recruitee" in url and "tether" in url:
                return RECRUITEE
            if "personio" in url:
                return PERSONIO
            raise F.NotFound(url, "board not found (HTTP 404)", 404)
        b, rows = F.fetch_board(B.Board(None, "tether"), getter)
        self.assertEqual(b.ats, "recruitee")
        self.assertEqual(rows[0]["ats"], "recruitee")
        b, rows = F.fetch_board(B.Board(None, "someboard"), getter)
        self.assertEqual(b.ats, "personio")

    def test_fetch_boards_covers_six_ats(self):
        payloads = {"greenhouse": GH, "lever": LEVER, "ashby": ASHBY, "workable": WORKABLE,
                    "recruitee": RECRUITEE, "personio": PERSONIO}

        def getter(url):
            for k in payloads:
                if k in url:
                    return payloads[k]
        boards = [B.Board(a, "x") for a in payloads]
        rows, reports = F.fetch_boards(boards, getter=getter)
        self.assertEqual({r["ats"] for r in rows}, set(payloads))
        self.assertTrue(all("error" not in rep for rep in reports))
        for r in rows:
            for k in ("title", "company", "location", "remote", "salary", "url", "posted_at", "ats"):
                self.assertIn(k, r)


class TestCompanyNames(unittest.TestCase):
    def test_pretty_slug(self):
        self.assertEqual(F.pretty_slug("blue-bottle-careers"), "Blue Bottle")
        self.assertEqual(F.pretty_slug("acme_jobs"), "Acme")
        self.assertEqual(F.pretty_slug("acme-2"), "Acme")
        self.assertEqual(F.pretty_slug("arsipa"), "Arsipa")
        self.assertEqual(F.pretty_slug("1komma5grad"), "1komma5grad")
        self.assertEqual(F.pretty_slug("IBM"), "IBM")

    def test_api_name_then_starter_name_then_pretty_slug(self):
        _, rows = F.parse_greenhouse(GH, B.Board("greenhouse", "stripe", "Starter Name"))
        self.assertEqual(rows[0]["company"], "Stripe")
        _, rows = F.parse_lever(LEVER, B.Board("lever", "palantir", "Palantir"))
        self.assertEqual(rows[0]["company"], "Palantir")
        _, rows = F.parse_lever(LEVER, B.Board("lever", "blue-bottle-careers"))
        self.assertEqual(rows[0]["company"], "Blue Bottle")
        _, rows = F.parse_ashby(ASHBY, B.Board("ashby", "some_startup"))
        self.assertEqual(rows[0]["company"], "Some Startup")


if __name__ == "__main__":
    unittest.main(verbosity=2)
