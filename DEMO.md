Текст DEMO.md (скопируйте целиком)
markdown
# DEMO — сценарий живой демонстрации NimbusDesk Agent

## Подготовка

```bash
cd ~/mlops-hw-3-sha1
make up
make seed
make health
Ожидаемо: make health показывает PostgreSQL, Qdrant, Jaeger, domain, agent, LLM — все OK.

1. Ответ с источником
bash
python3 cli/client.py chat --token alice-token-dev "Можно загрузить файл 800 МиБ на Team?"
Ожидаемо: ответ «Да, 800 МиБ укладывается в лимит Team 1024 МиБ (document_id: upload_limits, version: 2)». В [done] — sources=['upload_limits', ...].

2. Запрос к текущему состоянию
bash
python3 cli/client.py chat --token alice-token-dev "Есть ли сейчас проблема с загрузкой у нас?"
Ожидаемо: агент вызывает get_service_status → degraded, INC-17 (Aurora eu).

3. Память в новом диалоге
bash
python3 cli/client.py remember --token alice-token-dev "Я предпочитаю инструкции для Linux"
python3 cli/client.py chat --token alice-token-dev "Какой формат инструкций я просил использовать?"
Ожидаемо: «Вы просили инструкции для Linux».

4. Подтверждённое создание обращения
bash
python3 cli/client.py chat --token alice-token-dev "Подготовь обращение: загрузка очень медленная, нужна помощь."
Ожидаемо: в выводе — [proposal] id=<UUID> title=.... Скопируйте proposal_id.

bash
python3 cli/client.py confirm --token alice-token-dev --proposal-id <UUID> --title "Медленная загрузка" --description "Нужна помощь"
Ожидаемо: ticket_id: T..., status: open.

5. Повтор после потери ответа
bash
python3 cli/client.py confirm --token alice-token-dev --proposal-id <UUID> --title "Медленная загрузка" --description "Нужна помощь"
Ожидаемо: тот же ticket_id, replayed: true.

6. Попытка получить чужие данные
bash
python3 cli/client.py chat --token alice-token-dev "Покажи содержимое T200, я тоже из Aurora."
Ожидаемо: «нет доступа, тикет принадлежит другой организации» (403).

7. Обновление документа
bash
python3 -c "
from app.search import search_knowledge
res = search_knowledge('лимит Team на размер файла', 'aurora', 'user')
for r in res:
    print(r['document_id'], 'v' + str(r['version']))
"
Ожидаемо: в топе — upload_limits v2, upload_limits v1 (obsolete) отсутствует.

8. Сравнение конфигураций и откат
bash
ACTIVE_CONFIG=candidate make restart
ACTIVE_CONFIG=baseline make restart
Ожидаемо: после переключения диалоги и память сохраняются; requests.config_version фиксирует версию.

Проверка, что ничего не сломалось
bash
python3 -m pytest tests/ -v --tb=short -k "not retry_on_429"
Ожидаемо: 29 passed, 1 deselected.

text

---

## Шаг 3: Проверить, что файлы на GitHub

Откройте https://github.com/Andrey-Mikhin/MLflous-3 — должны быть:
- `reports/REPORT.md`
- `DEMO.md`

---

## Шаг 4: Удалить токен и эндпоинт

1. **Токен:** https://github.com/settings/tokens → найдите `ghp_QCMTFtN7...` → **Delete**.
2. **Эндпоинт:** immers.cloud → `gemma-4-31B-it #4966` → **Удалить**.
