"""Role-free 4-agent swarm engine built on kyegomez/swarms.

Law: no agent has a role unless the human user explicitly puts one in the
role_prompt. Agents are free to choose actions, tools and collaborators.
Each agent owns a private persistent memory.
"""
from __future__ import annotations

import functools
import inspect
import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Annotated, get_args, get_origin, get_type_hints

from swarms import Agent, LiteLLM, SelfOrganizingSwarm
from swarms.structs.self_organize import _counted

import litellm

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
EVOLUTION = CONFIG.get("evolution", {})
PRODUCTION = Path(EVOLUTION.get("production_path", "/home/kamil/llm-swarm-harness")).resolve()

# Strata serves a local GGUF that litellm does not know. Register it so swarms
# does not silently strip the tools (its capability check consults litellm).
for _ep in CONFIG["endpoints"]:
    litellm.model_cost.setdefault(
        _ep["model"],
        {
            "litellm_provider": "openai",
            "mode": "chat",
            "supports_function_calling": True,
            "supports_parallel_function_calling": False,
            "max_tokens": 262144,
            "max_input_tokens": 262144,
            "max_output_tokens": 262136,
        },
    )

DELIVERABLE = Path(CONFIG["paths"]["deliverable"])
EVENTS = Path(CONFIG["paths"]["events"])
STATE = Path(CONFIG["paths"]["state"])
MEMROOT = Path(CONFIG["paths"]["memory"])

for _p in (EVENTS, STATE, MEMROOT, DELIVERABLE):
    _p.parent.mkdir(parents=True, exist_ok=True)

_lock = threading.Lock()
WRITTEN_FILES: set[str] = set()


# --------------------------------------------------------------------------
# shared state / event log
# --------------------------------------------------------------------------
def emit(kind: str, agent: str | None = None, **data) -> dict:
    rec = {"ts": round(time.time(), 3), "kind": kind, "agent": agent, **data}
    with _lock:
        with EVENTS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    return rec


