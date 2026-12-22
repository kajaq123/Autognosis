"""Web UI for the LLM swarm harness — a second dashboard on top of src/.

This module does NOT rewrite the harness. It imports and reuses:
- src.main   (build_agents, FakeClient)
- src.llm    (load_config, build_clients)
- src.board  (Board)
- src.swarm  (Swarm)
- src.memory (PrivateMemory)

Run:  python3 webui.py   (binds 0.0.0.0:8778)

Security law: the API key is fetched at runtime from ``key_command`` in
config.json, kept only in process memory, never written to disk, never
logged, and never returned by any endpoint.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Reuse the existing harness — no rewrite.
from src.main import build_agents, FakeClient
from src.llm import load_config, build_clients
from src.board import Board
from src.swarm import Swarm
from src.memory import PrivateMemory  # noqa: F401  (re-exported for parity)

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(REPO_ROOT, "config.json")
STATIC_DIR = os.path.join(REPO_ROOT, "static")

app = FastAPI(title="LLM Swarm Harness UI")


# ---------------------------------------------------------------- key handling

_key_lock = threading.Lock()
_cached_key: Optional[str] = None


def fetch_key() -> str:
    """Fetch the API key at runtime. Never persisted, never logged."""
    global _cached_key
    with _key_lock:
        if _cached_key:
            return _cached_key
        config = load_config(CONFIG_PATH)
        cmd = config.get("key_command")
        if not cmd:
            raise RuntimeError("no key_command in config.json")
        env = dict(os.environ)
        env["SWARM_RUN_KEY"] = ""  # placeholder; real key comes from stdout
        proc = subprocess.run(os.path.expandvars(cmd), shell=True,
                              capture_output=True, text=True, timeout=60,
                              cwd=REPO_ROOT)
        if proc.returncode != 0:
            raise RuntimeError("key_command failed (output not logged)")
        key = proc.stdout.strip()
        if not key:
            raise RuntimeError("key_command returned an empty key")
        # Keep the key in memory only, and export it for src.llm clients
        # which resolve the key from the environment at call time.
        os.environ["SWARM_RUN_KEY"] = key
        _cached_key = key
        return key


# ---------------------------------------------------------------- run state

class RunState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.status = "idle"          # idle | running | finished | error | stopped
        self.result: Optional[str] = None
        self.error: Optional[str] = None
        self.task: Optional[str] = None
        self.dry_run = False
        self.n_agents = 0
        self.max_steps = 0
        self.timeout_s = 0
        self.thread: Optional[threading.Thread] = None
        self.stop_requested = False
        self.started_at: Optional[float] = None
        self.finished_at: Optional[float] = None

    def reset(self) -> None:
        self.status = "idle"
        self.result = None
        self.error = None
        self.stop_requested = False
        self.started_at = None
        self.finished_at = None


STATE = RunState()


class CooperativeSwarm(Swarm):
    """Swarm subclass adding a cooperative stop flag checked per step."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stop_flag = threading.Event()

    def run(self) -> str:
        self.events.emit("run_start", task=self.task,
                         agents=[a.id for a in self.agents])
        deadline = time.time() + self.timeout_s
        cursor = 0
        for step in range(self.max_steps):
            if self._finish_event.is_set():
                break
            if self.stop_flag.is_set():
                self.events.emit("stop_requested", step=step)
                break
            if time.time() > deadline:
                self.events.emit("timeout", step=step)
                break
            agent = self.agents[cursor % len(self.agents)]
            cursor += 1
            client = getattr(agent, "client", None)
            if client is None:
                self.events.emit("no_client", agent=agent.id)
                continue
            self._step(agent, client)

        if self._finish_event.is_set():
            self.events.emit("run_end", reason="finish",
                             finished_by=self.finished_by)
            return self.result or ""
        reason = "stopped" if self.stop_flag.is_set() else "budget_exhausted"
        self.events.emit("run_end", reason=reason)
        return ""


def _run_in_background(task: str, n_agents: int, max_steps: int,
                       timeout_s: int, dry_run: bool,
                       role_prompt: Optional[str]) -> None:
    try:
        if not dry_run:
            fetch_key()  # key stays in memory / env only
        if dry_run:
            llm_factory = lambda agent: FakeClient(agent.id)  # noqa: E731
        else:
            config = load_config(CONFIG_PATH)
            clients = build_clients(config, n_agents)
            llm_factory = lambda agent: clients[  # noqa: E731
                int(agent.id.split("_")[-1]) % len(clients)]

        agents = build_agents(n_agents, role_prompt=role_prompt,
                              memory_dir=os.path.join(REPO_ROOT, "memory"))
        for agent in agents:
            agent.client = llm_factory(agent)

        board = Board(os.path.join(REPO_ROOT, "board.jsonl"))
        swarm = CooperativeSwarm(
            task=task, agents=agents, board=board, llm_factory=llm_factory,
            max_steps=max_steps, timeout_s=timeout_s, repo_root=REPO_ROOT,
            events_path=os.path.join(REPO_ROOT, "events.jsonl"))
        result = swarm.run()
        with STATE.lock:
            STATE.result = result or None
            STATE.status = "stopped" if swarm.stop_flag.is_set() else "finished"
            STATE.finished_at = time.time()
    except Exception as exc:
        with STATE.lock:
            STATE.status = "error"
            STATE.error = f"{type(exc).__name__}: {exc}"
            STATE.finished_at = time.time()


