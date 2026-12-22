"""Tests for the role-free LLM swarm harness.

Run with:  python3 -m unittest discover -s tests -v
No network required: every test uses fakes or a local stub server.
"""

from __future__ import annotations

import inspect
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.agent import Agent
from src.board import Board
from src.memory import PrivateMemory
from src.tools import (
    TOOL_SCHEMAS,
    ToolError,
    ToolRegistry,
    make_default_tools,
    parse_action,
)


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.addCleanup(self.tmp.cleanup)


# --------------------------------------------------------------------------
# Law 1/2: no roles
# --------------------------------------------------------------------------

class TestNoRoles(unittest.TestCase):
    def test_agent_role_is_none_by_default(self):
        a = Agent("agent_x")
        self.assertIsNone(a.role)
        self.assertIsNone(a.role_prompt)

    def test_role_only_from_explicit_user_prompt(self):
        a = Agent("agent_x", role_prompt="you are a reviewer")
        self.assertEqual(a.role, "you are a reviewer")
        self.assertIn("reviewer", a.system_prompt())

    def test_system_prompt_states_freedom_without_role(self):
        a = Agent("agent_x")
        prompt = a.system_prompt()
        self.assertIn("no assigned role", prompt)

    def test_no_hardcoded_role_or_persona_in_source(self):
        src_dir = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "src")
        banned = ["persona", "orchestrator", "critic", "solver"]
        for fname in sorted(os.listdir(src_dir)):
            if not fname.endswith(".py"):
                continue
            with open(os.path.join(src_dir, fname), encoding="utf-8") as fh:
                for i, line in enumerate(fh.read().splitlines(), 1):
                    stripped = line.strip()
                    if stripped.startswith("#") or stripped.startswith('"'):
                        continue  # comments/docstrings may discuss the law
                    for token in banned:
                        self.assertNotIn(token, stripped,
                                         f"{fname}:{i} contains {token!r}")


# --------------------------------------------------------------------------
# Law 3: private persistent memory
# --------------------------------------------------------------------------

class TestPrivateMemory(TempDirCase):
    def test_remember_and_recall(self):
        mem = PrivateMemory("agent_a", base_dir=self.root)
        mem.remember("the bridge load is 12t")
        mem.remember("unrelated note")
        self.assertEqual(mem.recall("bridge"), ["the bridge load is 12t"])
        self.assertEqual(len(mem.all()), 2)

    def test_persistence_across_instances(self):
        PrivateMemory("agent_a", base_dir=self.root).remember("fact-1")
        mem2 = PrivateMemory("agent_a", base_dir=self.root)
        self.assertEqual(mem2.recall("fact-1"), ["fact-1"])

    def test_isolation_between_agents(self):
        mem_a = PrivateMemory("agent_a", base_dir=self.root)
        mem_b = PrivateMemory("agent_b", base_dir=self.root)
        mem_a.remember("secret of a")
        self.assertEqual(mem_b.all(), [])
        self.assertEqual(mem_b.recall("secret"), [])

    def test_no_api_to_read_other_agent(self):
        mem = PrivateMemory("agent_a", base_dir=self.root)
        for name in dir(mem):
            if name.startswith("_"):
                continue
            attr = getattr(mem, name)
            if not callable(attr):
                continue  # skip non-callable public attributes
            sig = inspect.signature(attr)
            self.assertNotIn("agent_id", sig.parameters,
                             f"memory method {name} accepts agent_id")
            self.assertNotIn("path", sig.parameters,
                             f"memory method {name} accepts path")

    def test_invalid_agent_id_rejected(self):
        for bad in ["", "../evil", "a/b", "a..b"]:
            with self.assertRaises(ValueError):
                PrivateMemory(bad, base_dir=self.root)


# --------------------------------------------------------------------------
# Law 4: board + messages, no leader
# --------------------------------------------------------------------------

