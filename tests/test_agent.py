"""Tests for the Agent: role=None by default, role only via user prompt (Laws 1, 2)."""

import unittest

from src.agent import Agent


class TestAgentRoleFreedom(unittest.TestCase):
    def test_role_is_none_by_default(self):
        a = Agent("a1")
        self.assertIsNone(a.role)
        self.assertIsNone(a.role_prompt)

    def test_role_only_from_user_role_prompt(self):
        a = Agent("a1", role_prompt="you are a critic")
        self.assertEqual(a.role, "you are a critic")
        self.assertIn("you are a critic", a.system_prompt())

    def test_system_prompt_has_no_default_role(self):
        a = Agent("a1")
        sp = a.system_prompt()
        # the prompt must state the absence of a role, not assign one
        self.assertIn("no assigned role", sp)
        for forbidden in ("you are a leader", "you are the critic",
                          "you are a solver", "your role is"):
            self.assertNotIn(forbidden, sp)

    def test_inbox_receive_drain(self):
        a = Agent("a1")
        a.receive("a2", "hello")
        self.assertEqual(len(a.unread()), 1)
        msgs = a.drain()
        self.assertEqual(msgs[0]["from"], "a2")
        self.assertEqual(msgs[0]["text"], "hello")
        self.assertEqual(a.unread(), [])


if __name__ == "__main__":
    unittest.main()