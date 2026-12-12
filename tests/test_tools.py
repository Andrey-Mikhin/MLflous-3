"""Тесты инструментов: валидация аргументов, схемы, права."""
import pytest
from pydantic import ValidationError
from app.tools import (
    SearchKnowledgeArgs, GetServiceStatusArgs, GetTicketArgs, CreateTicketArgs,
    TOOL_SCHEMAS,
)

def test_tool_schemas_count():
    assert len(TOOL_SCHEMAS) == 5

def test_tool_names():
    names = {t["function"]["name"] for t in TOOL_SCHEMAS}
    assert names == {"search_knowledge", "get_account", "get_service_status", "get_ticket", "create_ticket"}

def test_search_args_valid():
    a = SearchKnowledgeArgs(query="лимит файла", top_k=5)
    assert a.query == "лимит файла"

def test_search_args_empty_query():
    with pytest.raises(ValidationError):
        SearchKnowledgeArgs(query="", top_k=5)

def test_search_args_top_k_bounds():
    with pytest.raises(ValidationError):
        SearchKnowledgeArgs(query="x", top_k=0)
    with pytest.raises(ValidationError):
        SearchKnowledgeArgs(query="x", top_k=11)

def test_service_status_valid():
    a = GetServiceStatusArgs(service_id="upload", region="eu")
    assert a.service_id == "upload"

def test_service_status_invalid_id():
    with pytest.raises(ValidationError):
        GetServiceStatusArgs(service_id="unknown")

def test_service_status_invalid_region():
    with pytest.raises(ValidationError):
        GetServiceStatusArgs(service_id="upload", region="mars")

def test_ticket_id_format():
    a = GetTicketArgs(ticket_id="T100")
    assert a.ticket_id == "T100"
    with pytest.raises(ValidationError):
        GetTicketArgs(ticket_id="t100")  # нижний регистр запрещён
    with pytest.raises(ValidationError):
        GetTicketArgs(ticket_id="12345")

def test_create_ticket_valid():
    a = CreateTicketArgs(title="Тест", description="Описание")
    assert a.title == "Тест"

def test_create_ticket_empty_title():
    with pytest.raises(ValidationError):
        CreateTicketArgs(title="", description="x")

def test_create_ticket_priority_format():
    with pytest.raises(ValidationError):
        CreateTicketArgs(title="x", description="y", priority="P10")