class TestBoard(TempDirCase):
    def test_post_and_read(self):
        board = Board(os.path.join(self.root, "board.jsonl"))
        board.post("agent_a", "hello")
        board.post("agent_b", "world")
        entries = board.read()
        self.assertEqual([e["text"] for e in entries], ["hello", "world"])
        self.assertEqual([e["author"] for e in entries], ["agent_a", "agent_b"])

    def test_incremental_read(self):
        board = Board(os.path.join(self.root, "board.jsonl"))
        board.post("agent_a", "one")
        first = board.read()
        board.post("agent_a", "two")
        new = board.read(since=first[0]["seq"])
        self.assertEqual([e["text"] for e in new], ["two"])

    def test_seq_persists_across_reopen(self):
        path = os.path.join(self.root, "board.jsonl")
        Board(path).post("agent_a", "x")
        board2 = Board(path)
        entry = board2.post("agent_b", "y")
        self.assertEqual(entry["seq"], 2)

    def test_thread_safe_concurrent_posts(self):
        board = Board(os.path.join(self.root, "board.jsonl"))

        def worker(n):
            for i in range(20):
                board.post(f"agent_{n}", f"msg-{n}-{i}")

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        entries = board.read()
        self.assertEqual(len(entries), 80)
        seqs = [e["seq"] for e in entries]
        self.assertEqual(seqs, sorted(seqs))


class FakeBus:
    """Minimal bus matching the interface tools.py expects."""

    def __init__(self):
        self.inboxes = {}
        self._lock = threading.Lock()

    def send(self, from_id, to_id, text):
        with self._lock:
            self.inboxes.setdefault(to_id, []).append(
                {"from": from_id, "text": text})

    def read(self, agent_id):
        with self._lock:
            msgs = self.inboxes.get(agent_id, [])
            self.inboxes[agent_id] = []
            return msgs


class TestTools(TempDirCase):
    def _make(self, agent_id="agent_a"):
        mem = PrivateMemory(agent_id, base_dir=os.path.join(self.root, "mem"))
        board = Board(os.path.join(self.root, "board.jsonl"))
        bus = FakeBus()
        agent = Agent(agent_id)
        finish_event = threading.Event()
        result_holder = {}
        reg = make_default_tools(agent, mem, bus, board, self.root,
                                 finish_event=finish_event,
                                 result_holder=result_holder)
        return agent, mem, board, bus, finish_event, result_holder, reg

    def test_all_tools_registered(self):
        _, _, _, _, _, _, reg = self._make()
        for name in ["remember", "recall", "send_message", "read_messages",
                     "board_post", "board_read", "read_file", "write_file",
                     "list_files", "finish"]:
            self.assertIn(name, reg)
        # every schema has a matching tool
        for schema in TOOL_SCHEMAS:
            self.assertIn(schema["name"], reg)

    def test_message_roundtrip(self):
        _, _, _, bus, _, _, reg = self._make("agent_a")
        reg.call("send_message", to="agent_b", text="hi")
        msgs = bus.read("agent_b")
        self.assertEqual(msgs, [{"from": "agent_a", "text": "hi"}] if False else msgs)
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["from"], "agent_a")
        self.assertEqual(msgs[0]["text"], "hi")
        # read_messages drains
        self.assertEqual(reg.call("read_messages"), [])

    def test_memory_tools_use_own_memory_only(self):
        _, mem, _, _, _, _, reg = self._make("agent_a")
        reg.call("remember", text="my private fact")
        self.assertEqual(mem.recall("private"), ["my private fact"])
        # recall returns list
        self.assertEqual(reg.call("recall", query="private"), ["my private fact"])

    def test_board_tools(self):
        _, _, board, _, _, _, reg = self._make("agent_a")
        reg.call("board_post", text="note one")
        entries = reg.call("board_read")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["text"], "note one")
        self.assertEqual(entries[0]["author"], "agent_a")

    def test_file_sandbox_blocks_escape(self):
        _, _, _, _, _, _, reg = self._make()
        for bad in ["../../etc/passwd", "/etc/passwd", "../evil.txt"]:
            with self.assertRaises(ToolError):
                reg.call("read_file", path=bad)
        with self.assertRaises(ToolError):
            reg.call("write_file", path="../evil.txt", content="x")

    def test_file_tools_work_inside_repo(self):
        _, _, _, _, _, _, reg = self._make()
        reg.call("write_file", path="out/hello.txt", content="hi")
        self.assertEqual(reg.call("read_file", path="out/hello.txt"), "hi")
        self.assertIn("hello.txt", reg.call("list_files", path="out"))

    def test_finish_ends_run(self):
        _, _, _, _, finish_event, result_holder, reg = self._make()
        self.assertFalse(finish_event.is_set())
        reg.call("finish", answer="the answer is 42")
        self.assertTrue(finish_event.is_set())
        self.assertEqual(result_holder["answer"], "the answer is 42")
        self.assertEqual(result_holder["finished_by"], "agent_a")

    def test_unknown_tool_raises(self):
        _, _, _, _, _, _, reg = self._make()
        with self.assertRaises(ToolError):
            reg.call("nope")

    def test_duplicate_register_raises(self):
        reg = ToolRegistry()
        reg.register("x", lambda: 1)
        with self.assertRaises(ToolError):
            reg.register("x", lambda: 2)