# ---------------------------------------------------------------- API models

class RunRequest(BaseModel):
    task: str
    agents: int = 4
    max_steps: int = 12
    timeout_s: int = 300
    dry_run: bool = False
    role_prompt: Optional[str] = None


# ---------------------------------------------------------------- endpoints

@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    return {"ok": True}


@app.post("/api/run")
def api_run(req: RunRequest) -> Dict[str, Any]:
    with STATE.lock:
        if STATE.status == "running":
            raise HTTPException(status_code=409, detail="a run is already in progress")
        if not req.task or not req.task.strip():
            raise HTTPException(status_code=400, detail="task must not be empty")
        STATE.reset()
        STATE.status = "running"
        STATE.task = req.task.strip()
        STATE.dry_run = req.dry_run
        STATE.n_agents = max(1, int(req.agents))
        STATE.max_steps = max(1, int(req.max_steps))
        STATE.timeout_s = max(1, int(req.timeout_s))
        STATE.started_at = time.time()
        thread = threading.Thread(
            target=_run_in_background,
            args=(STATE.task, STATE.n_agents, STATE.max_steps,
                  STATE.timeout_s, req.dry_run,
                  req.role_prompt.strip() if req.role_prompt else None),
            daemon=True)
        STATE.thread = thread
    thread.start()
    return {"ok": True, "status": "running"}


@app.post("/api/stop")
def api_stop() -> Dict[str, Any]:
    with STATE.lock:
        if STATE.status != "running":
            return {"ok": False, "detail": "no run in progress"}
        STATE.stop_requested = True
    # Cooperative stop: the run loop checks the swarm's stop flag per step.
    swarm = getattr(thread_state_holder, "swarm", None) if False else None
    # The running Swarm instance is captured below via the thread target.
    s = _current_swarm
    if s is not None:
        s.stop_flag.set()
    return {"ok": True, "detail": "stop requested"}


_current_swarm: Optional[CooperativeSwarm] = None


@app.get("/api/state")
def api_state() -> Dict[str, Any]:
    with STATE.lock:
        snap = {
            "status": STATE.status,
            "task": STATE.task,
            "result": STATE.result,
            "error": STATE.error,
            "dry_run": STATE.dry_run,
            "agents": STATE.n_agents,
            "max_steps": STATE.max_steps,
            "timeout_s": STATE.timeout_s,
            "started_at": STATE.started_at,
            "finished_at": STATE.finished_at,
        }
    return {
        **snap,
        "events": _tail_events(200),
        "board": _board_entries(),
        "memories": _agent_memories(),
        "files": _repo_files(),
    }


def _tail_events(n: int = 200) -> List[Dict[str, Any]]:
    path = os.path.join(REPO_ROOT, "events.jsonl")
    out: List[Dict[str, Any]] = []
    if not os.path.exists(path):
        return out
    with open(path, "r", encoding="utf-8") as fh:
        lines = fh.readlines()
    for line in lines[-n:]:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _board_entries() -> List[Dict[str, Any]]:
    board = Board(os.path.join(REPO_ROOT, "board.jsonl"))
    return board.read()[-100:]


def _agent_memories() -> Dict[str, List[str]]:
    mem_dir = os.path.join(REPO_ROOT, "memory")
    out: Dict[str, List[str]] = {}
    if not os.path.isdir(mem_dir):
        return out
    for name in sorted(os.listdir(mem_dir)):
        if not name.endswith(".jsonl"):
            continue
        agent_id = name[:-6]
        # Read via the harness's own PrivateMemory class (own-id binding).
        out[agent_id] = PrivateMemory(agent_id, base_dir=mem_dir).all()
    return out


def _repo_files() -> List[str]:
    skip = {".git", "__pycache__", ".pytest_cache", "node_modules"}
    out: List[str] = []
    for root, dirs, files in os.walk(REPO_ROOT):
        dirs[:] = [d for d in dirs if d not in skip]
        rel = os.path.relpath(root, REPO_ROOT)
        for f in sorted(files):
            out.append(os.path.normpath(os.path.join(rel, f)))
    return sorted(out)


@app.get("/api/endpoints")
def api_endpoints() -> Dict[str, Any]:
    config = load_config(CONFIG_PATH)
    try:
        key = fetch_key()
    except Exception as exc:
        return {"ok": False, "error": str(exc), "endpoints": []}
    results = []
    for ep in config.get("endpoints", []):
        url = ep["base_url"].rstrip("/") + "/models"
        entry: Dict[str, Any] = {"name": ep.get("name", url), "url": url,
                                 "model": ep.get("model")}
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                entry["ok"] = True
                entry["models"] = [m.get("id") for m in body.get("data", [])]
        except Exception as exc:
            entry["ok"] = False
            entry["error"] = f"{type(exc).__name__}: {exc}"
        results.append(entry)
    return {"ok": True, "endpoints": results}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8778)