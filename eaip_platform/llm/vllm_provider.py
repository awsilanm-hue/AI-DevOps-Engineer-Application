"""
vLLM Provider — recommended for on-premises production deployment.

Communicates with a vLLM server via its OpenAI-compatible REST API.
Recommended model: Qwen/Qwen2.5-Coder-32B-Instruct
Internet not required after installation.
"""
from __future__ import annotations
import json
import logging

import httpx

from eaip_platform.llm.provider import LLMProvider
from eaip_platform.types import LLMResponse, Message, ToolCall, ToolDefinition

logger = logging.getLogger(__name__)


class vLLMProvider(LLMProvider):

    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        model: str = "Qwen/Qwen2.5-Coder-32B-Instruct",
        timeout_seconds: int = 120,
        api_key: str = "not-required-for-local",
    ):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout_seconds
        self._client = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            headers={"Authorization": f"Bearer {api_key}"},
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

        logger.debug("vLLM request: %d messages, %d tools", len(messages), len(tools or []))
        response = self._client.post(f"{self._base_url}/v1/chat/completions", json=payload)
        response.raise_for_status()
        return self._parse_response(response.json())

    def is_available(self) -> bool:
        try:
            r = self._client.get(f"{self._base_url}/health", timeout=5)
            return r.status_code == 200
        except Exception:
            return False

    def _to_api_message(self, msg: Message) -> dict:
        base = {"role": msg.role.value, "content": msg.content or ""}
        if msg.tool_call_id:
            base["tool_call_id"] = msg.tool_call_id
        if msg.tool_name:
            base["name"] = msg.tool_name
        return base

    def _to_api_tool(self, tool: ToolDefinition) -> dict:
        return {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        }

    def _parse_response(self, data: dict) -> LLMResponse:
        choice = data["choices"][0]
        message = choice["message"]
        usage = data.get("usage", {})
        tool_calls: list[ToolCall] = []
        for tc in message.get("tool_calls") or []:
            fn = tc["function"]
            try:
                args = json.loads(fn.get("arguments", "{}"))
            except json.JSONDecodeError:
                args = {}
            tool_calls.append(ToolCall(id=tc["id"], name=fn["name"], arguments=args))
        return LLMResponse(
            content=message.get("content"),
            tool_calls=tool_calls,
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            finish_reason=choice.get("finish_reason", "stop"),
        )
