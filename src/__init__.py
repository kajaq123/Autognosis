"""Role-free LLM swarm harness.

No agent has a role, title or assigned function by default.
A role exists ONLY if the human user explicitly supplies a ``role_prompt``
at runtime. See SPEC.md for the full specification.
"""

__all__ = ["agent", "swarm", "board", "memory", "tools", "llm"]