"""Tests for the shared board (Law 4: coordination via messages + board)."""

import os
import tempfile
import threading
import unittest

from src.board import Board


class TestBoard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "board.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_post_and_read(self):
        b = Board(self.path)
        e1 = b.post("a1", "hello")
        e2 = b.post("a2", "world")
        self.assertEqual(e1["seq"], 1)
        self.assertEqual(e2["seq"], 2)
        entries = b.read()
        self.assertEqual([e["text"] for e in entries], ["hello", "world"])
        self.assertEqual(entries[0]["author"], "a1")
        self.assertIn("ts", entries[0])

    def test_incremental_read(self):
        b = Board(self.path)
        b.post("a1", "one")
        b.post("a1", "two")
        self.assertEqual(len(b.read(since=1)), 1)
        self.assertEqual(b.read(since=1)[0]["text"], "two")
        self.assertEqual(len(b.read(since=0)), 2)
        self.assertEqual(len(b.read()), 2)

    def test_persistence_and_seq_recovery(self):
        b1 = Board(self.path)
        b1.post("a1", "x")
        b2 = Board(self.path)  # new instance, same file
        e = b2.post("a2", "y")
        self.assertEqual(e["seq"], 2)  # seq recovered from disk

    def test_clear(self):
        b = Board(self.path)
        b.post("a1", "x")
        b.clear()
        self.assertEqual(b.read(), [])
        e = b.post("a1", "fresh")
        self.assertEqual(e["seq"], 1)

    def test_thread_safe_appends(self):
        b = Board(self.path)
        errors = []

        def worker(n):
            try:
                for i in range(20):
                    b.post(f"a{n}", f"msg {i}")
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        entries = b.read()
        self.assertEqual(len(entries), 80)
        seqs = [e["seq"] for e in entries]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(set(seqs)), 80)  # no duplicate seq

    def test_read_missing_file(self):
        b = Board(os.path.join(self.tmp.name, "nonexistent", "board.jsonl"))
        self.assertEqual(b.read(), [])


if __name__ == "__main__":
    unittest.main()