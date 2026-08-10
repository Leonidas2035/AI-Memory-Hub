import pytest
from ai_memory_hub.mcp.server import create_server

def test_mcp_dependency_failure_is_explicit():
    try:
        app=create_server()
    except RuntimeError as exc:
        assert "optional" in str(exc)
    else:
        assert app is not None