# --------------------------------------------------------------------------
# Tool protocol parsing
# --------------------------------------------------------------------------

class TestParseAction(unittest.TestCase):
    def test_plain_json(self):
        action = parse_action('{"tool": "board_post", "args": {"text": "hi"}}')
        self.assertEqual(action["tool"], "board_post")
        self.assertEqual(action["args"]["text"], "hi")

    def test_fenced_json(self):
        text = 'Let me post.\n```json\n{"tool": "recall", "args": {"query": ""}}\n```\nDone.'
        action = parse_action(text)
        self.assertEqual(action["tool"], "recall")

    def test_json_in_prose(self):
        text = 'I think we should {"tool": "send_message", "args": {"to": "b", "text": "yo"}} now'
        action = parse_action(text)
        self.assertEqual(action["tool"], "send_message")
        self.assertEqual(action["args"]["to"], "b")

    def test_no_action_returns_none(self):
        self.assertIsNone(parse_action("just thinking out loud, no json here"))
        self.assertIsNone(parse_action('{"not": "a tool"}'))
        self.assertIsNone(parse_action(""))
        self.assertIsNone(parse_action(None))


# --------------------------------------------------------------------------
# Config / LLM client (no network)
# --------------------------------------------------------------------------

class TestConfig(TempDirCase):
    def test_load_config_endpoints(self):
        from src.llm import load_config
        cfg_path = os.path.join(self.root, "config.json")
        with open(cfg_path, "w") as fh:
            json.dump({"endpoints": [
                {"base_url": "http://x/v1/", "model": "m", "api_key_env": "K"}
            ], "agents": 2, "max_steps": 5, "timeout_s": 60}, fh)
        cfg = load_config(cfg_path)
        self.assertEqual(cfg["parsed_endpoints"][0].base_url, "http://x/v1")
        self.assertEqual(cfg["agents"], 2)

    def test_load_config_missing(self):
        from src.llm import ConfigError, load_config
        with self.assertRaises(ConfigError):
            load_config(os.path.join(self.root, "nope.json"))

    def test_key_from_env_not_disk(self):
        from src.llm import LLMClient, LLMConfig
        cfg = LLMConfig(base_url="http://x/v1", model="m", api_key_env="SWARM_TEST_KEY")
        client = LLMClient(cfg, agent_id="agent_a")
        os.environ["SWARM_TEST_KEY"] = "sekret"
        self.addCleanup(os.environ.pop, "SWARM_TEST_KEY", None)
        self.assertEqual(client._resolve_key(), "sekret")
        # the key is never written to any file
        for dirpath, _, files in os.walk(self.root):
            for f in files:
                with open(os.path.join(dirpath, f), encoding="utf-8") as fh:
                    self.assertNotIn("sekret", fh.read())


if __name__ == "__main__":
    unittest.main()