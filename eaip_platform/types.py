"""
Platform-level shared types.
No business logic. No AI. Pure data contracts.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Role(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass
class Message:
    role: Role
    content: str
    tool_call_id: str | None = None
    tool_name: str | None = None


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    finish_reason: str = "stop"

    @property
    def has_tool_calls(self) -> bool:
        return len(self.tool_calls) > 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any]


class AgentStatus(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    UNSUPPORTED = "UNSUPPORTED"
    NEEDS_HUMAN = "NEEDS_HUMAN"
    TIMEOUT = "TIMEOUT"
    RESOURCE_LIMIT = "RESOURCE_LIMIT"


@dataclass
class RuntimeConstraints:
    max_iterations: int = 20
    max_llm_calls: int = 15
    max_tool_calls: int = 30
    max_execution_seconds: int = 600
    max_tokens: int = 80_000


@dataclass
class AgentResult:
    status: AgentStatus
    output: Any | None = None
    error_message: str | None = None
    iterations: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    total_tokens: int = 0


@dataclass
class ToolResult:
    success: bool
    data: Any | None = None
    error: str | None = None
