"""
LLM Provider abstraction layer.

All LLM interaction passes through LLMProvider.
No provider SDK leaks outside this package.
Business logic never changes when switching providers.
"""
from __future__ import annotations
from abc import ABC, abstractmethod

from eaip_platform.types import LLMResponse, Message, ToolDefinition


class LLMProvider(ABC):
    """
    Abstract interface. The only LLM contract the application knows.
    Implementations live in this package only.
    """

    @abstractmethod
    def complete(
        self,
        messages: list[Message],
        tools: list[ToolDefinition] | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """
        Execute a completion. Returns a structured response.
        Temperature defaults to 0.1 — pipeline generation needs consistency.
        """
        ...

    @abstractmethod
    def is_available(self) -> bool:
        """Health check. Used by monitoring and model routing."""
        ...

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Identifier of the model being served."""
        ...
