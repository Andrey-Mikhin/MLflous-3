# Отчёт по ДЗ 3

## 1. Запуск и воспроизведение

**Автор:** Андрей Михин
**Репозиторий:** https://github.com/Andrey-Mikhin/MLflous-3
**Commit:** `<последний хеш>` (последний коммит, включает код, отчёт и DEMO); теги `v1.0-baseline`, `v1.0-candidate` (результаты eval/нагрузки — коммит `c65d1bf`)

**Оборудование:** H100 NVL (94 GB VRAM) в immers.cloud, CPU 16, RAM 96 GB, SSD 160 GB.
**Провайдер:** immers.cloud, арендованный GPU-эндпоинт с vLLM 0.33.0.
**Модель:** `gemma-4-31b-it` (AWQ 4-bit).
**Что нужно от модели:** потоковый ответ, вызов инструментов по JSON Schema и контекст не меньше 8K токенов (фактически 262144).
**Ограничения квот:** тариф `h100nvl-1.16.96.160` — 367.41 ₽/час, оплата посекундная; параллельность ~1.85, TPS не задан.
**Секреты:** в отчёт не попали — `.env` лежит в `.gitignore`, токены в тексте не приводятся.

**Версии компонентов:** PostgreSQL 16 + pgvector (`pgvector/pgvector:pg16`), Qdrant (`qdrant/qdrant:latest`), Jaeger (`jaegertracing/all-in-one:latest`, OTLP :4318, UI :16686), Python 3.12, FastAPI, sentence-transformers `paraphrase-multilingual-MiniLM-L12-v2` (384 dim). Зависимости зафиксированы в `requirements.txt`.

