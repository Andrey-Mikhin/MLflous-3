"""Тесты памяти: CRUD, reconciliation, изоляция."""
import uuid
import pytest
from app.memory import save_memory, search_memory, update_memory, delete_memory
from app.db import get_conn

TEST_USER = f"test-user-{uuid.uuid4().hex[:8]}"
TEST_TENANT = "aurora"

@pytest.fixture(autouse=True)
def cleanup():
    yield
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM user_memory WHERE user_id=%s", (TEST_USER,))
    conn.commit()
    cur.close()
    conn.close()

def test_save_and_search():
    mid = save_memory(TEST_USER, TEST_TENANT, "Я предпочитаю тёмную тему")
    assert mid
    res = search_memory(TEST_USER, "какая тема", top_k=3)
    assert len(res) >= 1
    assert any("тёмную" in r["content"] for r in res)

def test_update():
    mid = save_memory(TEST_USER, TEST_TENANT, "Любимый цвет — синий")
    ok = update_memory(mid, TEST_USER, "Любимый цвет — красный")
    assert ok
    res = search_memory(TEST_USER, "любимый цвет", top_k=3)
    assert any("красный" in r["content"] for r in res)

def test_delete():
    mid = save_memory(TEST_USER, TEST_TENANT, "Секретный факт")
    ok = delete_memory(mid, TEST_USER)
    assert ok
    res = search_memory(TEST_USER, "секретный факт", top_k=3)
    assert not any(r["memory_id"] == mid for r in res)

def test_isolation():
    mid_other = save_memory("other-user", TEST_TENANT, "Чужой факт")
    res = search_memory(TEST_USER, "чужой факт", top_k=3)
    assert not any(r["memory_id"] == mid_other for r in res)
    # cleanup для other-user
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("DELETE FROM user_memory WHERE user_id='other-user'")
    conn.commit()
    cur.close()
    conn.close()

def test_delete_nonexistent():
    ok = delete_memory(str(uuid.uuid4()), TEST_USER)
    assert not ok
