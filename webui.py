"""Web monitor for the role-free swarm. Run: python webui.py"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

import harness

app = FastAPI(title="Free Swarm Monitor")
STATIC = Path(__file__).resolve().parent / "static"


def _read_events(limit: int = 500) -> list:
    if not harness.EVENTS.exists():
        return []
    out = []
    for line in harness.EVENTS.read_text(encoding="utf-8", errors="ignore").splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except Exception:
            pass
    return out


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/state")
def api_state():
    memories = {}
    for p in sorted(harness.MEMROOT.glob("*.jsonl")):
        lines = [
            json.loads(l)
            for l in p.read_text(encoding="utf-8", errors="ignore").splitlines()
            if l.strip()
        ]
        memories[p.stem] = lines[-12:]

    files = []
    for p in sorted(harness.DELIVERABLE.rglob("*")):
        if ".git" in p.parts:
            continue
        if p.is_file():
            files.append(str(p.relative_to(harness.DELIVERABLE)))

    issues = ""
    f = harness.DELIVERABLE / "ISSUES.md"
    if f.exists():
        issues = f.read_text(encoding="utf-8", errors="ignore")[:30000]

    agents = {}
    for ev in _read_events(2000):
        if ev.get("kind") == "agent_online" and ev.get("agent"):
            agents.setdefault(ev["agent"], {"endpoint": ev.get("endpoint"), "calls": 0, "tokens": 0})
        if ev.get("kind") == "tool_call" and ev.get("agent"):
            agents.setdefault(ev["agent"], {"endpoint": "?", "calls": 0, "tokens": 0})
            agents[ev["agent"]]["calls"] += 1
        if ev.get("kind") == "usage" and ev.get("agent"):
            agents.setdefault(ev["agent"], {"endpoint": "?", "calls": 0, "tokens": 0})
            u = ev.get("usage") or {}
            if isinstance(u, dict):
                for k in ("total_tokens", "completion_tokens", "prompt_tokens"):
                    if isinstance(u.get(k), (int, float)):
                        agents[ev["agent"]]["tokens"] += int(u[k])

    return {
        "state": harness.get_state(),
        "events": _read_events(),
        "memories": memories,
        "files": files[:300],
        "issues": issues,
        "agents": agents,
        "endpoints": harness.CONFIG["endpoints"],
        "num_agents": harness.CONFIG["num_agents"],
    }


@app.post("/api/task")
async def api_task(req: Request):
    d = await req.json()
    harness.set_state(
        pending_task=str(d.get("task", "")).strip(),
        pending_role_prompt=str(d.get("role_prompt", "")).strip(),
    )
    return {"ok": True}


@app.post("/api/start")
def api_start():
    s = harness.get_state()
    if s.get("status") == "running":
        return JSONResponse({"ok": False, "error": "already running"}, status_code=409)
    task = s.get("pending_task") or harness.CONFIG["default_task"]
    role = s.get("pending_role_prompt", "")
    # per-run event log and memory: keep history in dated files
    if harness.EVENTS.exists():
        stamp = time.strftime("%Y%m%dT%H%M%S")
        harness.EVENTS.replace(harness.EVENTS.with_name(f"events-{stamp}.jsonl"))
    harness.EVENTS.touch()
    threading.Thread(target=harness.run_swarm, args=(task, role), daemon=True).start()
    return {"ok": True, "task": task, "role_prompt": role}


@app.post("/api/stop")
def api_stop():
    harness.set_state(stop_requested=True)
    harness.emit("stop_requested", agent=None)
    return {"ok": True}


@app.get("/api/health")
def health():
    return {"ok": True, "service": "free-swarm-monitor"}


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=harness.CONFIG["ui"]["host"],
        port=harness.CONFIG["ui"]["port"],
        log_level="warning",
    )
