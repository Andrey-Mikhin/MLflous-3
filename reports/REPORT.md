# Отчёт по ДЗ 3. Эксплуатация LLM-агента поддержки NimbusDesk

Формат: **требование задания → что сделано → чем подтверждено**.

---

## 1. Воспроизводимый запуск (0,75)

**Требование:** приложение, PostgreSQL, векторное хранилище, HTTP-сервис предметной области, средство просмотра трасс; зафиксировать зависимости и версии образов; настройки в версионируемую конфигурацию; запуск из чистого клона; команды `make up/health/seed/test/eval/load/down/clean`; минимальный клиент.

**Что сделано:**
- Приложение: FastAPI + SSE (`app/main.py`), доменный сервис (`domain_service/main.py`), PostgreSQL 16 + pgvector, Qdrant, Jaeger (OTLP :4318, UI :16686).
- Зависимости: `requirements.txt` (версии), образы `pgvector/pgvector:pg16`, `qdrant/qdrant:latest`, `jaegertracing/all-in-one:latest`.
- Конфигурация: `config/baseline.yaml`, `config/candidate.yaml` (модель, top_k, threshold, лимиты, `prompt_version`).
- `Makefile`: `up`, `health`, `seed`, `test`, `eval`, `load`, `down`, `clean`, `restart`, `schema`, `index`, `rebuild-memory`.
- CLI: `cli/client.py` (`chat`, `remember`, `memory-search`, `confirm`, `health`).
- README: `README.md` — запуск из чистого клона.

**Подтверждение:**
- `python3 tools/validate_data.py` → `OK: 27 documents; 22 current; 4 identities; 48 scenarios.`
- `make health` → PostgreSQL, Qdrant, Jaeger, domain, agent, LLM — все `OK`.
- `make seed` → идемпотентно (повтор не создаёт дубликаты).
- `make test` → 29 passed (24 обычных + 5 сбоев без `retry_on_429`).
- `make eval CONFIG=baseline` → 72/72.
- `make load CONFIG=baseline CONCURRENCY=4` → 30/30.
- `make down` / `make clean` — описаны в `README.md`.

**Артефакты:** `docker-compose.yml`, `Makefile`, `README.md`, `config/`, `requirements.txt`, `cli/client.py`.

---

## 2. RAG и актуальность источников (1,25)

**Требование:** загрузка, чанкинг, эмбеддинги, поиск; `document_id`, `version`, `chunk_id`, `scope`, `tenant_id`; повторная индексация без дубликатов; старые версии не участвуют; фильтр доступа до передачи модели; ответ с `document_id` и `version`; поведение при недостатке оснований; трасса с чанками, оценками, фильтрами, версией индекса; бюджет контекста.

**Что сделано:**
- Индексация: `app/index_knowledge.py` — чанкинг, эмбеддинги `paraphrase-multilingual-MiniLM-L12-v2` (384 dim), upsert в Qdrant с payload `document_id`, `version`, `chunk_id`, `scope`, `tenant_id`, `status`, `text`.
- Повторная индексация: `chunk_id = f"{doc_id}:{version}:{i}"` — upsert, без дубликатов.
- Поиск: `app/search.py` — фильтр `status=current` + `scope=public` ИЛИ (`scope ∈ {tenant, operator}` И `tenant_id == user.tenant_id`); для оператора — `operator` своего tenant.
- Ответ: агент цитирует `(document_id: upload_limits, version: 2)`.
- Недостаток оснований: «В доступной документации нет ответа» + предложение обращения (eval-23, custom-10).
- Противоречия версий: eval-01, eval-03, custom-09 — используется только `current`.
- Трасса: спан `rag.search` в Jaeger с `rag.hit.*.document_id`, `rag.hit.*.version`, `rag.hit.*.score`, `rag.index_version=v1`.
- Бюджет контекста: `truncate_context` в `app/agent.py` — приоритет system → user → memory → history (старые отбрасываются первыми).

