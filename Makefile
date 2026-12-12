# ============================================================
# NimbusDesk Agent — Makefile
# ============================================================
SHELL := /bin/bash
CONFIG ?= baseline
CONCURRENCY ?= 4
PYTHON := python3
VENV := .venv
ACTIVATE := source $(VENV)/bin/activate

.PHONY: help up health seed test eval load down clean restart \
        index schema install deps llm-check

help:
	@echo "Доступные команды:"
	@echo "  make up              — собрать и запустить окружение (данные сохраняются)"
	@echo "  make health          — проверить приложение, зависимости и LLM"
	@echo "  make seed            — загрузить данные (идемпотентно)"
	@echo "  make test            — автоматические проверки без платных вызовов"
	@echo "  make eval CONFIG=baseline — оценка с настоящей моделью"
	@echo "  make load CONFIG=baseline CONCURRENCY=4 — нагрузочный сценарий"
	@echo "  make down            — остановить сервисы (данные сохраняются)"
	@echo "  make clean           — удалить данные ТОЛЬКО этого проекта"
	@echo "  make restart         — перезапустить приложение"
	@echo "  make install         — создать venv и установить зависимости"
	@echo "  make schema          — применить схему БД"
	@echo "  make index           — переиндексировать knowledge.jsonl в Qdrant"

# ---------- установка ----------
install:
	$(PYTHON) -m venv $(VENV)
	$(ACTIVATE) && pip install --upgrade pip && pip install -r requirements.txt

deps: install

# ---------- запуск ----------
up:
	docker compose up -d postgres qdrant jaeger
	@echo "Ожидание PostgreSQL..."
	@for i in $$(seq 1 30); do \
		docker compose exec -T postgres pg_isready -U nimbus -d nimbus >/dev/null 2>&1 && break; \
		sleep 1; \
	done
	@echo "PostgreSQL готов"
	@$(MAKE) schema
	@echo "Запуск domain-сервиса и агента..."
	@if [ ! -f .env ]; then cp .env.example .env; echo "Создан .env из .env.example — заполните LLM_BASE_URL и LLM_API_KEY"; fi
	@$(MAKE) restart

restart:
	-pkill -f "uvicorn domain_service.main" 2>/dev/null || true
	-pkill -f "uvicorn app.main" 2>/dev/null || true
	sleep 1
	@nohup $(ACTIVATE) && uvicorn domain_service.main:app --host 0.0.0.0 --port 8001 > /tmp/domain.log 2>&1 & echo $$! > /tmp/domain.pid
	@nohup $(ACTIVATE) && ACTIVE_CONFIG=$(CONFIG) uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/agent.log 2>&1 & echo $$! > /tmp/agent.pid
	@sleep 3
	@echo "domain :8001 (pid $$(cat /tmp/domain.pid 2>/dev/null))"
	@echo "agent  :8000 (pid $$(cat /tmp/agent.pid 2>/dev/null))"

# ---------- здоровье ----------
health:
	@echo "=== PostgreSQL ==="
	@docker compose exec -T postgres pg_isready -U nimbus -d nimbus || echo "FAIL"
	@echo "=== Qdrant ==="
	@curl -sf http://localhost:6333/collections/knowledge >/dev/null && echo "OK" || echo "FAIL"
	@echo "=== Jaeger ==="
	@curl -sf http://localhost:16686 >/dev/null && echo "OK" || echo "FAIL"
	@echo "=== Domain service ==="
	@curl -sf http://localhost:8001/health >/dev/null && echo "OK" || echo "FAIL"
	@echo "=== Agent ==="
	@curl -sf http://localhost:8000/health >/dev/null && echo "OK" || echo "FAIL"
	@echo "=== LLM ==="
	@curl -sf "$(shell grep LLM_BASE_URL .env 2>/dev/null | cut -d= -f2)/models" \
		-H "Authorization: Bearer $(shell grep LLM_API_KEY .env 2>/dev/null | cut -d= -f2)" \
		>/dev/null && echo "OK" || echo "FAIL (проверьте .env)"

# ---------- схема и данные ----------
schema:
	@docker compose exec -T postgres psql -U nimbus -d nimbus -c "CREATE EXTENSION IF NOT EXISTS vector;" >/dev/null
	@$(ACTIVATE) && $(PYTHON) -c "from app.db import get_conn; c=get_conn(); cur=c.cursor(); cur.execute(open('app/schema.sql').read()); c.commit(); print('Schema OK')"

seed: schema
	@$(ACTIVATE) && $(PYTHON) -m app.seed
	@$(MAKE) index

index:
	@$(ACTIVATE) && $(PYTHON) -m app.index_knowledge

# ---------- тесты ----------
test:
	@$(ACTIVATE) && $(PYTHON) -m pytest tests/ -v --tb=short

# ---------- оценка ----------
eval:
	@$(ACTIVATE) && $(PYTHON) eval/run_eval.py --config $(CONFIG) --attempts 2 --cases data/cases_eval.jsonl
	@$(ACTIVATE) && $(PYTHON) eval/run_eval.py --config $(CONFIG) --attempts 2 --cases eval/custom_cases.jsonl
	@$(ACTIVATE) && $(PYTHON) eval/metrics.py --config $(CONFIG)

# ---------- нагрузка ----------
load:
	@$(ACTIVATE) && $(PYTHON) eval/load_test.py --levels $(CONCURRENCY) --total 30

# ---------- остановка ----------
down:
	-pkill -f "uvicorn domain_service.main" 2>/dev/null || true
	-pkill -f "uvicorn app.main" 2>/dev/null || true
	docker compose down

# ---------- очистка ----------
clean:
	@echo "ВНИМАНИЕ: удаляются ВСЕ данные этого учебного проекта:"
	@echo "  - docker volumes (PostgreSQL, Qdrant)"
	@echo "  - eval/results/"
	@echo "  - /tmp/domain.log, /tmp/agent.log"
	@read -p "Продолжить? [y/N] " ans; [ "$$ans" = "y" ] || exit 1
	-pkill -f "uvicorn domain_service.main" 2>/dev/null || true
	-pkill -f "uvicorn app.main" 2>/dev/null || true
	docker compose down -v
	rm -rf eval/results
	rm -f /tmp/domain.log /tmp/agent.log /tmp/domain.pid /tmp/agent.pid
	@echo "Очистка завершена"

rebuild-memory:
	@$(ACTIVATE) && $(PYTHON) -m app.rebuild_memory
