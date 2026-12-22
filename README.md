# Free Swarm — orchestrator (z440)

Role-free 4-agent swarm with a live web monitor. Built on
[`kyegomez/swarms`](https://github.com/kyegomez/swarms) v18 (`SelfOrganizingSwarm`).

## Laws enforced in code

- **No roles.** `swarms.Agent` defaults to `role="worker"`; the engine passes
  `role=None` explicitly. `SelfOrganizingSwarm` is leaderless and role-free.
  A role exists only if the human types it into the *Role prompt* field in the UI.
- **Full freedom.** Agents choose actions, tools, collaborators and when to finish.
- **Private memory per agent.** `memory/agent_N.jsonl`, plus `remember()` / `recall()`
  tools bound to that agent only.
- **One shared task.** Finish is an agent tool call.
- **Both GPUs.** Agents are assigned round-robin to `49970` (GPU0) and `49971` (GPU1).
  The Strata key is fetched at runtime and never written to disk.

## Run

```bash
bash ~/free-swarm/start.sh
# browser: http://192.168.188.45:8777
```

Type the task (or leave the default), optionally type a role prompt, press **Start run**.
The UI polls state every 2 s. **Stop** is cooperative: it makes tools refuse writes and
the stopping function return true, so the run exits within the current loop.

## Files

| Path | Purpose |
|---|---|
| `config.json` | endpoints, model, ports, key command, limits, task |
| `harness.py` | role-free engine, per-agent memory, tools, event log |
| `webui.py` | FastAPI API and monitor |
| `static/index.html` | dashboard |
| `events.jsonl` | live event stream (rotated to `events-<stamp>.jsonl` on each run) |
| `state.json` | current run status/result |
| `memory/agent_*.jsonl` | private agent memories |
| `webui.log` | monitor log |

The swarm's deliverable is a **separate** git repo: `/home/kamil/llm-swarm-harness`.
Its open issues and TODOs live in `ISSUES.md` and are shown in the monitor.

## API

- `GET /api/state` — state, events, agents, memories, files, issues
- `POST /api/task` — `{task, role_prompt}`
- `POST /api/start` — start a background run
- `POST /api/stop` — cooperative stop
- `GET /api/health`
