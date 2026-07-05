"""
Agent Runtime — bounded AI reasoning loop engine.

Drives every AI application on the platform.
Enforces all resource constraints.
The LLM reasons; the runtime executes tools.

Termination states:
  SUCCESS         — goal achieved
  FAILED          — validation failed after retries
  UNSUPPORTED     — technology outside supported scope
  NEEDS_HUMAN     — confidence too low; escalate
  TIMEOUT         — wall-clock limit exceeded
  RESOURCE_LIMIT  — token/iteration budget exceeded
"""
from __future__ import annotations
import json
import logging
import time
from typing import Any

from eaip_platform.llm.provider import LLMProvider
from eaip_platform.tools.registry import ToolRegistry
from eaip_platform.types import (
    AgentResult,
    AgentStatus,
    Message,
    Role,
    RuntimeConstraints,
    ToolResult,
)

logger = logging.getLogger(__name__)


class AgentRuntime:
    """
    Executes the bounded reasoning loop for a single goal.

    Loop: Reason → Select Tool → Execute Tool → Observe → Reason Again → Finish

    The loop never runs indefinitely. All exits are explicit.
    """

    def __init__(
        self,
        llm_provider: LLMProvider,
        tool_registry: ToolRegistry,
        constraints: RuntimeConstraints | None = None,
    ) -> None:
        self._llm = llm_provider
        self._tools = tool_registry
        self._constraints = constraints or RuntimeConstraints()

    def run(
        self,
        system_prompt: str,
        goal: str,
        initial_context: dict[str, Any] | None = None,
    ) -> AgentResult:
        c = self._constraints
        start_time = time.monotonic()

        messages: list[Message] = [Message(role=Role.SYSTEM, content=system_prompt)]
        user_content = goal
        if initial_context:
            user_content += f"\n\nContext:\n{json.dumps(initial_context, indent=2)}"
        messages.append(Message(role=Role.USER, content=user_content))

        tool_definitions = self._tools.get_definitions()
        iterations = 0
        llm_calls = 0
        tool_calls = 0
        total_tokens = 0

        while True:
            elapsed = time.monotonic() - start_time
            if elapsed > c.max_execution_seconds:
                return AgentResult(
                    status=AgentStatus.TIMEOUT,
                    error_message=f"Exceeded {c.max_execution_seconds}s time limit",
                    iterations=iterations, llm_calls=llm_calls,
                    tool_calls=tool_calls, total_tokens=total_tokens,
                )
            if iterations >= c.max_iterations:
                return AgentResult(
                    status=AgentStatus.RESOURCE_LIMIT,
                    error_message=f"Exceeded {c.max_iterations} iteration limit",
                    iterations=iterations, llm_calls=llm_calls,
                    tool_calls=tool_calls, total_tokens=total_tokens,
                )
            if llm_calls >= c.max_llm_calls:
                return AgentResult(
                    status=AgentStatus.RESOURCE_LIMIT,
                    error_message=f"Exceeded {c.max_llm_calls} LLM call limit",
                    iterations=iterations, llm_calls=llm_calls,
                    tool_calls=tool_calls, total_tokens=total_tokens,
                )
            if total_tokens >= c.max_tokens:
                return AgentResult(
                    status=AgentStatus.RESOURCE_LIMIT,
                    error_message=f"Exceeded {c.max_tokens} token budget",
                    iterations=iterations, llm_calls=llm_calls,
                    tool_calls=tool_calls, total_tokens=total_tokens,
                )

            iterations += 1
            logger.debug("Agent iteration %d", iterations)

            try:
                response = self._llm.complete(
                    messages=messages,
                    tools=tool_definitions if tool_definitions else None,
                )
            except Exception as exc:
                logger.exception("LLM call failed on iteration %d", iterations)
                return AgentResult(
                    status=AgentStatus.FAILED,
                    error_message=f"LLM error: {exc}",
                    iterations=iterations, llm_calls=llm_calls,
                    tool_calls=tool_calls, total_tokens=total_tokens,
                )

            llm_calls += 1
            total_tokens += response.total_tokens

            if not response.has_tool_calls:
                logger.info("Agent finished after %d iterations", iterations)
                return AgentResult(
                    status=AgentStatus.SUCCESS,
                    output=response.content,
                    iterations=iterations, llm_calls=llm_calls,
                    tool_calls=tool_calls, total_tokens=total_tokens,
                )

            messages.append(Message(role=Role.ASSISTANT, content=response.content or ""))

            for tc in response.tool_calls:
                if tool_calls >= c.max_tool_calls:
                    return AgentResult(
                        status=AgentStatus.RESOURCE_LIMIT,
                        error_message=f"Exceeded {c.max_tool_calls} tool call limit",
                        iterations=iterations, llm_calls=llm_calls,
                        tool_calls=tool_calls, total_tokens=total_tokens,
                    )

                tool_calls += 1

                # Special finish signal
                if tc.name == "_finish":
                    status_str = tc.arguments.get("status", "SUCCESS")
                    try:
                        status = AgentStatus(status_str)
                    except ValueError:
                        status = AgentStatus.FAILED
                    return AgentResult(
                        status=status,
                        output=tc.arguments.get("output"),
                        error_message=tc.arguments.get("reason"),
                        iterations=iterations, llm_calls=llm_calls,
                        tool_calls=tool_calls, total_tokens=total_tokens,
                    )

                result: ToolResult = self._tools.execute(tc.name, tc.arguments)
                result_content = json.dumps({
                    "success": result.success,
                    "data": result.data,
                    "error": result.error,
                })
                messages.append(Message(
                    role=Role.TOOL,
                    content=result_content,
                    tool_call_id=tc.id,
                    tool_name=tc.name,
                ))
