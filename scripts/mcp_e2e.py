#!/usr/bin/env python3
"""End-to-end MCP check: spawn `ats-jobs mcp`, speak JSON-RPC over stdio, save the transcript."""
import json, os, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
env = dict(os.environ)
env.pop("APIFY_TOKEN", None)  # prove the free path and the no-token guidance; never print token values

proc = subprocess.Popen([sys.executable, "-m", "ats_jobs", "mcp"], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env, cwd=ROOT)
transcript = []

def send(msg):
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    transcript.append({"direction": "client -> server", "message": msg})

def recv():
    line = proc.stdout.readline()
    resp = json.loads(line)
    transcript.append({"direction": "server -> client", "message": resp})
    return resp

t0 = time.monotonic()
send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
      "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                 "clientInfo": {"name": "ats-jobs-e2e-test", "version": "1.0"}}})
init = recv()
send({"jsonrpc": "2.0", "method": "notifications/initialized"})
send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
tools = recv()
send({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})  # sanity: still responsive after notification
tools2 = recv()
send({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
      "params": {"name": "list_starter_boards", "arguments": {}}})
starter = recv()
send({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
      "params": {"name": "search_company_jobs",
                 "arguments": {"keywords": ["engineer"], "boards": ["stripe", "palantir", "notion"], "limit": 8}}})
search = recv()
send({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
      "params": {"name": "search_all_jobs", "arguments": {"keywords": ["data engineer"], "limit": 5}}})
pro = recv()
send({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
      "params": {"name": "search_all_jobs", "arguments": {"keywords": ["data engineer"], "remoteOnly": True, "limit": 5, "dryRun": True}}})
dry = recv()
send({"jsonrpc": "2.0", "id": 8, "method": "ping"})
ping = recv()
proc.stdin.close()
proc.wait(timeout=10)
elapsed = time.monotonic() - t0

checks = {
    "initialize ok": init["result"]["serverInfo"]["name"] == "ats-jobs",
    "tools/list returns 3 tools": [t["name"] for t in tools["result"]["tools"]] == ["list_starter_boards", "search_company_jobs", "search_all_jobs"],
    "notification produced no response (next id matched)": tools2["id"] == 3,
    "list_starter_boards ok": starter["result"]["structuredContent"]["count"] >= 10,
    "search_company_jobs returned jobs": search["result"]["structuredContent"]["returned"] > 0 and not search["result"].get("isError"),
    "search_all_jobs without token gives guidance": pro["result"]["structuredContent"].get("needsToken") is True,
    "search_all_jobs dryRun builds request": dry["result"]["structuredContent"].get("dryRun") is True,
    "ping ok": ping["result"] == {},
    "server exited cleanly": proc.returncode == 0,
}
out = {"elapsedSeconds": round(elapsed, 2), "checks": checks, "transcript": transcript}
with open(os.path.join(ROOT, "mcp_e2e.json"), "w") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print(json.dumps({"elapsedSeconds": out["elapsedSeconds"], "checks": checks}, indent=2))
sc = search["result"]["structuredContent"]
print(json.dumps({k: sc[k] for k in ("mode", "cost", "boardsFetched", "openJobsScanned", "matched", "returned", "seconds", "boards")}, ensure_ascii=False, indent=2))
for j in sc["jobs"]:
    print(" -", j["ats"], "|", j["company"], "|", j["title"], "|", j["location"], "|", j["posted_at"])
print("starter boards:", starter["result"]["structuredContent"]["count"])
print("pro no-token message:\n" + pro["result"]["structuredContent"]["message"])
print("dry run:", json.dumps(dry["result"]["structuredContent"], ensure_ascii=False))
sys.exit(0 if all(checks.values()) else 1)