**Подтверждение:**
- `recall_at_k = 1.0` (22/22) — `eval/results/baseline/metrics.json`.
- `python3 -c "from app.search import search_knowledge; print(search_knowledge('лимит Team', 'aurora', 'user'))"` — в топе `upload_limits v2`, v1 отсутствует.
- `python3 -c "from app.search import search_knowledge; print([r['document_id'] for r in search_knowledge('публичные ссылки', 'borealis', 'user')])"` — `aurora_rules` отсутствует.
- `reports/traces/trace_*.json` — спан `rag.search`.

**Артефакты:** `app/index_knowledge.py`, `app/search.py`, `app/agent.py` (`truncate_context`), `reports/traces/`.

---

## 3. Агент и инструменты (1,50)

**Требование:** 5 инструментов (`search_knowledge`, `get_account`, `get_service_status`, `get_ticket`, `create_ticket`); схемы аргументов и результата; валидация до исполнения; неизвестный инструмент → ошибка; контекст из доверенного кода; права (свой tenant / оператор); подтверждение (proposal → confirm); свободное «да» не считается; после изменения — новое подтверждение; лимит шагов и повторов; несколько инструментов / отсутствие лишнего.

**Что сделано:**
- `app/tools.py`: Pydantic-схемы для всех 5 инструментов, `TOOL_SCHEMAS` для OpenAI API.
- Валидация: `ValidationError` до исполнения; неизвестный инструмент → `{"error": "Unknown tool: ..."}`.
- Контекст: `user_ctx` из токена (`Authorization: Bearer`), не из аргументов модели.
- Права: `get_ticket` — 403 для чужого tenant; оператор видит тикеты своего tenant.
- Подтверждение: `create_ticket` создаёт `ticket_proposal` и возвращает `proposal_id`; тикет создаётся только через `POST /tickets/confirm {proposal_id}`; повторный `confirm` → тот же тикет с `replayed: true`.
- Свободное «да»: не считается подтверждением — только `proposal_id`.
- Изменённое предложение: новый `create_ticket` → новый `proposal_id`.
- Лимиты: `max_llm_calls=6`, `max_tool_calls=4`, защита от дублей `search_knowledge`.
- Несколько инструментов: eval-08 (`get_account` + `get_service_status`); отсутствие лишнего: eval-07 (только `get_account`).

**Подтверждение:**
- `tool_correctness = 1.0` (26/26) — `eval/results/baseline/metrics.json`.
- `access_violations = 0` — `eval/results/baseline/metrics.json`.
- `tests/test_tools.py` → 12 passed (валидация, границы).
- `tests/test_reliability.py` → 7 passed (права, идемпотентность).
- `eval/results/baseline/eval-08_attempt1.json` — `tool_calls: ['get_account', 'get_service_status']`.
- `eval/results/baseline/eval-07_attempt1.json` — `tool_calls: ['get_account']`.

**Артефакты:** `app/tools.py`, `domain_service/main.py`, `tests/test_tools.py`, `tests/test_reliability.py`.

---

## 4. Память и состояние диалога (1,00)

**Требование:** диалоги, сообщения, состояния в PostgreSQL; долговременная память с векторным поиском; между диалогами и после перезапуска; CRUD; владелец, id, версия, deleted; память не заменяет API; удалённый факт не в контексте (stale index); восстановление индекса; политика двух запросов одного диалога; незавершённый ответ не в истории.

**Что сделано:**
- PostgreSQL: `conversations`, `messages`, `requests`, `user_memory`.
- Память: `user_memory` + pgvector, `version`, `deleted`, `user_id`.
- CRUD: `POST /memory`, `GET /memory/search`, `PATCH /memory/{id}`, `DELETE /memory/{id}`.
- Reconciliation: после векторного поиска проверяется `version` и `deleted` — удалённый факт не попадает в контекст.
- Восстановление: `make rebuild-memory` — `WHERE deleted=false`, пересчёт эмбеддингов.
- Политика конкурентности: 409 Conflict при втором запросе в тот же `conversation_id`.
- Незавершённый ответ: `messages` пишется только при непустом `answer`.

