"""Управляемый имитатор сбоев для тестов. Без платных вызовов LLM."""
import asyncio
from contextlib import contextmanager
from unittest.mock import patch, AsyncMock


@contextmanager
def qdrant_down():
    """Qdrant недоступен: search_knowledge бросает ConnectionError."""
    def broken_search(*args, **kwargs):
        raise ConnectionError("Qdrant unavailable (injected)")
    with patch("app.search.search_knowledge", side_effect=broken_search):
        yield


@contextmanager
def llm_timeout():
    """LLM таймаут: call_llm_with_retry бросает TimeoutError."""
    async def broken_llm(*args, **kwargs):
        raise asyncio.TimeoutError("LLM timeout (injected)")
    with patch("app.agent.call_llm_with_retry", side_effect=broken_llm):
        yield


@contextmanager
def llm_rate_limit():
    """LLM 429: call_llm_with_retry бросает RuntimeError после retry."""
    async def broken_llm(*args, **kwargs):
        raise RuntimeError("LLM failed after 3 attempts: 429 rate limit (injected)")
    with patch("app.agent.call_llm_with_retry", side_effect=broken_llm):
        yield


@contextmanager
def tool_validation_error():
    """Инструмент с неверной схемой: execute_tool бросает ValidationError."""
    from pydantic import ValidationError
    async def broken_tool(*args, **kwargs):
        raise ValidationError.from_exception_data(
            "tool", [{"type": "missing", "loc": ("query",), "msg": "Field required"}]
        )
    with patch("app.agent.execute_tool", side_effect=broken_tool):
        yield


@contextmanager
def lost_write_response():
    """Domain-сервис создал тикет, но httpx вернул 500 (потеря ответа)."""
    import httpx
    def broken_post(*args, **kwargs):
        class FakeResp:
            status_code = 500
            def json(self):
                return {"detail": "write committed but response lost (injected)"}
        return FakeResp()
    with patch("httpx.post", side_effect=broken_post):
        yield
