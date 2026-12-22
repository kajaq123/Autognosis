# Specification — role-free LLM swarm harness

## 1. Agent model

An agent is a process that owns:

- `id` — an identity, **not** a role,
- private memory (its own store, unreachable by other agents),
- a tool set (chosen by the agent, not imposed as a "function"),
- messages (the only coordination channel).

An agent has **no** role set by code. The default is `role = None`.
If the user supplies `role_prompt`, that value is injected into the prompt as
the only allowed exception and disappears when the run ends.

## 2. Topology

No leader, no orchestrator, no fixed order. Agents decide for themselves whom
to ask and when to answer. The run ends with `finish(answer)`.

## 3. Memory

`memory/<agent_id>.jsonl`, append-only. The agent has `remember()` and `recall()`
tools that operate **only** on its own file. No tool reads another agent's memory.

## 4. Endpoints

Configuration comes from `config.json` (base_url, model, key). The key is
resolved at runtime and never written to disk. Multiple endpoints and
per-agent distribution are supported.

## 5. Safety

- File tool paths are confined to the repository directory.
- API keys are never logged.
- Token budget and run timeout are enforced.

## 6. Observability

An event stream (`events.jsonl`) records every tool call, message, file change
and run termination. The web monitor reads that stream.

## 7. Open decisions

See `ISSUES.md`. The swarm appends new entries and statuses there itself.
