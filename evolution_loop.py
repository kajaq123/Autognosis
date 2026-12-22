"""Continuous, open-ended improvement loop for the lab worktree.

Starts one 4-agent swarm run, waits for it to end, then starts another.
There is no target metric and no final condition - it runs until stopped.
Stop with: touch ~/free-swarm/evolution.stop
"""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API = "http://127.0.0.1:8777"
STOP_FILE = ROOT / "evolution.stop"
STATE_FILE = ROOT / "evolution_state.json"

TASK = """Continuous improvement experiment. Work ONLY in /home/kamil/llm-swarm-harness-lab (git branch lab/evolution). Never touch /home/kamil/llm-swarm-harness (production). No sudo and no privilege escalation.

This run has no finish line and no measurable target. Your standing objective is to make this LLM swarm harness the best it can be, by your own judgement. Read ISSUES.md and SPEC.md in the lab repo, inspect the code and tests, then choose whatever improvement you judge most valuable: a missing feature, a bug, a test gap, performance, documentation, or a new idea you think the harness needs. You are free to decide.

Rules:
- You have no assigned role. Decide among yourselves how to split the work.
- Use the lab worktree only. Commit each coherent change to lab/evolution with a clear message.
- Keep the test suite green (python3 -m pytest -q). Add tests for new behaviour.
- Use all available local resources: both GPU endpoints, the tool sandbox, and the files already in the repo. Do not install system packages.
- Update ISSUES.md with anything you discover, including ideas you did not implement.
- When you judge this iteration done, call finish() with a short summary of what changed. A new iteration will start automatically.

Do not wait for further instructions."""
req = urllib.request.Request


def get(path: str) -> dict:
    with urllib.request.urlopen(API + path, timeout=10) as r:
        return json.load(r)


def post(path: str, data: dict) -> dict:
    r = req(API + path, data=json.dumps(data).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(r, timeout=10) as resp:
        return json.load(resp)


def write_state(**fields) -> None:
    cur = {}
    if STATE_FILE.exists():
        try:
            cur = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            cur = {}
    cur.update(fields)
    STATE_FILE.write_text(json.dumps(cur, indent=2), encoding="utf-8")


def main() -> None:
    write_state(running=True, iterations=0, last_start=None, last_end=None)
    print("evolution loop started", flush=True)
    while True:
        if STOP_FILE.exists():
            write_state(running=False)
            print("stop file found - exiting", flush=True)
            return
        try:
            state = get("/api/state").get("state", {})
        except Exception as exc:
            print(f"poll error: {exc}", flush=True)
            time.sleep(20)
            continue

        if state.get("status") != "running":
            try:
                post("/api/task", {"task": TASK, "role_prompt": ""})
                post("/api/start", {})
                cur = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                n = int(cur.get("iterations", 0)) + 1
                write_state(iterations=n, last_start=time.time(), running=True)
                print(f"iteration {n} started", flush=True)
            except Exception as exc:
                print(f"start error: {exc}", flush=True)
        time.sleep(30)


if __name__ == "__main__":
    main()
