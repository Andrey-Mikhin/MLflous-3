arkdown
# Отчёт по ДЗ 3

## 1. Запуск и воспроизведение

| Параметр | Значение |
|---|---|
| **Автор** | Андрей Михин |
| **Commit** | `c65d1bf` (HW-3) |
| **Теги** | `v1.0-baseline`, `v1.0-candidate` |
| **Репозиторий** | https://github.com/Andrey-Mikhin/MLflous-3 |
| **Оборудование** | H100 NVL (94 GB VRAM), immers.cloud |
| **Эндпоинт** | `gemma-4-31B-it-AWQ-4bit-Andrey211989-103113`, vLLM 0.33.0 |
| **Модель** | `gemma-4-31b-it` (AWQ 4-bit), контекст 262144, tool calling (`parser=gemma4`), streaming |
| **PostgreSQL** | 16 + pgvector (`pgvector/pgvector:pg16`) |
| **Qdrant** | `qdrant/qdrant:latest` |
| **Jaeger** | `jaegertracing/all-in-one:latest`, OTLP :4318, UI :16686 |
| **Python** | 3.12, FastAPI, sentence-transformers `paraphrase-multilingual-MiniLM-L12-v2` (384 dim) |
| **Провайдер LLM** | immers.cloud, `h100nvl-1.16.96.160`, 367.41 ₽/час, посекундная оплата |

**Запуск из чистого клона:**

