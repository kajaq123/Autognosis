# Issues and TODOs — single lookup file

> All issues, TODOs and open questions are recorded here.
> Format: `## [ID] Title` + description + `Status: open|in-progress|done`.

## [I-001] Role-free core in `src/`
Implemented `src/agent.py`, `src/swarm.py`, `src/main.py`, `src/board.py`,
`src/tools.py`, `src/llm.py`, `src/memory.py`. An agent defaults to `role=None`;
a role appears only through the user's `--role-prompt`.
Status: done

## [I-002] Private memory per agent
`PrivateMemory` writes to `<base_dir>/<agent_id>.jsonl`. No method accepts
`agent_id` or `path` — there is no API for reading another agent's memory.
The file is created on construction; persistence across runs is preserved.
Status: done

## [I-003] Leaderless coordination
Messages plus an append-only `Board` with monotonic `seq`. No leader and no
fixed order. The first run recorded 23 messages and 21 broadcasts.
Status: done

## [I-004] Roles only from the user
`role_prompt` from outside is the only exception (`Agent.role_prompt`).
`test_no_hardcoded_role_or_persona_in_source` and
`test_agent_role_is_none_by_default` pass. Roles are not persisted as a
permanent agent identity.
Status: done

## [I-005] Endpoints and key from config
`config.example.json` + `src/llm.py`: `base_url`/`model` from the file, key from
an environment variable at runtime, never from disk and never logged.
Status: done

## [I-006] Tests
`python3 -m pytest -q` → **63 passed**. Covers: no roles, memory isolation,
`finish()`, path sandbox, messages, board, config, key handling.
Status: done

## [I-007] Compare against a single agent
Still unmeasured: does a 4-agent run beat one agent on the same task?
A baseline is needed (analogous to ADR-003 in the older project).
Status: open

## [I-008] Link the GitHub account
The repo is local on z440 (`/home/kamil/llm-swarm-harness`). The user will link
the account later — add a remote without rewriting commit history.
Status: open

## [I-009] Web monitor
The harness itself has a CLI (`python3 -m src.main`). The separate swarm monitor
runs at `http://192.168.188.45:8777` (orchestrator in `~/free-swarm`).
Status: done

---

## Run log (facts from `events.jsonl`)

| Run | Duration | Result | What happened |
|---|---|---|---|
| 1 | 1642 s | `success=false` (1500 s timeout) | 4 agents on GPU0+GPU1, 150 tool calls, 20 file writes, 16 Python runs, 23 messages. Produced `src/*.py` modules and tests. Did not commit in time. |
| 2 | 510 s | `success=true` | 4 agents, 96 tool calls. Fixed 4 defects, 63/63 tests pass, commit `83f3e7e`. |

**Independent verification (after run 2):** `python3 -m pytest -q` → 63 passed;
`python3 -m src.main "verify the harness works offline" --dry-run` → `RESULT: fake answer from agent_0`, rc=0;
`git status --short` → clean.

## I-010: Swarm ignores llm_factory; client wiring duplicated in main.py/webui.py

Swarm.__init__ accepts llm_factory but never uses it; run() requires agent.client to be pre-attached. Both main.py and webui.py duplicate the wiring loop. Fix: lazily create/cache clients via llm_factory(agent) inside run(). Assigned to agent_15 (in-progress).

## I-011: Stateless agent steps — no conversation history

Every _step() rebuilds the prompt from scratch; an agent cannot build on its previous replies or see its own last tool result. Only private memory persists. Fix: per-agent conversation history with a length cap. Assigned to agent_15 (in-progress).

## I-012: webui.py api_stop has dead code and duplicated run loop

api_stop contains a dead line referencing undefined `thread_state_holder` (guarded by `if False`), and CooperativeSwarm duplicates Swarm.run() entirely. Cleanup: remove dead line; reduce CooperativeSwarm to a minimal stop-flag hook once Swarm.run() supports it (coordinate with agent_15's lazy-client change).

## I-013: No run summary / final-state observability beyond events.jsonl

When a run ends (finish or budget), nothing concise is recorded about what was accomplished. Idea: a `run_summary` tool any agent may call before finish() to post a structured summary to the board + emit a `run_summary` event; webui can surface it. Being implemented by me this iteration.

## I-010: Swarm.run() ignores llm_factory; requires pre-attached agent.client

Swarm.__init__ accepts llm_factory but never uses it; run() only acts on agents that already have .client set. main.py and webui.py both duplicate the wiring (zip + llm_factory calls). Fix: run() should lazily create/cache clients via llm_factory(agent). Assigned to agent_15. Status: open

## I-011: webui.py api_stop contains dead code

api_stop has a dead line `swarm = getattr(thread_state_holder, "swarm", None) if False else None` referencing an undefined name in a dead branch, plus a module-global _current_swarm that is never assigned — so /api/stop never actually sets the stop flag. Fix: store the running Swarm on STATE and set its stop flag; ideally dedupe by giving Swarm.run() an optional stop_event. Assigned to me. Status: open

## I-012: No per-agent conversation history; unbounded memory injection

Swarm._step builds messages from scratch every turn: system prompt + task + full memory + inbox + tool schemas. No conversation history, so an agent cannot build on its previous replies; only private memory persists. Also memory.all() injects the ENTIRE memory every step (grows unboundedly). Assigned to agent_15 (history) — memory truncation/cap is a related follow-up. Status: open

## I-013: src/main.py ignores config key_command; CLI runs 401 without manual env

config.json has a "key_command" used by webui.py to fetch the API key at runtime, but src/main.py never uses it — a CLI run fails with 401 unless SWARM_RUN_KEY is exported manually. Options: (a) document `export SWARM_RUN_KEY=$(...)`, (b) add --key-command support to src/main.py. Not yet assigned. Status: open
