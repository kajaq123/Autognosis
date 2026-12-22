"""OpenAI-compatible LLM client.

Endpoints (base_url, model) come from a config file. The API key is NEVER
read from disk: it is fetched at runtime from an environment variable whose
name is given in the config (``api_key_env``), or passed directly at call
time. The key is never logged.
"""

from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


class ConfigError(Exception):
    """Raised when the config file is missing or invalid."""


@dataclass
class LLMConfig:
    base_url: str
    model: str
    api_key_env: str = "LLM_API_KEY"
    timeout: float = 120.0
    max_tokens: int = 1024
    temperature: float = 0.7


def load_config(path: str = "config.json") -> Dict[str, Any]:
    """Load swarm config from JSON.

    Expected shape::

        {
          "endpoints": [
            {"base_url": "http://localhost:8000/v1", "model": "local-model",
             "api_key_env": "LLM_API_KEY"}
          ]
        }

    A single flat endpoint (``base_url``/``model`` at top level) is also
    accepted for convenience.
    """
    if not os.path.exists(path):
        raise ConfigError(f"config file not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        try:
            raw = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"invalid JSON in {path}: {exc}") from exc

    if "endpoints" in raw:
        endpoints = raw["endpoints"]
        if not isinstance(endpoints, list) or not endpoints:
            raise ConfigError("'endpoints' must be a non-empty list")
    elif "base_url" in raw and "model" in raw:
        endpoints = [raw]
    else:
        raise ConfigError("config must contain 'endpoints' list or top-level 'base_url'+'model'")

    parsed = []
    for ep in endpoints:
        if "base_url" not in ep or "model" not in ep:
            raise ConfigError("each endpoint needs 'base_url' and 'model'")
        parsed.append(LLMConfig(
            base_url=ep["base_url"].rstrip("/"),
            model=ep["model"],
            api_key_env=ep.get("api_key_env", "LLM_API_KEY"),
            timeout=float(ep.get("timeout", 120.0)),
            max_tokens=int(ep.get("max_tokens", 1024)),
            temperature=float(ep.get("temperature", 0.7)),
        ))
    raw["parsed_endpoints"] = parsed
    return raw


class LLMClient:
    """Minimal chat-completions client for OpenAI-compatible servers.

    The client is stateless across calls; conversation history is managed by
    the caller (the agent). No role is embedded here.
    """

    def __init__(self, config: LLMConfig, agent_id: Optional[str] = None,
                 api_key: Optional[str] = None):
        self.config = config
        self.agent_id = agent_id
        # Key resolution order: explicit arg -> env var at call time.
        self._explicit_key = api_key

    def _resolve_key(self) -> Optional[str]:
        if self._explicit_key is not None:
            return self._explicit_key
        return os.environ.get(self.config.api_key_env)

    def chat(self, messages: List[Dict[str, str]], tools=None, **overrides):
        """Send a chat-completion request.

        ``messages`` is a plain list of {"role": "user"/"assistant"/"system",
        "content": ...} dicts. The harness never injects a system persona;
        any "system" message is supplied by the caller (e.g. the user's
        explicit role_prompt).

        If ``tools`` is None (default), returns the assistant text as ``str``.
        If ``tools`` is a list of OpenAI function-calling schemas, returns the
        raw assistant message dict (which may contain a "tool_calls" key).
        """
        url = self.config.base_url + "/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "max_tokens": overrides.get("max_tokens", self.config.max_tokens),
            "temperature": overrides.get("temperature", self.config.temperature),
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
        headers = {"Content-Type": "application/json"}
        key = self._resolve_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            # Never include the key in error text.
            raise RuntimeError(f"LLM request failed for {url}: {exc}") from exc

        try:
            message = body["choices"][0]["message"]
        except (KeyError, IndexError) as exc:
            raise RuntimeError(f"unexpected LLM response shape: {body}") from exc
        if tools:
            return message
        return message.get("content") or ""


def build_clients(config: Dict[str, Any], n_agents: int) -> List[LLMClient]:
    """Create one client per agent, round-robin over configured endpoints.

    Agents are free to use whichever client they were given; nothing forces
    distribution, but multiple endpoints are supported.
    """
    endpoints: List[LLMConfig] = config["parsed_endpoints"]
    return [LLMClient(endpoints[i % len(endpoints)], agent_id=f"agent_{i}")
            for i in range(n_agents)]