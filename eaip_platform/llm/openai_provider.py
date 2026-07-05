"""
OpenAI Provider — for testing, fallback, or cloud-hosted deployments.
Also compatible with Azure OpenAI by changing base_url and adding api_version.
"""
from __future__ import annotations
import json
import logging
import os

import httpx

from eaip_platform.llm.provider import LLMProvider
from eaip_platform.types import LLMResponse, Message, ToolCall, ToolDefinition

logger = logging.getLogger(__name__)


class OpenAIProvider(LLMProvider):

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "gpt-4o",
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: int = 120,
    ):
        self._model = model
        self._base_url = base_url.rstrip("/")
        key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )

    @property
    def model_name(self) -> str:
        return self._model

    def complete(
        self,
        messages: list[Message],
        tools: list[ToolDefinition] | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.1,
    ) -> LLMResponse:
        payload: dict = {
            "model": self._model,
            "messages": [self._to_api_message(m) for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = [self._to_api_tool(t) for t in tools]
            payload["tool_choice"] = "auto"

        response = self._client.post(f"{self._base_url}/chat/completions", json=payload)
        response.raise_for_status()
        return self._parse_response(response.json())

    def is_available(self) -> bool:
        try:
            r = self._client.get(f"{self._base_url}/models", timeout=5)
            return r.status_code == 200
        except Exception:
            return False

    def _to_api_message(self, msg: Message) -> dict:
        d: dict = {"role": msg.role.value, "content": msg.content or ""}
        if msg.tool_call_id:
            d["tool_call_id"] = msg.tool_call_id
        if msg.tool_name:
            d["name"] = msg.tool_name
        return d

    def _to_api_tool(self, t: ToolDefinition) -> dict:
        return {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}

    def _parse_response(self, data: dict) -> LLMResponse:
        choice = data["choices"][0]
        msg = choice["message"]
        usage = data.get("usage", {})
        tool_calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc["function"]
            try:
                args = json.loads(fn.get("arguments", "{}"))
            except json.JSONDecodeError:
                args = {}
            tool_calls.append(ToolCall(id=tc["id"], name=fn["name"], arguments=args))
        return LLMResponse(
            content=msg.get("content"),
            tool_calls=tool_calls,
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            finish_reason=choice.get("finish_reason", "stop"),
        )
