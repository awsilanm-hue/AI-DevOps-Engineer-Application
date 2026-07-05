"""Unit tests for Tool Framework."""
import pytest
from eaip_platform.tools.registry import Tool, ToolRegistry
from eaip_platform.types import ToolResult


class EchoTool(Tool):
    @property
    def name(self): return "echo"
    @property
    def description(self): return "Returns the input message unchanged."
    def get_schema(self): return {"type": "object", "properties": {"message": {"type": "string"}}, "required": ["message"]}
    def execute(self, message: str) -> ToolResult: return ToolResult(success=True, data=message)


class FailingTool(Tool):
    @property
    def name(self): return "failing"
    @property
    def description(self): return "Always raises."
    def get_schema(self): return {"type": "object", "properties": {}}
    def execute(self, **kwargs) -> ToolResult: raise RuntimeError("intentional failure")


class TestToolRegistry:
    def test_register_and_execute(self):
        r = ToolRegistry()
        r.register(EchoTool())
        result = r.execute("echo", {"message": "hello"})
        assert result.success
        assert result.data == "hello"

    def test_unknown_tool_returns_failure(self):
        r = ToolRegistry()
        result = r.execute("nonexistent", {})
        assert not result.success
        assert "Unknown tool" in result.error

    def test_duplicate_registration_raises(self):
        r = ToolRegistry()
        r.register(EchoTool())
        with pytest.raises(ValueError, match="already registered"):
            r.register(EchoTool())

    def test_tool_exception_returns_failure(self):
        r = ToolRegistry()
        r.register(FailingTool())
        result = r.execute("failing", {})
        assert not result.success
        assert "intentional failure" in result.error

    def test_get_definitions(self):
        r = ToolRegistry()
        r.register(EchoTool())
        defs = r.get_definitions()
        assert len(defs) == 1
        assert defs[0].name == "echo"
