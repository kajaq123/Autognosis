# LLM Swarm Harness (role-free)

> Local repo on z440. The GitHub account will be linked later.

Goal: a swarm harness in which **no agent has a role, persona, title or assigned
function by default**. A role exists only when the human explicitly supplies one
at runtime.

## Non-negotiable laws

1. No hardcoded roles. `role=None` for every agent.
2. Agents are completely free: they choose their own actions, tools, collaborators
   and when to finish.
3. A role exists only if the user explicitly passes it via `role_prompt`.
4. Every agent owns a private, persistent memory that is never shared.
5. Coordination happens only through messages and a shared board; no leader,
   no fixed order.
6. One shared task; the run ends when an agent calls `finish()`.
7. OpenAI-compatible endpoints are supplied via config, never hardcoded.

## Structure

- `src/` — implementation
- `tests/` — test suite
- `SPEC.md` — architecture specification
- `ISSUES.md` — **single lookup file** for all issues, TODOs and open questions

## Run

```bash
python3 -m src.main "your shared task" --config config.json
python3 -m src.main "offline check" --dry-run --agents 4
python3 -m pytest -q
```

Optional: `--role-prompt "your explicit role"` (the only way a role is injected).

Verified on z440: 63 tests pass, dry-run exits 0.
