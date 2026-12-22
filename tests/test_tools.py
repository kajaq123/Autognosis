"""Tests for tools: sandbox, registry, action protocol, finish (Laws 2, 5)."""

import os
import tempfile
import threading
import unittest

from src.agent import Agent
from src.board import Board
from src.memory import PrivateMemory
from src.tools import ToolError, ToolRegistry, make_default_tools, parse_action, TOOL_SCHEMAS


class FakeBus:
    """Minimal bus matching the swarm's MessageBus interface."""

    def __init__(self):
        self.boxes = {}

    def send(self, from_id, to_id, text):
        self.boxes.setdefault(to_id, []).append({"from": from_id, "text": text})

    def read(self, agent_id):
        return list(self.boxes.pop(agent_id, []))


class TestToolRegistry(unittest.TestCase):
    def test_register_and_call(self):
        reg = ToolRegistry()
        reg.register("add", lambda a, b: a + b, "adds")
        self.assertEqual(reg.call("add", a=1, b=2), 3)
        self.assertIn("add", reg)
        self.assertEqual(reg.names(), ["add"])

    def test_duplicate_register_raises(self):
        reg = ToolRegistry()
        reg.register("x", lambda: 1)
        with self.assertRaises(ToolError):
            reg.register("x", lambda: 2)

    def test_unknown_tool_raises(self):
        reg = ToolRegistry()
        with self.assertRaises(ToolError):
            reg.call("nope")


class TestDefaultTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.mem_dir = os.path.join(self.tmp.name, "memory")
        self.bus = FakeBus()
        self.board = Board(os.path.join(self.tmp.name, "board.jsonl"))
        self.agent = Agent("a1", memory=PrivateMemory("a1", base_dir=self.mem_dir))
        self.event = threading.Event()
        self.holder = {}
        self.reg = make_default_tools(
            self.agent, self.agent.memory, self.bus, self.board,
            self.repo, finish_event=self.event, result_holder=self.holder)

    def tearDown(self):
        self.tmp.cleanup()

    def test_all_tools_registered(self):
        for name in ("remember", "recall", "send_message", "read_messages",
                     "board_post", "board_read", "read_file", "write_file",
                     "list_files", "finish"):
            self.assertIn(name, self.reg)

    def test_remember_recall_private(self):
        self.reg.call("remember", text="a secret")
        self.assertEqual(self.reg.call("recall", query="secret"), ["a secret"])
        # another agent's memory is untouched
        other = PrivateMemory("a2", base_dir=self.mem_dir)
        self.assertEqual(other.all(), [])

    def test_send_and_read_messages(self):
        self.reg.call("send_message", to="a2", text="hi")
        self.assertEqual(self.bus.read("a2"), [{"from": "a1", "text": "hi"}])
        self.assertEqual(self.reg.call("read_messages"), [])

    def test_board_post_read(self):
        self.reg.call("board_post", text="note")
        entries = self.reg.call("board_read")
        self.assertEqual(entries[0]["text"], "note")
        self.assertEqual(entries[0]["author"], "a1")

    def test_file_tools_roundtrip(self):
        self.reg.call("write_file", path="sub/x.txt", content="hello")
        self.assertEqual(self.reg.call("read_file", path="sub/x.txt"), "hello")
        self.assertIn("sub", self.reg.call("list_files", path="."))

    def test_sandbox_blocks_escape(self):
        with self.assertRaises(ToolError):
            self.reg.call("read_file", path="../etc/passwd")
        with self.assertRaises(ToolError):
            self.reg.call("write_file", path="../evil.txt", content="x")
        with self.assertRaises(ToolError):
            self.reg.call("read_file", path="/etc/passwd")

    def test_finish_ends_run(self):
        result = self.reg.call("finish", answer="done")
        self.assertEqual(result, "finished")
        self.assertTrue(self.event.is_set())
        self.assertEqual(self.holder["answer"], "done")
        self.assertEqual(self.holder["finished_by"], "a1")

    def test_tool_schemas_cover_all_tools(self):
        schema_names = {s["name"] for s in TOOL_SCHEMAS}
        self.assertEqual(schema_names, set(self.reg.names()))


class TestParseAction(unittest.TestCase):
    def test_plain_json(self):
        a = parse_action('{"tool": "board_post", "args": {"text": "hi"}}')
        self.assertEqual(a, {"tool": "board_post", "args": {"text": "hi"}})

    def test_fenced_json(self):
        text = 'Here you go:\n```json\n{"tool": "finish", "args": {"answer": "x"}}\n```'
        a = parse_action(text)
        self.assertEqual(a["tool"], "finish")
        self.assertEqual(a["args"]["answer"], "x")

    def test_prose_around_json(self):
        text = 'I think we should post. {"tool": "board_post", "args": {"text": "y"}} thanks'
        a = parse_action(text)
        self.assertEqual(a["tool"], "board_post")

    def test_nested_braces(self):
        text = 'prefix {"tool": "send_message", "args": {"to": "a2", "text": "a {b} c"}} suffix'
        a = parse_action(text)
        self.assertEqual(a["args"]["text"], "a {b} c")

    def test_no_action(self):
        self.assertIsNone(parse_action("just some prose"))
        self.assertIsNone(parse_action(""))
        self.assertIsNone(parse_action('{"not_tool": 1}'))

    def test_missing_args_defaults_empty(self):
        a = parse_action('{"tool": "read_messages"}')
        self.assertEqual(a, {"tool": "read_messages", "args": {}})


if __name__ == "__main__":
    unittest.main()