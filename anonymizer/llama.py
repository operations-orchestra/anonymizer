"""One client for a local ``llama-server``, shared by the hint referee and the LLM span finder.

``llama-server`` speaks the OpenAI-compatible ``/v1/chat/completions``. The client holds what
both Pass 2 parts need alike (dev-plan step 23): the endpoint, checked by ``check_endpoint`` so raw
text goes only to this machine or the experiment's network; a short request ``timeout``; ``retries``
more attempts after a failed request; deterministic answers (temperature 0, ``seed``, Qwen3's
thinking off); and the server half of the start-up health check (``/health`` says ``ok``). Each
part adds its own question and answer check on top.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Iterable, Optional

from .model import ModelLoadError, check_endpoint

_FAILURES = (urllib.error.URLError, OSError, ValueError, KeyError, IndexError, TypeError)


class LlamaError(RuntimeError):
    """A request failed after every attempt. The message never holds the record's text."""


class LlamaClient:
    def __init__(self, url: str, allow: Iterable[str] = (), *, timeout: float = 10.0, retries: int = 1,
                 seed: int = 0, model: str = "local"):
        self.url = check_endpoint(url, allow).rstrip("/")
        self.timeout, self.retries, self.seed, self.model = timeout, max(0, retries), seed, model

    def server_up(self, part: str) -> None:
        """Raise ``ModelLoadError`` unless ``/health`` answers ``ok``; ``part`` names the caller."""
        try:
            with urllib.request.urlopen(f"{self.url}/health", timeout=self.timeout) as resp:
                status = json.load(resp).get("status")
        except (*_FAILURES, AttributeError) as e:
            raise ModelLoadError(f"{part} at {self.url} failed its health check ({type(e).__name__}): "
                                 "Pass 2 cannot start") from e
        if status != "ok":
            raise ModelLoadError(f"{part} at {self.url} is not ready: Pass 2 cannot start")

    def body(self, messages: list[dict], *, max_tokens: int, grammar: Optional[str] = None) -> dict:
        out = {"model": self.model, "messages": messages, "temperature": 0, "seed": self.seed,
               "max_tokens": max_tokens, "chat_template_kwargs": {"enable_thinking": False}}
        if grammar is not None:
            out["grammar"] = grammar
        return out

    def post(self, body: dict) -> Any:
        """The assistant message's content for ``body``, retried; ``LlamaError`` after the last attempt."""
        data = json.dumps(body).encode()
        for attempt in range(self.retries + 1):
            try:
                req = urllib.request.Request(f"{self.url}/v1/chat/completions", data=data,
                                             headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.load(resp)["choices"][0]["message"]["content"]
            except _FAILURES as e:
                if attempt == self.retries:
                    raise LlamaError(f"llama-server at {self.url} failed ({type(e).__name__}) "
                                     f"after {attempt + 1} attempt(s)") from e

    def chat(self, messages: list[dict], *, max_tokens: int, grammar: Optional[str] = None) -> Any:
        return self.post(self.body(messages, max_tokens=max_tokens, grammar=grammar))