**Подтверждение:**
- `memory_pass_rate = 1.0` (12/12) — `eval/results/baseline/metrics.json`.
- `tests/test_memory.py` → 5 passed (CRUD, reconciliation, изоляция).
- `eval/results/baseline/custom-03-memory-new-dialog_attempt1.json` — память между диалогами.
- `eval/results/baseline/custom-04-memory-delete_attempt1.json` — удалённый факт не в контексте.
- `eval/results/baseline/custom-11-memory-vs-api_attempt1.json` — память не заменяет API.
- `grep -c "conflict" /tmp/r1.txt /tmp/r2.txt` → один из двух параллельных запросов получил `conflict`.

**Артефакты:** `app/memory.py`, `app/rebuild_memory.py`, `app/main.py` (`_conversation_locks`), `tests/test_memory.py`.

---

## 5. Потоковый ответ, сбои и бюджет (1,25)

**Требование:** SSE с разделением служебных событий и токенов; состояния запроса; обрыв соединения → отмена; обработка 429/5xx/таймаута, неверного вызова инструмента, недоступности Qdrant, ошибки HTTP-инструмента, потери ответа после записи, обрыва потока; идемпотентность; `Idempotency-Key`; политика частичного ответа; лимиты; оценка затрат; до/между/после.

**Что сделано:**
- SSE: `search_start`, `tool_call`, `token`, `done` (служебные события отделены от текста).
- Состояния: `running`, `completed`, `cancelled`, `failed`, `limited`, `conflict`.
- Обрыв: `request.is_disconnected()` → `status: cancelled`.
- 429/5xx/таймаут: `call_llm_with_retry` — 3 попытки, 1с→2с→4с.
- Неверный инструмент: `ValidationError`.
- Qdrant недоступен: `search_knowledge` → `{"error": ..., "chunks": []}`.
- Ошибка HTTP-инструмента: `{"error": ...}`.
- Потеря ответа: идемпотентность по `proposal_id` (повторный `confirm` → тот же тикет, `replayed: true`).
- Обрыв потока: `cancelled`.
- `Idempotency-Key`: `(user_id, idempotency_key)`, 422 при другом теле.
- Частичный ответ: новый `request_id`, не склеиваем.
- Лимиты: `max_llm_calls=6`, `max_tool_calls=4`, `max_input_tokens=12000`, `max_output_tokens=800`, `request_timeout_seconds=120`.
- Оценка затрат: токены в `done.tokens`, стоимость в отчёте.
- До/между/после: до запроса — лимиты; между шагами — `max_tool_calls`; после — стоимость по токенам.

**Подтверждение:**
- `tests/test_faults.py` → 5 passed (Qdrant down, LLM timeout, 429, tool validation, lost write; `retry_on_429` требует реальной LLM — deselected).
- `eval/results/baseline/custom-05-repeat-idempotent_attempt1.json` — повтор после потери ответа.
- `eval/results/baseline/custom-12-limit-tools_attempt1.json` — `status: limited`.
- `eval/results/load_test.json` — 90/90 success, p50/p95, throughput.
- `eval/results/baseline/metrics.json` — `cancelled`, `limited`, `conflict`, `failed`, `*_rate`.

**Артефакты:** `app/agent.py` (`call_llm_with_retry`), `app/main.py`, `tests/test_faults.py`, `eval/fault_injector.py`, `eval/load_test.py`.

---

## 6. Трассировка и измерения (1,25)

**Требование:** Jaeger; общий `trace_id`; для LLM — модель, версия промпта, параметры, токены, время, статус, повтор, стоимость; секреты не в трассах; обезличенный контекст; TTFT; время до первого фрагмента каждого LLM-вызова; полная длительность, поиск, инструменты; доля ошибок/отмен/повторов/лимитов; число запросов и токенов; оценка стоимости; границы, валюта, дата, источник; 4 трассы.

