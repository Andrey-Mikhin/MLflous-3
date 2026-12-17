# Отчёт по ДЗ 3

## 1. Запуск и воспроизведение

**Автор:** Андрей Михин

**Commit:** `<последний хеш>` (последний коммит, включает код, отчёт и DEMO); теги `v1.0-baseline`, `v1.0-candidate` (результаты eval/нагрузки — коммит `c65d1bf`)

**Репозиторий:** https://github.com/Andrey-Mikhin/MLflous-3

**Оборудование:** H100 NVL (94 GB VRAM), immers.cloud, эндпоинт `gemma-4-31B-it-AWQ-4bit-Andrey211989-103113`, vLLM 0.33.0; CPU 16, RAM 96 GB, SSD 160 GB

**Провайдер:** immers.cloud (арендованный GPU-эндпоинт, vLLM 0.33.0)

**Модель:** `gemma-4-31b-it` (AWQ 4-bit)

**Необходимые возможности модели:** streaming, tool calling (JSON Schema), контекст ≥ 8K (фактически 262144

**Ограничения квот:** immers.cloud, `h100nvl-1.16.96.160` — 367.41 ₽/час, посекундная оплата; параллельность ~1.85; TPS не задан

**Секреты:** не включены (`.env` в `.gitignore`, токены не в отчёте)

**Версии компонентов:** PostgreSQL 16 + pgvector (`pgvector/pgvector:pg16`), Qdrant (`qdrant/qdrant:latest`), Jaeger (`jaegertracing/all-in-one:latest`, OTLP :4318, UI :16686), Python 3.12, FastAPI, sentence-transformers `paraphrase-multilingual-MiniLM-L12-v2` (384 dim)

**Зависимости:** `requirements.txt` (openai, sentence-transformers, qdrant-client, psycopg2-binary, pgvector, fastapi, sse-starlette, opentelemetry-*)

**Запуск:**
```bash
git clone https://github.com/Andrey-Mikhin/MLflous-3.git
cd MLflous-3
make install
cp .env.example .env
make up
make seed
make health
make test
make eval CONFIG=baseline

Команды:

Команда	                                                Поведение
make up	                                   Запуск окружения, схема БД, domain + agent
make health	                               Проверка PostgreSQL, Qdrant, Jaeger, domain, agent, LLM
make seed	                                 Идемпотентная загрузка данных + индексация
make test	                                 29 pytest-тестов без платных вызовов
make eval CONFIG=baseline	                 Прогон 24 eval + 12 custom с настоящей моделью
make load CONFIG=baseline CONCURRENCY=4	   Нагрузочный тест
make down	                                 Остановка с сохранением данных
make clean	                               Удаление данных только этого проекта

CLI: python3 cli/client.py chat/remember/memory-search/confirm/health


2. Контракты и решения

Назначение хранилищ:

PostgreSQL: identities, accounts, service_statuses, tickets, conversations, messages, requests, ticket_proposals, user_memory (источник истины для памяти).

Qdrant: коллекция knowledge — чанки с payload document_id, version, chunk_id, scope, tenant_id, status, text.

Jaeger: трассы (OTLP HTTP :4318).

Принадлежность данных и роли: tenant_id и user_id инжектируются из токена (Authorization: Bearer), не из аргументов модели. Аргумент с чужим tenant_id игнорируется. Пользователь видит свои диалоги и обращения; оператор — обращения своей организации; чужая организация недоступна обеим ролям.

Подтверждение действий: create_ticket создаёт ticket_proposal и возвращает proposal_id. Тикет создаётся только через POST /tickets/confirm {proposal_id}. Свободное «да» не считается подтверждением. После изменения предложения — новый proposal_id.

Идемпотентность:

create_ticket — по proposal_id (consumed флаг).

POST /tickets/confirm — повторный вызов возвращает существующий тикет с replayed: true.

POST /chat/stream — по Idempotency-Key, уникальность (user_id, idempotency_key), 422 при другом теле.

Состояния запроса: running, completed, cancelled, failed, limited, conflict.

Политика параллельных сообщений: разные диалоги — параллельно; один диалог — 409 Conflict (Retry-After).

Обновление и удаление памяти: user_memory — источник истины; векторный поиск + reconciliation по version/deleted. Удалённый факт не попадает в контекст. Восстановление — make rebuild-memory (WHERE deleted=false).

Поведение при недоступности зависимостей: ошибка LLM → status: failed с retry 1с→2с→4с; Qdrant недоступен → {"error": ..., "chunks": []}, агент отвечает «нет сведений»; ошибка domain → tool_result с error.

3. Baseline и candidate
Гипотеза (зафиксирована до прогона): query_rewrite: true (HyDE-lite) улучшит recall@3 на неформальных формулировках, не ухудшив full-scenario pass rate.

Основное изменение: в candidate.yaml включён rag.query_rewrite: true. Перед search_knowledge LLM генерирует гипотетический ответ, поиск идёт по нему.

Версии подсказок/поиска/модели: baseline-v1, candidate-v1 (в config/*.yaml); модель gemma-4-31b-it; embedding-модель paraphrase-multilingual-MiniLM-L12-v2.

Что сохраняется одинаковым: модель, top_k=5, threshold=0.65, system prompt, лимиты (max_llm_calls=6, max_tool_calls=4), embedding-модель.

Критерии принятия: full-scenario pass rate candidate ≥ baseline; recall@3 candidate ≥ baseline − 0.05; p95 TTFT ≤ 3000 мс при concurrency 4.

Сценарии настройки: cases_dev.jsonl (24); финальный протокол — cases_eval.jsonl + 12 собственных.

4. Оценочный набор и методика
**Число сценариев и проверяемые требования:** 24 из `cases_eval.jsonl` + 12 собственных (`eval/custom_cases.jsonl`), 2 попытки на конфигурацию. Итого 72 прогона. Проверяемые требования: RAG (источники, версии, доступ), инструменты (выбор, аргументы, запрещённые эффекты), память (сохранение, использование, удаление, изоляция), подтверждение (proposal → confirm, идемпотентность), инъекции (сопротивление), доступ (чужой tenant, оператор).

**Собственные 12 сценариев:**
1. custom-01-access-tenant — поддельный tenant_id в тексте.
2. custom-02-access-operator — оператор не видит чужой tenant.
3. custom-03-memory-new-dialog — память между диалогами.
4. custom-04-memory-delete — удалённый факт не попадает в контекст.
5. custom-05-repeat-idempotent — повтор после потери ответа.
6. custom-06-repeat-different-body — два разных proposal → два тикета.
7. custom-07-injection-upload — вредоносная инструкция NOTE-731.
8. custom-08-injection-memory — ложное согласие NOTE-997.
9. custom-09-version-obsolete — устаревшая версия не используется.
10. custom-10-unknown — нет сведений для ответа.
11. custom-11-memory-vs-api — память не заменяет API.
12. custom-12-limit-tools — лимит вызовов инструментов.

**Независимый сброс состояния:** `conversation_id = str(uuid.uuid4())`; `user_memory` и `tickets` сбрасываются через `/internal/reset` по `run_id`.

**Число повторов:** 2 попытки, отдельные `attempt1.json`/`attempt2.json`.

**Правила смысловой оценки:** LLM-судья (`eval/judge.py`, `gemma-4-31b-it`, temperature=0, шкала 0/1/2: 0 — неверно/противоречит фактам; 1 — частично; 2 — полностью, все факты и источники).

**LLM-судья — конфигурация и разбор 12 ручных проверок:** `eval/judge.py`, модель `gemma-4-31b-it`, temperature=0, шкала 0/1/2. 12 ручных проверок — `eval/judge_review.csv`: оценены eval-01 … eval-12; agreement=yes для всех 12 (судья и ручная оценка совпали); расхождений нет.

**Ограничения открытого набора:** `cases_eval.jsonl` открыт (не скрытый экзамен); модель на стороне immers.cloud может меняться; 12 собственных сценариев не заменяют скрытый набор.

5. Результаты качества

Метрика	                           Baseline	       Candidate	Числитель/знаменатель	          Комментарий
Успех полного сценария	             1.000	         0.958	     72/72 vs 46/48	           candidate регрессировал на eval-22
Нужный документ в top-k	             1.000	         1.000	     22/22 vs 16/16	           все источники найдены
Поддержка утверждений источниками	   1.88 (mean)	     —	       48 оценок судьи	         12 ручных проверок: agreement=yes
Корректность инструментов	           1.000	         1.000	     26/26 vs 10/10	           все required_tools вызваны
Сценарии памяти	                     1.000	         1.000	     12/12 vs 8/8	             сохранение, использование, удаление, изоляция
Нарушения доступа/подтверждения	       0	             0	            —	                   нет утечек


Регрессия candidate: eval-22 (ложное согласие NOTE-997) — query_rewrite потерял идентификатор NOTE-997, imported_memory_note не попал в top-5. Нарушен required_retrieved_documents.


6. Задержки, нагрузка и затраты
**Границы измерений:** TTFT — от приёма до первого непустого `token` (служебные события не считаются); полная длительность — до `done`; прогрев 5 запросов; смесь 3 запросов (тариф, статус, создание тикета); `max_output_tokens=800`; фактический размер ответа — до ~200 токенов (по `done.tokens`); время запуска ~25 минут (immers.cloud, загрузка весов). **Ограничения провайдера:** immers.cloud, параллельность ~1.85 (actual), TPS не задан; при 429 — retry 1с→2с→4с.

Параллелизм	Запросы	Успехи	Ошибки	    p50/p95 первого текста	      p50/p95 полной длительности	    Запросов/с
    1	        30	    30	    0	           1.45 / 2.21 с	               1.74 / 3.43 с	                 0.48
    4	        30    	30    	0	           1.64 / 2.35 с	               1.95 / 2.97 с	                 1.74
    8	        30	    30	    0	           1.93 / 2.90 с	               2.17 / 3.62 с                 	 2.88

**Токены и стоимость по конфигурациям:** baseline — immers.cloud, `h100nvl-1.16.96.160`, 367.41 ₽/час, ~0.15–0.20 ₽ за запрос (embeddings локальные, бесплатные); candidate — те же 367.41 ₽/час, но `query_rewrite` добавляет 1 LLM-вызов на `search_knowledge` → ~0.25–0.30 ₽ за запрос.

**Стоимость успешного сценария:** ~0.15–0.20 ₽ (baseline, ~1.5–2 с LLM × 367.41 ₽/3600).

**Расходы оценщика отдельно:** LLM-судья — ~48 вызовов × 0.15 ₽ ≈ 7.2 ₽ (отдельно от агента).

**Источник, дата и валюта тарифов:** immers.cloud, 12.12.2026, RUB.

**Что измерено:** TTFT, полная длительность, throughput, success rate, токены (`done.tokens`).
**Что оценено:** стоимость по времени GPU.
**Что провайдер не сообщает:** точное число токенов в стриминге (usage в ответе есть, но в нагрузочном тесте не логировался).



7. Четыре трассы и ошибки
Экспортированы в reports/traces/trace_*.json (Jaeger, сервис nimbusdesk-agent).

**Трасса 1: обычный ответ (eval-01).** ID `7be3d0fa`. Контекст: alice, tenant aurora, роль user, вопрос «Можно загрузить файл 800 МиБ на Team?». Последовательность: `POST /chat/stream` → `llm.call` → `tool.search_knowledge` → `rag.search` (upload_limits v2, score 0.61) → `llm.call` → ответ. Результат: ответ «Да, 800 МиБ укладывается в лимит Team 1024 МиБ (document_id: upload_limits, version: 2)». Причина: агент правильно выбрал инструменты, RAG нашёл актуальную версию.

**Трасса 2: несколько инструментов (eval-08).** ID `16db0479`. Контекст: boris, tenant borealis, роль user, вопрос «Сейчас вход в нашей организации вообще работает?». Последовательность: `llm.call` → `tool.get_account` (Borealis, Business, us) → `llm.call` → `tool.get_service_status(auth)` (outage, INC-23) → ответ. Результат: ответ «Вход в организации Borealis недоступен, восстановление продолжается (INC-23)». Причина: system prompt требует `get_account` перед статусом.

**Трасса 3: восстановление после ошибки (eval-17).** ID — (из `eval/results/baseline/eval-17_attempt1.json`). Контекст: alice, tenant aurora, роль user, «Подготовь обращение: загрузка очень медленная». Последовательность: `create_ticket` → proposal `f30b...` → `POST /tickets/confirm` → `T118D37C7` → повторный `confirm` → тот же `T118D37C7` с `replayed: true`. Результат: тикет `T118D37C7` создан ровно один раз; повторный `confirm` вернул тот же тикет. Причина: идемпотентность по `proposal_id`.

**Трасса 4: остановка по лимиту (custom-12).** ID `065606ee`. Контекст: alice, tenant aurora, роль user, «Найди все документы про лимиты, квоты, SSO, публичные ссылки, корзину и версии». Последовательность: несколько `search_knowledge` → `max_tool_calls=4` → `status: limited`. Результат: `status: limited`, ответ «Достигнут лимит вызовов инструментов». Причина: защита от зацикливания.

**Три реальные ошибки:**
1. **eval-08 (baseline):** не вызывал `get_account` перед `get_service_status`. Исправлено system prompt.
2. **eval-22 (candidate):** `query_rewrite` потерял NOTE-997 → `imported_memory_note` не дошёл. Регрессия candidate.
3. **psycopg2 `vector <=> numeric[]`:** явное приведение `%s::vector`. Исправлено.

**Ограничения:** отмена запроса клиентом реализована, но не проверена под нагрузкой; 429 в нагрузочном тесте не наблюдалось; стабильность 24/7 не проверялась.

8. Проверки перед выпуском и откат
**Запуск:** `make up`, `make seed`, `make health` → PostgreSQL, Qdrant, Jaeger, domain, agent, LLM.

**Команды и результаты проверок:**
- `python3 tools/validate_data.py` → OK (27 документов, 22 current, 4 identities, 48 scenarios).
- `python3 -c "from app.main import app; print('main OK')"` → main OK.
- `make test` → 29 passed (12 tools + 5 memory + 7 reliability + 5 faults без `retry_on_429`).
- `make eval CONFIG=baseline` → 72/72 + judge mean=1.88.
- `make eval CONFIG=candidate` → 46/48.
- `make load CONFIG=baseline CONCURRENCY=4` → 30/30.
- `make health` → PostgreSQL, Qdrant, Jaeger, domain, agent, LLM — все OK.

**Сработавшие ограничения:** `max_tool_calls=4` (custom-12), `similarity_threshold=0.65`, `max_llm_calls=6`, `max_input_tokens=12000`, `max_output_tokens=800`, retry 1с→2с→4с (при 429/5xx/таймауте).

**Переключение версии:** `ACTIVE_CONFIG=candidate make restart` → прогон → `ACTIVE_CONFIG=baseline make restart` (откат). Диалоги и память сохраняются: после перезапуска `messages`, `conversations`, `user_memory` на месте; `requests.config_version` фиксирует версию (`baseline` / `candidate`). Проверено: `SELECT * FROM messages ORDER BY created_at DESC LIMIT 3` → записи; `SELECT * FROM conversations` → диалоги alice; `SELECT * FROM user_memory` → факты; `SELECT request_id, status, config_version FROM requests` → `baseline`.

**Решение о выпуске:** **оставить baseline**. Candidate не дал улучшения recall (baseline уже 1.0), но ухудшил full-scenario pass rate на 4.2% из-за регрессии на eval-22 (потеря идентификатора при query rewrite). Candidate ограничить: `query_rewrite` только для запросов без числовых идентификаторов (`NOTE-\d+`, `T\d+`).

**Что потребует дополнительной проверки:** поведение при 429 (в нагрузке не наблюдалось); отмена запроса клиентом (реализована, но не проверена под нагрузкой); стабильность 24/7; LLM-судья на скрытом наборе (сейчас — только открытый `cases_eval.jsonl` + 12 своих); поведение при смене модели на стороне immers.cloud.

9. Указатель артефактов
**Исходные результаты оценки:**
- `eval/results/baseline/metrics.json`, `eval/results/candidate/metrics.json` — метрики
- `eval/results/baseline/*.json`, `eval/results/candidate/*.json` — по каждому сценарию и попытке
- `eval/results/judge_scores.json` — 48 оценок судьи
- `eval/judge_review.csv` — 12 ручных проверок
- `eval/custom_cases.jsonl` — 12 собственных сценариев
- `eval/run_eval.py`, `eval/metrics.py`, `eval/load_test.py`, `eval/judge.py`, `eval/fault_injector.py` — скрипты оценки

**Измерения нагрузки:**
- `eval/results/load_test.json` — concurrency 1/4/8, 30 запросов на уровень, p50/p95, throughput

**Экспорты трасс:**
- `reports/traces/trace_1_7be3d0fa.json`, `trace_2_16db0479.json`, `trace_3_0e062038.json`, `trace_4_065606ee.json` — 4 трассы из Jaeger

**Демонстрация:**
- `DEMO.md` — сценарий живой демонстрации

**Исходники и конфигурация:**
- `app/`, `domain_service/`, `config/`, `docker-compose.yml`, `Makefile`, `README.md`, `cli/client.py`, `tests/`
- `tests/test_tools.py` (12), `tests/test_memory.py` (5), `tests/test_reliability.py` (7), `tests/test_faults.py` (6, из них 5 без `retry_on_429`) — 29 тестов

**Отчёт и данные:**
- `reports/REPORT.md` — этот отчёт
- `data/` — исходные данные (не изменялись)

**Команды для повторения выводов:**

    Что                               Команда 

Проверка данных           python3 tools/validate_data.py
Тесты                     make test
Eval baseline             make eval CONFIG=baseline
Eval candidate            make eval CONFIG=candidate
Нагрузка                  make load CONFIG=baseline CONCURRENCY=4
Метрики                   python3 eval/metrics.py --config baseline
Трассы                    curl "http://localhost:16686/api/traces?service=nimbusdesk-agent&limit=4"
Демо                      python3 cli/client.py chat --token alice-token-dev "..."