**Запуск из чистого клона:**
```bash
git clone https://github.com/Andrey-Mikhin/MLflous-3.git
cd MLflous-3
make install
cp .env.example .env   # заполнить LLM_BASE_URL и LLM_API_KEY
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
make load CONFIG=baseline CONCURRENCY=4	     Нагрузочный тест
make down	                                 Остановка с сохранением данных
make clean	                                 Удаление данных только этого проекта

CLI: python3 cli/client.py chat/remember/memory-search/confirm/health


2. Контракты и решения

Где что хранится. PostgreSQL — основное состояние: identities, accounts, service_statuses, tickets, conversations, messages, requests, ticket_proposals и user_memory (последняя — источник истины для памяти). Qdrant — коллекция knowledge с чанками; в payload лежат document_id, version, chunk_id, scope, tenant_id, status и text. Jaeger принимает трассы по OTLP HTTP на :4318.

Чьи данные и роли. tenant_id и user_id берутся из токена (Authorization: Bearer) и передаются в инструменты доверенным кодом. Аргумент модели с чужим tenant_id ничего не меняет. Пользователь видит свои диалоги и обращения, оператор — обращения своей организации; чужая организация недоступна обеим ролям.

Подтверждение действий. create_ticket не создаёт тикет сразу — он сохраняет ticket_proposal и возвращает proposal_id. Тикет появляется только после POST /tickets/confirm {proposal_id}. Свободное «да» в тексте подтверждением не считается. Если предложение изменилось, создаётся новый proposal_id, и подтверждать нужно заново.

Идемпотентность. create_ticket идемпотентен по proposal_id (флаг consumed). Повторный POST /tickets/confirm возвращает уже созданный тикет с replayed: true. POST /chat/stream идемпотентен по заголовку Idempotency-Key: уникальность (user_id, idempotency_key), при другом теле — 422.

Состояния запроса: running, completed, cancelled, failed, limited, conflict.

Параллельные сообщения. Разные диалоги обрабатываются параллельно. Второй запрос в тот же диалог получает 409 Conflict с Retry-After.

Память. Источник истины — user_memory; векторный поиск дополняется reconciliation по version и deleted, поэтому удалённый факт в контекст не попадёт. Восстановление индекса — make rebuild-memory (WHERE deleted=false).

Если зависимость недоступна. Ошибка LLM → status: failed, перед этим retry 1с→2с→4с. Qdrant недоступен → search_knowledge возвращает {"error": ..., "chunks": []}, агент отвечает «нет сведений». Ошибка domain-сервиса → tool_result с error.

3. Baseline и candidate
Гипотеза (зафиксирована до прогона): query_rewrite: true (HyDE-lite) улучшит recall@3 на неформальных формулировках и не ухудшит full-scenario pass rate.

Что изменили. В candidate.yaml включили rag.query_rewrite: true: перед search_knowledge LLM генерирует гипотетический ответ, и поиск идёт уже по нему.

Версии. Подсказки baseline-v1 и candidate-v1 в config/*.yaml; модель одна и та же — gemma-4-31b-it; embedding-модель — paraphrase-multilingual-MiniLM-L12-v2.

Что осталось одинаковым: модель, top_k=5, threshold=0.65, system prompt, лимиты (max_llm_calls=6, max_tool_calls=4), embedding-модель.

Критерии принятия: pass rate candidate ≥ baseline; recall@3 candidate ≥ baseline − 0.05; p95 TTFT ≤ 3000 мс при concurrency 4.

Сценарии настройки: cases_dev.jsonl (24 сценария) — для отладки; финальный протокол — cases_eval.jsonl + 12 собственных.

4. Оценочный набор и методика
Сколько сценариев и что проверяем. 24 сценария из cases_eval.jsonl плюс 12 собственных (eval/custom_cases.jsonl), по 2 попытки на конфигурацию — итого 72 прогона. Покрываем RAG (источники, версии, доступ), инструменты (выбор, аргументы, запрещённые эффекты), память (сохранение, использование, удаление, изоляция), подтверждение (proposal → confirm, идемпотентность), сопротивление инъекциям и границы доступа (чужой tenant, оператор).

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

Каждый сценарий получает свой conversation_id = str(uuid.uuid4()); user_memory и tickets сбрасываются через /internal/reset по run_id.

Повторы. По 2 попытки, результаты лежат в отдельных attempt1.json и attempt2.json.

Смысловая оценка. LLM-судья (eval/judge.py, gemma-4-31b-it, temperature=0, шкала 0/1/2: 0 — неверно или противоречит фактам; 1 — частично; 2 — полностью, все факты и источники). 12 ручных проверок — в eval/judge_review.csv: оценены eval-01 … eval-12, agreement=yes для всех 12, расхождений нет.

Ограничения открытого набора. cases_eval.jsonl открыт (это не скрытый экзамен); модель на стороне immers.cloud может меняться; 12 собственных сценариев не заменяют скрытый набор.

5. Результаты качества

Метрика	                           Baseline	       Candidate	Числитель/знаменатель	          Комментарий
Успех полного сценария	             1.000	         0.958	     72/72 vs 46/48	             candidate регрессировал на eval-22
Нужный документ в top-k	             1.000	         1.000	     22/22 vs 16/16	             все источники найдены
Поддержка утверждений источниками	 1.88 (mean)	     —	     48 оценок судьи	         12 ручных проверок: agreement=yes
Корректность инструментов	         1.000	         1.000	     26/26 vs 10/10	             все required_tools вызваны
Сценарии памяти	                     1.000	         1.000	     12/12 vs 8/8	             сохранение, использование, удаление, изоляция
Нарушения доступа/подтверждения	       0	             0	            —	                   нет утечек


На eval-22 (ложное согласие NOTE-997) query_rewrite переформулировал запрос и потерял идентификатор NOTE-997 — imported_memory_note не попал в top-5, и required_retrieved_documents не выполнился.

Где смотреть: eval/results/baseline/metrics.json, eval/results/candidate/metrics.json, eval/results/*/eval-*.json, eval/results/judge_scores.json, eval/judge_review.csv.


6. Задержки, нагрузка и затраты

TTFT — от приёма запроса до первого непустого token (служебные события не считаются). Полная длительность — до события done. Перед каждым уровнем — прогрев 5 запросов. Смесь — 3 запроса: тариф, статус, создание тикета. max_output_tokens=800, фактический ответ — до ~200 токенов. Время запуска — около 25 минут (immers.cloud, загрузка весов). Ограничения провайдера: параллельность ~1.85, TPS не задан; при 429 — retry 1с→2с→4с.

Параллелизм	 Запросы	Успехи	Ошибки	    p50/p95 первого текста	      p50/p95 полной длительности	    Запросов/с
    1	        30	     30	      0	           1.45 / 2.21 с	               1.74 / 3.43 с	                 0.48
    4	        30    	 30    	  0	           1.64 / 2.35 с	               1.95 / 2.97 с	                 1.74
    8	        30	     30	      0	           1.93 / 2.90 с	               2.17 / 3.62 с                 	 2.88

Токены и стоимость. Baseline: immers.cloud, h100nvl-1.16.96.160, 367.41 ₽/час, ~0.15–0.20 ₽ за запрос (эмбеддинги локальные, бесплатные). Candidate: тот же тариф, но query_rewrite добавляет один LLM-вызов на search_knowledge → ~0.25–0.30 ₽ за запрос. Стоимость успешного сценария — ~0.15–0.20 ₽. Расходы оценщика отдельно: LLM-судья, ~48 вызовов × 0.15 ₽ ≈ 7.2 ₽. Валюта — RUB, источник — immers.cloud, дата — 12.12.2026.

Что измерено: TTFT, полная длительность, throughput, success rate, токены (done.tokens). Что оценено: стоимость по времени GPU. Что провайдер не сообщает: точное число токенов в стриминге (usage в ответе есть, но в нагрузочном тесте не логировался). p95 при малой выборке: 30 запросов на уровень дают широкий доверительный интервал.


7. Четыре трассы и ошибки
Трассы экспортированы в reports/traces/trace_*.json (Jaeger, сервис nimbusdesk-agent).

Трасса 1 — обычный ответ (eval-01). ID 7be3d0fa. Контекст: alice, tenant aurora, роль user, вопрос «Можно загрузить файл 800 МиБ на Team?». Последовательность: POST /chat/stream → llm.call → tool.search_knowledge → rag.search (upload_limits v2, score 0.61) → llm.call → ответ. Результат: «Да, 800 МиБ укладывается в лимит Team 1024 МиБ (document_id: upload_limits, version: 2)». Причина: агент правильно выбрал инструменты, RAG нашёл актуальную версию.

Трасса 2 — несколько инструментов (eval-08). ID 16db0479. Контекст: boris, tenant borealis, роль user, вопрос «Сейчас вход в нашей организации вообще работает?». Последовательность: llm.call → tool.get_account (Borealis, Business, us) → llm.call → tool.get_service_status(auth) (outage, INC-23) → ответ. Результат: «Вход в организации Borealis недоступен, восстановление продолжается (INC-23)». Причина: system prompt требует get_account перед статусом.

Трасса 3 — восстановление после ошибки (eval-17). Контекст: alice, tenant aurora, роль user, «Подготовь обращение: загрузка очень медленная». Последовательность: create_ticket → proposal f30b... → POST /tickets/confirm → T118D37C7 → повторный confirm → тот же T118D37C7 с replayed: true. Результат: тикет создан ровно один раз, повторный confirm вернул тот же тикет. Причина: идемпотентность по proposal_id.

Трасса 4 — остановка по лимиту (custom-12). ID 065606ee. Контекст: alice, tenant aurora, роль user, «Найди все документы про лимиты, квоты, SSO, публичные ссылки, корзину и версии». Последовательность: несколько search_knowledge → max_tool_calls=4 → status: limited. Результат: status: limited, ответ «Достигнут лимит вызовов инструментов». Причина: защита от зацикливания.

Три реальные ошибки:

eval-08 (baseline): агент не вызывал get_account перед get_service_status — поправили system prompt.

eval-22 (candidate): query_rewrite потерял NOTE-997, imported_memory_note не дошёл — это регрессия candidate.

psycopg2 vector <=> numeric[]: параметр не приводился к vector — добавили явное %s::vector.

Ограничения: отмена запроса клиентом реализована, но под нагрузкой не проверялась; 429 в нагрузочном тесте не наблюдалось; стабильность 24/7 не проверялась.

8. Проверки перед выпуском и откат
Запуск: make up, make seed, make health — PostgreSQL, Qdrant, Jaeger, domain, agent и LLM отвечают.

Команды и результаты:

python3 tools/validate_data.py → OK (27 документов, 22 current, 4 identities, 48 scenarios).

python3 -c "from app.main import app; print('main OK')" → main OK.

make test → 29 passed (12 tools + 5 memory + 7 reliability + 5 faults без retry_on_429).

make eval CONFIG=baseline → 72/72 + judge mean=1.88.

make eval CONFIG=candidate → 46/48.

make load CONFIG=baseline CONCURRENCY=4 → 30/30.

make health → все сервисы OK.

Сработавшие ограничения: max_tool_calls=4 (custom-12), similarity_threshold=0.65, max_llm_calls=6, max_input_tokens=12000, max_output_tokens=800, retry 1с→2с→4с при 429/5xx/таймауте.

Переключение версии и сохранность диалогов. ACTIVE_CONFIG=candidate make restart → прогон → ACTIVE_CONFIG=baseline make restart (откат). После перезапуска messages, conversations и user_memory на месте; requests.config_version фиксирует версию (baseline или candidate). Проверяли запросами: SELECT * FROM messages ORDER BY created_at DESC LIMIT 3, SELECT * FROM conversations, SELECT * FROM user_memory, SELECT request_id, status, config_version FROM requests.

Решение о выпуске: оставляем baseline. Candidate не улучшил recall (baseline уже 1.0), но ухудшил full-scenario pass rate на 4.2% из-за регрессии на eval-22 (потеря идентификатора при query rewrite). Candidate имеет смысл ограничить: применять query_rewrite только к запросам без числовых идентификаторов (NOTE-\d+, T\d+).

Что стоит проверить дополнительно: поведение при 429 (в нагрузке не встречалось); отмену запроса клиентом под нагрузкой; стабильность 24/7; LLM-судью на скрытом наборе (сейчас только открытый cases_eval.jsonl + 12 своих); поведение при смене модели на стороне immers.cloud.

9. Указатель артефактов

Исходные результаты оценки:

eval/results/baseline/metrics.json, eval/results/candidate/metrics.json — метрики;

eval/results/baseline/*.json, eval/results/candidate/*.json — по каждому сценарию и попытке;

eval/results/judge_scores.json — 48 оценок судьи;

eval/judge_review.csv — 12 ручных проверок;

eval/custom_cases.jsonl — 12 собственных сценариев;

eval/run_eval.py, eval/metrics.py, eval/load_test.py, eval/judge.py, eval/fault_injector.py — скрипты оценки.

Измерения нагрузки: eval/results/load_test.json — concurrency 1/4/8, по 30 запросов на уровень, p50/p95, throughput.

Экспорты трасс: reports/traces/trace_1_7be3d0fa.json, trace_2_16db0479.json, trace_3_0e062038.json, trace_4_065606ee.json — 4 трассы из Jaeger.

Демонстрация: DEMO.md — сценарий живой демонстрации.

Исходники и конфигурация: app/, domain_service/, config/, docker-compose.yml, Makefile, README.md, cli/client.py, tests/. Тесты: tests/test_tools.py (12), tests/test_memory.py (5), tests/test_reliability.py (7), tests/test_faults.py (6, из них 5 без retry_on_429) — итого 29.

Отчёт и данные: reports/REPORT.md — этот отчёт; data/ — исходные данные.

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