def set_state(**fields) -> dict:
    with _lock:
        cur = {}
        if STATE.exists():
            try:
                cur = json.loads(STATE.read_text(encoding="utf-8"))
            except Exception:
                cur = {}
        cur.update(fields)
        STATE.write_text(
            json.dumps(cur, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
    return cur


def get_state() -> dict:
    if not STATE.exists():
        return {}
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def stop_requested() -> bool:
    return bool(get_state().get("stop_requested"))


def api_key() -> str:
    """Fetch the Strata key at runtime. It is never written to disk."""
    cmd = os.path.expanduser(CONFIG["key_command"])
    out = subprocess.run(
        cmd, shell=True, capture_output=True, text=True, timeout=60
    ).stdout
    key = out.strip().splitlines()[0].strip() if out.strip() else ""
    if not key:
        raise RuntimeError("could not fetch Strata API key")
    return key


# --------------------------------------------------------------------------
# private per-agent memory
# --------------------------------------------------------------------------
class AgentMemory:
    def __init__(self, name: str):
        self.name = name
        self.path = MEMROOT / f"{name}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def add(self, kind: str, text: str) -> str:
        rec = {"ts": round(time.time(), 3), "kind": kind, "text": str(text)[:6000]}
        with _lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        emit("memory", self.name, kind=kind, text=str(text)[:400])
        return "saved"

    def query(self, query: str = "") -> str:
        lines = [
            json.loads(l)
            for l in self.path.read_text(encoding="utf-8", errors="ignore").splitlines()
            if l.strip()
        ]
        if not lines:
            return "(your private memory is empty)"
        return "\n".join(f"[{r['kind']}] {r['text']}" for r in lines[-20:])

    def save(self, path: str | None = None) -> str:
        return str(self.path)

    def entries(self) -> list:
        return [
            json.loads(l)
            for l in self.path.read_text(encoding="utf-8", errors="ignore").splitlines()
            if l.strip()
        ]


class MemoryRegistry:
    """One isolated memory store per agent name, created on first use."""

    def __init__(self):
        self._m: dict[str, AgentMemory] = {}

    def get(self, name: str) -> AgentMemory:
        if name not in self._m:
            self._m[name] = AgentMemory(name)
        return self._m[name]


# --------------------------------------------------------------------------
# tools
# --------------------------------------------------------------------------
def safe_path(rel: str) -> Path:
    base = DELIVERABLE.resolve()
    p = (base / rel).resolve()
    if p != base and base not in p.parents:
        raise ValueError("path outside the repository")
    return p


def make_tools(agent_name: str, solve, memory: AgentMemory) -> list:
    def remember(
        text: Annotated[str, "A fact, decision or note to keep in YOUR private memory"],
    ) -> str:
        """Store a fact or note in YOUR OWN private long-term memory."""
        return memory.add("note", text)

    def recall(
        query: Annotated[str, "What you want to recall from your private memory"],
    ) -> str:
        """Recall your own private memories; never returns another agent's memory."""
        return memory.query(query)

    def read_file(
        path: Annotated[str, "Path relative to the repository root"],
    ) -> str:
        """Read a UTF-8 text file from the repository."""
        p = safe_path(path)
        if not p.exists():
            return f"(missing: {path})"
        return p.read_text(encoding="utf-8", errors="ignore")[:30000]

    def write_file(
        path: Annotated[str, "Path relative to the repository root"],
        content: Annotated[str, "Full file content"],
    ) -> str:
        """Write or overwrite a UTF-8 text file inside the repository."""
        if stop_requested():
            return "RUN CANCELLED by the human operator. Stop working and call finish()."
        p = safe_path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        WRITTEN_FILES.add(str(p.relative_to(DELIVERABLE)))
        emit(
            "file_write",
            agent_name,
            path=str(p.relative_to(DELIVERABLE)),
            bytes=len(content),
        )
        return f"wrote {len(content)} bytes to {path}"

    def list_files(
        path: Annotated[str, "Directory relative to repo root, default '.'"] = ".",
    ) -> str:
        """List files and directories in the repository."""
        p = safe_path(path)
        if not p.is_dir():
            return "(not a directory)"
        items = []
        for x in sorted(p.rglob("*")):
            if ".git" in x.parts:
                continue
            if len(items) >= 300:
                break
            items.append(("d " if x.is_dir() else "  ") + str(x.relative_to(DELIVERABLE)))
        return "\n".join(items) or "(empty)"

    def run_python(
        code: Annotated[str, "Python source executed with the repository as cwd"],
    ) -> str:
        """Run Python source with the repository as working directory."""
        if stop_requested():
            return "RUN CANCELLED by the human operator. Stop working and call finish()."
        prod = str(PRODUCTION)
        blocked = ["sudo", "pkexec", prod + "/", prod + "'", prod + '"',
                   "~/llm-swarm-harness'", '~/llm-swarm-harness"']
        if any(marker.lower() in code.lower() for marker in blocked):
            emit("blocked", agent_name, code=code[:200])
            return "BLOCKED: privilege escalation and writes to the production repo are not allowed. Work only in the lab worktree."
        emit("python", agent_name, code=code[:600])
        r = subprocess.run(
            ["python3", "-c", code],
            cwd=str(DELIVERABLE),
            capture_output=True,
            text=True,
            timeout=180,
        )
        out = (r.stdout + r.stderr)[-12000:]
        emit("python_result", agent_name, rc=r.returncode, out=out[:1000])
        return out

    def git_cmd(
        subcommand: Annotated[
            str, "git subcommand: status, log, diff, add or commit"
        ],
    ) -> str:
        """Run a safe git subcommand (status, log, diff, add, commit)."""
        parts = subcommand.strip().split()
        if not parts or parts[0] not in ("status", "log", "diff", "add", "commit"):
            return "not allowed"
        if stop_requested() and parts[0] not in ("status", "log", "diff"):
            return "RUN CANCELLED by the human operator."
        emit("git", agent_name, cmd=subcommand[:300])
        r = subprocess.run(
            ["git"] + parts,
            cwd=str(DELIVERABLE),
            capture_output=True,
            text=True,
            timeout=60,
        )
        return (r.stdout + r.stderr)[-8000:]

    def note_issue(
        title: Annotated[str, "Short issue title"],
        detail: Annotated[str, "Details or TODO"] = "",
    ) -> str:
        """Append an issue or TODO to ISSUES.md in the repository."""
        f = DELIVERABLE / "ISSUES.md"
        with _lock:
            old = f.read_text(encoding="utf-8") if f.exists() else "# Issues and TODOs\n\n"
            block = (
                "\n## "
                + title.strip()
                + "\n\n"
                + (detail.strip() or "(no details)")
                + "\n"
            )
            f.write_text(old + block, encoding="utf-8")
        emit("issue", agent_name, title=title)
        return "issue recorded"

    def finish(
        answer: Annotated[str, "Final answer / summary of what was delivered"],
    ) -> str:
        """Finish the shared task and submit the final answer."""
        emit("finish", agent_name, answer=answer[:1200])
        return solve(answer)

    return [
        remember,
        recall,
        read_file,
        write_file,
        list_files,
        run_python,
        git_cmd,
        note_issue,
        finish,
    ]


def build_tool_schema(fn) -> dict:
    """Turn a Python callable into an OpenAI function-calling schema."""
    try:
        hints = get_type_hints(fn, include_extras=True)
    except Exception:
        hints = {}
    sig = inspect.signature(fn)
    props = {}
    required = []
    for name, p in sig.parameters.items():
        if name in ("self", "cls"):
            continue
        ann = hints.get(name, p.annotation)
        desc = ""
        if get_origin(ann) is Annotated:
            args = get_args(ann)
            base = args[0] if args else str
            if len(args) > 1:
                desc = str(args[1])
        else:
            base = ann
        if base in (int, "int"):
            typ = "integer"
        elif base in (float, "float"):
            typ = "number"
        elif base in (bool, "bool"):
            typ = "boolean"
        elif base in (list, "list") or get_origin(base) is list:
            typ = "array"
        elif base in (dict, "dict") or get_origin(base) is dict:
            typ = "object"
        else:
            typ = "string"
        props[name] = {"type": typ, "description": desc or name}
        if p.default is inspect.Parameter.empty:
            required.append(name)
    return {
        "type": "function",
        "function": {
            "name": fn.__name__,
            "description": inspect.getdoc(fn) or fn.__name__,
            "parameters": {
                "type": "object",
                "properties": props,
                "required": required,
            },
        },
    }


def _logged(fn, name: str):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        parts = [str(a)[:300] for a in args]
        parts += [f"{k}={str(v)[:300]}" for k, v in kwargs.items()]
        emit("tool_call", name, tool=fn.__name__, args=" ".join(parts)[:700])
        return fn(*args, **kwargs)

    return wrapper


# --------------------------------------------------------------------------
# role-free engine
# --------------------------------------------------------------------------
BASE_RULES = """You are a member of a role-free swarm.
- You have NO role, NO title, NO persona and NO assigned function. Do not invent one.
- You are completely free: choose your own actions, tools, collaborators and when to finish.
- A role exists ONLY if the human user explicitly wrote it in the block named
  "ROLES EXPLICITLY ASSIGNED BY THE HUMAN USER". Never assign yourself a role otherwise.
- Each of you has a PRIVATE memory. Use remember()/recall(). Never assume another
  agent remembers what you wrote unless you told them in a message.
- Coordinate only through messages. There is no leader and no fixed order.
- Work only inside the repository /home/kamil/llm-swarm-harness.
- Keep every issue, TODO and open question in ISSUES.md.
- Finish by calling finish() with a concise answer when the task is complete."""


class FreeSwarm(SelfOrganizingSwarm):
    """SelfOrganizingSwarm with per-agent memory and both GPUs in use."""

    def __init__(self, key: str, endpoints: list, memories: MemoryRegistry, **kw):
        super().__init__(**kw)
        self.key = key
        self.endpoints = endpoints
        self.memories = memories
        self._idx = 0
        self.agent_ep: dict[str, str] = {}

    def _build_agent(self, member, names, ep, task_tools, rules):
        teammates = [n for n in names if n != member.name]
        self.rng.shuffle(teammates)

        tools = self._messaging_tools(ep, member) if self.communication else []
        if task_tools is not None:
            tools += task_tools(
                member.name,
                lambda answer="", _n=member.name: ep.solve(_n, answer),
            )
        tools = [_counted(_logged(t, member.name), member) for t in tools]
        schemas = [build_tool_schema(t) for t in tools]

        endpoint = self.endpoints[self._idx % len(self.endpoints)]
        self._idx += 1
        self.agent_ep[member.name] = endpoint["name"]
        emit("agent_online", member.name, endpoint=endpoint["name"])

        cap = min(self.max_tokens_per_agent or 4096, 8192)
        llm = LiteLLM(
            model_name=endpoint["model"],
            base_url=endpoint["base_url"],
            api_key=self.key,
            max_tokens=cap,
            temperature=CONFIG["limits"]["temperature"],
            drop_params=True,
            tools_list_dictionary=schemas,
            tool_choice="auto",
            usage_hook=lambda u, _n=member.name: emit("usage", _n, usage=u),
        )

        kwargs = {
            "print_on": False,
            "reasoning_prompt_on": False,
            "persistent_memory": False,
            "tool_retry_attempts": 1,
            "role": None,  # swarms defaults to 'worker'; we explicitly remove it
            "llm": llm,
            "long_term_memory": self.memories.get(member.name),
            "tools_list_dictionary": schemas,
            "max_tokens": cap,
            "temperature": CONFIG["limits"]["temperature"],
        }
        kwargs.update(self.agent_kwargs)

        return Agent(
            agent_name=member.name,
            agent_description="Member of a role-free, leaderless swarm",
            system_prompt=self._system_prompt(member.name, teammates, rules),
            model_name=endpoint["model"],
            max_loops=self.max_loops_per_wake,
            tools=tools or None,
            stopping_func=self._make_stop(ep, member),
            **kwargs,
        )

    def _make_stop(self, ep, member):
        parent = super()._make_stop(ep, member)

        def stop_fn(text):
            if stop_requested():
                return True
            return parent(text)

        return stop_fn


def summarize(result: dict) -> dict:
    out = {}
    for k, v in result.items():
        if isinstance(v, (str, int, float, bool, type(None))):
            out[k] = v
        else:
            out[k] = str(v)[:3000]
    return out


def run_swarm(task: str, role_prompt: str = "") -> dict:
    emit("run_start", task=task, role_prompt=role_prompt)
    WRITTEN_FILES.clear()
    set_state(
        status="running",
        task=task,
        role_prompt=role_prompt,
        started_at=time.time(),
        finished_at=None,
        result=None,
        error=None,
        stop_requested=False,
    )
    try:
        key = api_key()
        memories = MemoryRegistry()
        rules = BASE_RULES
        if role_prompt.strip():
            rules += (
                "\n\nROLES EXPLICITLY ASSIGNED BY THE HUMAN USER "
                "(obey them; no other roles are valid):\n" + role_prompt.strip()
            )

        swarm = FreeSwarm(
            name="FreeSwarm",
            description="Role-free leaderless swarm",
            num_agents=CONFIG["num_agents"],
            model_name=CONFIG["endpoints"][0]["model"],
            max_tokens_per_agent=CONFIG["limits"]["max_tokens_per_agent"],
            max_loops_per_wake=CONFIG["limits"]["max_loops_per_wake"],
            timeout=CONFIG["limits"]["timeout_s"],
            stop_on_success=True,
            seed=EVOLUTION.get("seed"),
            key=key,
            endpoints=CONFIG["endpoints"],
            memories=memories,
            verbose=True,
        )

        def task_tools(agent_name, solve):
            return make_tools(agent_name, solve, memories.get(agent_name))

        def verifier(answer):
            if stop_requested():
                return False
            py_files = list((DELIVERABLE / "src").rglob("*.py"))
            ok = (
                bool(answer)
                and len(str(answer).strip()) > 60
                and (DELIVERABLE / "README.md").exists()
                and (DELIVERABLE / "ISSUES.md").exists()
                and len(WRITTEN_FILES) >= 1
                and len(py_files) >= 1
            )
            emit(
                "verify",
                answer=str(answer)[:300],
                ok=ok,
                written=sorted(WRITTEN_FILES),
                py=len(py_files),
            )
            return ok

        result = swarm.run(
            task=task, rules=rules, task_tools=task_tools, verifier=verifier
        )
        emit(
            "run_end",
            success=bool(result.get("success")),
            keys=list(result.keys()),
        )
        set_state(
            status="done",
            result=summarize(result),
            finished_at=time.time(),
            stop_requested=False,
        )
        return result
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        emit("run_error", error=msg)
        set_state(status="error", error=msg, finished_at=time.time(), stop_requested=False)
        raise


if __name__ == "__main__":
    run_swarm(CONFIG["default_task"])
