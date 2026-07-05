"""
Tool Framework.

Every operation the LLM can request is implemented as a Tool.
Tools are deterministic, independently testable, registered here.

Rules:
  - Tools never call the LLM
  - Tools never call other tools
  - Tools return structured ToolResult always
  - Tools are independently unit-testable without any LLM
"""
from __future__ import annotations
import logging
from abc import ABC, abstractmethod
from typing import Any

from eaip_platform.types import ToolDefinition, ToolResult

logger = logging.getLogger(__name__)


class Tool(ABC):
    """Base class for all platform tools."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier. Used in LLM tool definitions."""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """
        Used verbatim in the LLM system context.
        Write clearly — this is what the LLM reads to decide whether to call this tool.
        """
        ...

    @abstractmethod
    def get_schema(self) -> dict[str, Any]:
        """JSON Schema for input parameters."""
        ...

    @abstractmethod
    def execute(self, **kwargs: Any) -> ToolResult:
        """
        Always deterministic. Never calls LLM. Always returns ToolResult.
        Exceptions must be caught and returned as ToolResult(success=False).
        """
        ...

    def to_definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=self.name,
            description=self.description,
            parameters=self.get_schema(),
        )


class ToolRegistry:
    """
    Central registry of available tools.
    The AgentRuntime reads definitions from here; executes via execute().
    """

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' already registered")
        self._tools[tool.name] = tool
        logger.debug("Registered tool: %s", tool.name)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def get_definitions(self) -> list[ToolDefinition]:
        return [t.to_definition() for t in self._tools.values()]

    def execute(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(success=False, error=f"Unknown tool: {name}")
        try:
            logger.debug("Executing tool: %s args: %s", name, arguments)
            return tool.execute(**arguments)
        except Exception as exc:
            logger.exception("Tool '%s' raised an exception", name)
            return ToolResult(success=False, error=str(exc))

    @property
    def tool_names(self) -> list[str]:
        return list(self._tools.keys())
