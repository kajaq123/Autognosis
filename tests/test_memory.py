"""Tests for private per-agent memory (Law 3)."""

import os
import tempfile
import unittest

from src.memory import PrivateMemory


class TestPrivateMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_remember_and_recall(self):
        mem = PrivateMemory("a1", base_dir=self.base)
        mem.remember("the bridge is blue")
        mem.remember("the sky is green")
        self.assertIn("the bridge is blue", mem.all())
        self.assertEqual(mem.recall("bridge"), ["the bridge is blue"])
        self.assertEqual(mem.recall(""), mem.all())

    def test_case_insensitive_recall(self):
        mem = PrivateMemory("a1", base_dir=self.base)
        mem.remember("Hello World")
        self.assertEqual(mem.recall("hello"), ["Hello World"])

    def test_persistence_across_instances(self):
        mem1 = PrivateMemory("a1", base_dir=self.base)
        mem1.remember("fact one")
        mem2 = PrivateMemory("a1", base_dir=self.base)
        self.assertEqual(mem2.all(), ["fact one"])

    def test_isolation_between_agents(self):
        m1 = PrivateMemory("a1", base_dir=self.base)
        m2 = PrivateMemory("a2", base_dir=self.base)
        m1.remember("secret of a1")
        self.assertEqual(m2.all(), [])
        self.assertNotIn("secret of a1", m2.all())
        # files are separate
        self.assertTrue(os.path.exists(os.path.join(self.base, "a1.jsonl")))
        self.assertTrue(os.path.exists(os.path.join(self.base, "a2.jsonl")))

    def test_no_cross_agent_api(self):
        # The class must not accept a path or agent id in its methods.
        m = PrivateMemory("a1", base_dir=self.base)
        for meth in ("remember", "recall", "all"):
            fn = getattr(m, meth)
            self.assertNotIn("path", fn.__code__.co_varnames[:fn.__code__.co_argcount])
            self.assertNotIn("agent_id", fn.__code__.co_varnames[:fn.__code__.co_argcount])

    def test_invalid_agent_id_rejected(self):
        for bad in ("", "../evil", "a/b", "a\\b", "a..b"):
            with self.assertRaises(ValueError):
                PrivateMemory(bad, base_dir=self.base)

    def test_corrupt_line_tolerated(self):
        mem = PrivateMemory("a1", base_dir=self.base)
        mem.remember("good line")
        with open(mem.path, "a", encoding="utf-8") as fh:
            fh.write("not json\n")
        mem.remember("another good line")
        self.assertEqual(mem.all(), ["good line", "another good line"])


if __name__ == "__main__":
    unittest.main()