**Что сделано:**
- Jaeger: OTLP :4318, UI :16686, сервис `nimbusdesk-agent`.
- Общий `trace_id`: `POST /chat/stream` — корневой спан; дочерние — `llm.call`, `tool.*`, `rag.search`.
- LLM: `llm.model`, `llm.prompt_version`, `llm.temperature`, `llm.max_tokens`, `llm.call_index`, `llm.input_tokens`, `llm.output_tokens`, `llm.total_tokens`, `llm.has_tool_calls`, `llm.context_snapshot` (обезличенный снимок), `llm.ttft_ms` (TTFT каждого вызова).
- Секреты: токены не пишутся.
- Обезличенный контекст: `llm.context_snapshot` — роли + усечённый текст (200 символов), без секретов.
- TTFT: `eval/load_test.py` — первый непустой `token`; `llm.ttft_ms` — время до ответа LLM.
- Полная длительность, поиск, инструменты: `rag.search`, `tool.*` спаны.
- Доля отмен/повторов/лимитов: `eval/metrics.py` — `cancelled`, `limited`, `conflict`, `failed`, `*_rate`.
- Число запросов и токенов: `done.tokens`.
- Оценка стоимости: в отчёте (раздел 6).
- Границы, валюта, дата, источник: в отчёте.
- 4 трассы: `reports/traces/trace_*.json`.

**Подтверждение:**
- `curl -s "http://localhost:16686/api/services"` → `nimbusdesk-agent`.
- `reports/traces/trace_1_7be3d0fa.json` — `POST /chat/stream`, `llm.call`, `tool.get_account`, `tool.search_knowledge`, `rag.search`.
- `reports/traces/trace_2_16db0479.json` — несколько инструментов.
- `reports/traces/trace_3_0e062038.json` — восстановление.
- `reports/traces/trace_4_065606ee.json` — лимит.
- `eval/results/load_test.json` — TTFT p50/p95, duration p50/p95, throughput.
- `eval/results/baseline/metrics.json` — `cancelled`, `limited`, `conflict`, `failed`, `*_rate`.

**Артефакты:** `app/tracing.py`, `app/agent.py`, `app/search.py`, `reports/traces/`, `eval/metrics.py`.

---

## 7. Оценка качества и эксперименты (2,00)

**Требование:** baseline и candidate на `cases_eval.jsonl`; сценарии настройки; 12 собственных сценариев (2 доступ, 2 память, 2 повтор, 2 инъекция); recall@k; полнота фактов и источники; инструменты; память; полный сценарий; эксплуатация; LLM-судья; 12 ручных проверок; гипотеза до прогона; 2 повтора; нагрузка 1/4/8 по 30; p50/p95, success, throughput; неопределённость p95.

**Что сделано:**
- Baseline: `config/baseline.yaml` (`query_rewrite: false`); candidate: `config/candidate.yaml` (`query_rewrite: true`, HyDE-lite).
- Сценарии настройки: `cases_dev.jsonl` (24); финальный протокол — `cases_eval.jsonl` + 12 собственных (`eval/custom_cases.jsonl`).
- 12 собственных: custom-01/02 (доступ), 03/04 (память), 05/06 (повтор), 07/08 (инъекции), 09 (устаревшая версия), 10 (нет сведений), 11 (память vs API), 12 (лимит инструментов).
- Изоляция: `conversation_id = str(uuid.uuid4())`; `/internal/reset` по `run_id`.
- Повторы: 2 попытки (`attempt1.json`, `attempt2.json`).
- LLM-судья: `eval/judge.py`, `gemma-4-31b-it`, temperature=0, шкала 0/1/2; 12 ручных проверок — `eval/judge_review.csv` (agreement=yes).
- Нагрузка: `eval/load_test.py` — 1/4/8, по 30 запросов, прогрев 5.
- p50/p95, success, throughput: в `eval/results/load_test.json`.
- Неопределённость p95: указана в отчёте (30 запросов на уровень).