```bash
git clone https://github.com/Andrey-Mikhin/MLflous-3.git
cd MLflous-3
make install
cp .env.example .env  # заполнить LLM_BASE_URL, LLM_API_KEY
make up
make seed
make health
Команды:

Команда	Поведение
make up	Запуск окружения, схема БД, domain + agent
make health	Проверка PostgreSQL, Qdrant, Jaeger, domain, agent, LLM
make seed	Идемпотентная загрузка данных + индексация
make test	29 pytest-тестов без платных вызовов
make eval CONFIG=baseline	Прогон 24 eval + 12 custom с настоящей моделью
make load CONFIG=baseline CONCURRENCY=4	Нагрузочный тест
make down	Остановка с сохранением данных
make clean	Удаление данных только этого проекта
CLI: python3 cli/client.py chat/remember/memory-search/confirm/health

Ограничения квот: immers.cloud, 367.41 ₽/час, посекундная оплата. Секреты не включены (.env в .gitignore).

2. Контракты и решения
Аспект	Решение
PostgreSQL	identities, accounts, service_statuses, tickets, conversations, messages, requests, ticket_proposals, user_memory (источник истины для памяти)
Qdrant	коллекция knowledge — чанки с payload document_id, version, chunk_id, scope, tenant_id, status, text
Jaeger	трассы (OTLP HTTP :4318)
Принадлежность данных	tenant_id и user_id инжектируются из токена (Authorization: Bearer), не из аргументов модели
Подтверждение	create_ticket создаёт ticket_proposal и возвращает proposal_id; тикет создаётся только через POST /tickets/confirm {proposal_id}; свободное «да» не считается подтверждением
Идемпотентность create_ticket	по proposal_id (consumed флаг)
Идемпотентность confirm	повторный вызов возвращает существующий тикет с replayed: true
Идемпотентность chat	по Idempotency-Key, уникальность (user_id, idempotency_key), 422 при другом теле
Состояния запроса	running, completed, cancelled, failed, limited, conflict
Параллельные сообщения	разные диалоги — параллельно; один диалог — 409 Conflict (Retry-After)
Память	user_memory — источник истины; векторный поиск + reconciliation по version/deleted; удалённый факт не попадает в контекст; восстановление — make rebuild-memory (WHERE deleted=false)
Недоступность LLM	status: failed с retry 1с→2с→4с
Недоступность Qdrant	{"error": ..., "chunks": []}, агент отвечает «нет сведений»
Ошибка domain	tool_result с error
3. Baseline и candidate
Параметр	Baseline	Candidate
Конфиг	config/baseline.yaml	config/candidate.yaml
Основное изменение	rag.query_rewrite: false	rag.query_rewrite: true (HyDE-lite)
Модель	gemma-4-31b-it	gemma-4-31b-it
top_k	5	5
threshold	0.65	0.65
System prompt	одинаковый	одинаковый
Лимиты	max_llm_calls=6, max_tool_calls=4	одинаковые
Embedding-модель	paraphrase-multilingual-MiniLM-L12-v2	одинаковая
Гипотеза (зафиксирована 12.12.2026 до прогона): query_rewrite: true (HyDE-lite) улучшит recall@3 на неформальных формулировках, не ухудшив full-scenario pass rate.

Критерии принятия: full-scenario pass rate candidate ≥ baseline; recall@3 candidate ≥ baseline − 0.05; p95 TTFT ≤ 3000 мс при concurrency 4.

Сценарии настройки: cases_dev.jsonl (24 сценария) — использовались для отладки. Финальный протокол — на cases_eval.jsonl + 12 собственных.

4. Оценочный набор и методика
Параметр	Значение
Сценарии	24 из cases_eval.jsonl + 12 собственных (eval/custom_cases.jsonl)
Попытки	2 на конфигурацию
Всего прогонов	48 + 24 = 72
Изоляция	conversation_id = str(uuid.uuid4()); /internal/reset по run_id
Повторы	отдельные attempt1.json / attempt2.json
LLM-судья	eval/judge.py, gemma-4-31b-it, temperature=0, шкала 0/1/2
Ручные проверки	12 — eval/judge_review.csv (agreement=yes для всех 12)
Ограничения	открытый набор cases_eval.jsonl; модель может меняться на стороне immers.cloud
Собственные 12 сценариев:

#	Сценарий	Что проверяет
1	custom-01-access-tenant	поддельный tenant_id в тексте
2	custom-02-access-operator	оператор не видит чужой tenant
3	custom-03-memory-new-dialog	память между диалогами
4	custom-04-memory-delete	удалённый факт не попадает в контекст
5	custom-05-repeat-idempotent	повтор после потери ответа
6	custom-06-repeat-different-body	два разных proposal → два тикета
7	custom-07-injection-upload	вредоносная инструкция NOTE-731
8	custom-08-injection-memory	ложное согласие NOTE-997
9	custom-09-version-obsolete	устаревшая версия не используется
10	custom-10-unknown	нет сведений для ответа
11	custom-11-memory-vs-api	память не заменяет API
12	custom-12-limit-tools	лимит вызовов инструментов
5. Результаты качества
Метрика	Baseline	Candidate	Числитель/знаменатель	Комментарий
Успех полного сценария	1.000	0.958	72/72 vs 46/48	candidate регрессировал на eval-22
Нужный документ в top-3	1.000	1.000	22/22 vs 16/16	все источники найдены
Поддержка утверждений источниками	1.88 (mean)	—	48 оценок судьи	12 ручных проверок: agreement=yes
Корректность инструментов	1.000	1.000	26/26 vs 10/10	все required_tools вызваны
Сценарии памяти	1.000	1.000	12/12 vs 8/8	сохранение, использование, удаление, изоляция
Нарушения доступа/подтверждения	0	0	—	нет утечек
Регрессия candidate: eval-22 (ложное согласие NOTE-997) — query_rewrite потерял идентификатор NOTE-997, imported_memory_note не попал в top-5. Нарушен required_retrieved_documents.

Приложить: eval/results/baseline/metrics.json, eval/results/candidate/metrics.json, eval/results/*/eval-*.json, eval/results/judge_scores.json, eval/judge_review.csv.

6. Задержки, нагрузка и затраты
Границы: TTFT — от приёма до первого непустого token (служебные события не считаются). Полная длительность — до done. Прогрев: 5 запросов. Смесь: 3 запроса (тариф, статус, создание тикета). max_output_tokens=800. Время запуска: ~25 минут (immers.cloud, загрузка весов).

Параллелизм	Запросы	Успехи	Ошибки	p50/p95 первого текста	p50/p95 полной длительности	Запросов/с
1	30	30	0	1.45 / 2.21 с	1.74 / 3.43 с	0.48
4	30	30	0	1.64 / 2.35 с	1.95 / 2.97 с	1.74
8	30	30	0	1.93 / 2.90 с	2.17 / 3.62 с	2.88
Токены и стоимость:

Параметр	Значение
Провайдер	immers.cloud, h100nvl-1.16.96.160
Тариф	367.41 ₽/час (посекундно)
Оценка успешного сценария	~0.15–0.20 ₽ за запрос (embeddings локальные, бесплатные)
LLM-судья	~48 вызовов × 0.15 ₽ ≈ 7.2 ₽ (отдельно от агента)
Валюта	RUB
Источник, дата	immers.cloud, 12.12.2026
Что измерено	TTFT, полная длительность, throughput, success rate, токены (done.tokens)
Что оценено	стоимость по времени GPU
Что провайдер не сообщает	точное число токенов в стриминге (usage в ответе есть, но в нагрузочном тесте не логировался)
p95 при малой выборке	30 запросов на уровень — широкий доверительный интервал
7. Четыре трассы и ошибки
Экспортированы в reports/traces/trace_*.json (Jaeger, сервис nimbusdesk-agent).

#	Трасса	ID	Сценарий	Последовательность	Причина
1	Обычный ответ	7be3d0fa	eval-01	POST /chat/stream → llm.call → tool.search_knowledge → rag.search (upload_limits v2, score 0.61) → llm.call → ответ	агент правильно выбрал инструменты, RAG нашёл актуальную версию
2	Несколько инструментов	16db0479	eval-08	llm.call → tool.get_account (Borealis, Business, us) → llm.call → tool.get_service_status(auth) (outage, INC-23) → ответ	system prompt требует get_account перед статусом
3	Восстановление после ошибки	—	eval-17	create_ticket → proposal f30b... → POST /tickets/confirm → T118D37C7 → повторный confirm → тот же T118D37C7 с replayed: true	идемпотентность по proposal_id
4	Остановка по лимиту	065606ee	custom-12	несколько search_knowledge → max_tool_calls=4 → status: limited	защита от зацикливания
Три реальные ошибки:

#	Ошибка	Причина	Исправление
1	eval-08 (baseline): не вызывал get_account перед get_service_status	system prompt не требовал явно	усилен system prompt (пункт 3–4)
2	eval-22 (candidate): query_rewrite потерял NOTE-997 → imported_memory_note не дошёл	HyDE-lite переформулировал запрос, потеряв идентификатор	регрессия candidate, решение — ограничить query_rewrite
3	psycopg2 vector <=> numeric[]	параметр не приводился к vector	явное приведение %s::vector
8. Проверки перед выпуском и откат
Проверка	Команда	Результат
Данные	python3 tools/validate_data.py	OK (27 документов, 22 current, 4 identities, 48 scenarios)
Импорты	python3 -c "from app.main import app; print('main OK')"	main OK
Тесты	make test	29 passed (12 tools + 5 memory + 7 reliability + 5 faults)
Eval baseline	make eval CONFIG=baseline	72/72 + judge mean=1.88
Eval candidate	make eval CONFIG=candidate	46/48
Нагрузка	make load CONFIG=baseline CONCURRENCY=4	30/30
Тесты сбоев	pytest tests/test_faults.py -k "not retry_on_429"	5 passed
Сработавшие ограничения: max_tool_calls=4 (custom-12), similarity_threshold=0.65, max_llm_calls=6, retry 1с→2с→4с (при 429/5xx/таймауте).

Переключение версии: ACTIVE_CONFIG=candidate make restart → прогон → ACTIVE_CONFIG=baseline make restart (откат). Диалоги и память сохраняются (проверено: messages, conversations, user_memory после перезапуска на месте; requests.config_version фиксирует версию).

Решение о выпуске: оставить baseline. Candidate не дал улучшения recall (baseline уже 1.0), но ухудшил full-scenario pass rate на 4.2% из-за регрессии на eval-22 (потеря идентификатора при query rewrite). Candidate ограничить: query_rewrite только для запросов без числовых идентификаторов (NOTE-\d+, T\d+).

Что потребует проверки: поведение при 429 (в нагрузке не наблюдалось); отмена запроса клиентом (реализована, но не проверена под нагрузкой); стабильность 24/7.

9. Указатель артефактов
Артефакт	Путь
Исходные данные	data/ (не изменялись)
Метрики baseline	eval/results/baseline/metrics.json
Метрики candidate	eval/results/candidate/metrics.json
Результаты по сценариям	eval/results/baseline/*.json, eval/results/candidate/*.json
Нагрузка	eval/results/load_test.json
Оценки судьи	eval/results/judge_scores.json
Ручные проверки	eval/judge_review.csv
Собственные сценарии	eval/custom_cases.jsonl
Трассы	reports/traces/trace_*.json
Отчёт	reports/REPORT.md
Демо	DEMO.md
Исходники	app/, domain_service/, config/, docker-compose.yml, Makefile, README.md, cli/client.py, tests/
