"""
Ollama Provider — for local development and testing.
No GPU required. Lighter weight than vLLM.
"""
from __future__ import annotations
import json
import logging

import httpx

from eaip_platform.llm.provider import LLMProvider
from eaip_platform.types import LLMResponse, Message, ToolCall, ToolDefinition

logger = logging.getLogger(__name__)


class OllamaProvider(LLMProvider):

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "qwen2.5-coder:32b",
        timeout_seconds: int = 180,
    ):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = httpx.Client(timeout=httpx.Timeout(timeout_seconds))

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
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if tools:
            payload["tools"] = [self._to_api_tool(t) for t in tools]

        response = self._client.post(f"{self._base_url}/api/chat", json=payload)
        response.raise_for_status()
        return self._parse_response(response.json())

    def is_available(self) -> bool:
        try:
            r = self._client.get(f"{self._base_url}/api/tags", timeout=3)
            return r.status_code == 200
        except Exception:
            return False

    def _to_api_message(self, msg: Message) -> dict:
        return {"role": msg.role.value, "content": msg.content or ""}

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
        message = data.get("message", {})
        content = message.get("content", "")
        tool_calls: list[ToolCall] = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function", {})
            args = fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            tool_calls.append(ToolCall(
                id=f"tc_{fn.get('name', 'unknown')}",
                name=fn.get("name", ""),
                arguments=args,
            ))
        return LLMResponse(
            content=content if content else None,
            tool_calls=tool_calls,
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
            finish_reason="tool_calls" if tool_calls else "stop",
        )