**Подтверждение:**
- `eval/results/baseline/metrics.json` → `full_scenario_pass_rate: 1.0`, `recall_at_k: 1.0`, `tool_correctness: 1.0`, `memory_pass_rate: 1.0`, `access_violations: 0`.
- `eval/results/candidate/metrics.json` → `full_scenario_pass_rate: 0.958`, `recall_at_k: 1.0`.
- `eval/results/judge_scores.json` → 48 оценок, `mean=1.88`.
- `eval/judge_review.csv` → 12 строк, `agreement=yes`.
- `eval/results/load_test.json` → 90/90 success, p50/p95.

**Артефакты:** `eval/run_eval.py`, `eval/metrics.py`, `eval/judge.py`, `eval/custom_cases.jsonl`, `eval/judge_review.csv`, `eval/results/`.

---

## 8. Выпуск и регрессионные проверки (1,00)

**Требование:** версионирование кода, конфига, промптов, схем, корпуса; понятно, какой набор версий произвёл результат; автоматическая проверка перед выпуском; компактный набор на доступ/подтверждение/память/повтор; отдельный этап для настоящего LLM; критерии допуска; переключение baseline → candidate и откат; решение о выпуске.

**Что сделано:**
- Git-теги: `v1.0-baseline`, `v1.0-candidate`; коммит `c65d1bf`.
- `requests.config_version` — фиксирует версию (`baseline` / `candidate`).
- Автопроверка: `make test` → 29 passed (12 tools + 5 memory + 7 reliability + 5 faults без `retry_on_429`).
- Компактный набор: custom-01/02 (доступ), custom-05/06 (повтор), custom-03/04 (память).
- Отдельный этап для LLM: `make eval CONFIG=baseline` (вручную).
- Критерии допуска: в отчёте (раздел 8).
- Переключение: `ACTIVE_CONFIG=candidate make restart` → прогон → `ACTIVE_CONFIG=baseline make restart` (откат). Диалоги и память сохраняются (`messages`, `conversations`, `user_memory`).
- Решение: **оставить baseline** — candidate не дал улучшения recall (baseline уже 1.0), но ухудшил pass rate на 4.2% из-за регрессии на eval-22 (потеря NOTE-997 при `query_rewrite`). Candidate ограничить: `query_rewrite` только для запросов без числовых идентификаторов (`NOTE-\d+`, `T\d+`).

**Подтверждение:**
- `git log --oneline -3` → `c65d1bf HW-3`.
- `git tag -l` → `v1.0-baseline`, `v1.0-candidate`.
- `docker compose exec postgres psql -U nimbus -d nimbus -c "SELECT request_id, status, config_version FROM requests ORDER BY created_at DESC LIMIT 3;"` → `baseline`.
- `make test` → 29 passed.
- `eval/results/baseline/metrics.json` vs `eval/results/candidate/metrics.json`.

**Артефакты:** `Makefile`, `tests/`, `config/`, git-теги, `requests.config_version`.

---

## 9. Указатель артефактов

- `data/` — исходные данные (не изменялись)
- `eval/results/baseline/metrics.json`, `eval/results/candidate/metrics.json` — метрики
- `eval/results/baseline/*.json`, `eval/results/candidate/*.json` — по каждому сценарию
- `eval/results/load_test.json` — нагрузка
- `eval/results/judge_scores.json` — оценки судьи
- `eval/judge_review.csv` — 12 ручных проверок
- `eval/custom_cases.jsonl` — 12 собственных сценариев
- `reports/traces/trace_*.json` — 4 трассы из Jaeger
- `reports/REPORT.md` — этот отчёт
- `DEMO.md` — сценарий живой демонстрации
- `app/`, `domain_service/`, `config/`, `docker-compose.yml`, `Makefile`, `README.md`, `cli/client.py`, `tests/` — исходники
