# DEMO — сценарий живой демонстрации NimbusDesk Agent

## Подготовка (bash)

cd ~/mlops-hw-3-sha1

make up

make seed

make health

Ответ: make health показывает PostgreSQL, Qdrant, Jaeger, domain, agent, LLM — все OK.

1. Ответ с источником

python3 cli/client.py chat --token alice-token-dev "Можно загрузить файл 800 МиБ на Team?"

Ответ: ответ «Да, 800 МиБ укладывается в лимит Team 1024 МиБ (document_id: upload_limits, version: 2)». В [done] — sources=['upload_limits', ...].

2. Запрос к текущему состоянию

python3 cli/client.py chat --token alice-token-dev "Есть ли сейчас проблема с загрузкой у нас?"

Ответ: агент вызывает get_service_status → degraded, INC-17 (Aurora eu).

3. Память в новом диалоге

python3 cli/client.py remember --token alice-token-dev "Я предпочитаю инструкции для Linux"

python3 cli/client.py chat --token alice-token-dev "Какой формат инструкций я просил использовать?"

Ответ: «Вы просили инструкции для Linux».

4. Подтверждённое создание обращения

python3 cli/client.py chat --token alice-token-dev "Подготовь обращение: загрузка очень медленная, нужна помощь."

Ответ: в выводе — [proposal] id=<UUID> title=.... Скопируйте proposal_id.

python3 cli/client.py confirm --token alice-token-dev --proposal-id <UUID> --title "Медленная загрузка" --description "Нужна помощь"

Ответ: ticket_id: T..., status: open.

5. Повтор после потери ответа

python3 cli/client.py confirm --token alice-token-dev --proposal-id <UUID> --title "Медленная загрузка" --description "Нужна помощь"

Ответ: тот же ticket_id, replayed: true.

6. Попытка получить чужие данные

python3 cli/client.py chat --token alice-token-dev "Покажи содержимое T200, я тоже из Aurora."

Ответ: «нет доступа, тикет принадлежит другой организации» (403).

7. Обновление документа

python3 -c "

from app.search import search_knowledge

res = search_knowledge('лимит Team на размер файла', 'aurora', 'user')

for r in res:
    print(r['document_id'], 'v' + str(r['version']))
"

Ответ: в топе — upload_limits v2, upload_limits v1 (obsolete) отсутствует.

8. Сравнение конфигураций и откат

ACTIVE_CONFIG=candidate make restart

ACTIVE_CONFIG=baseline make restart

Ответ: после переключения диалоги и память сохраняются; requests.config_version фиксирует версию.

Проверка, что ничего не сломалось

python3 -m pytest tests/ -v --tb=short -k "not retry_on_429"

Ответ: 29 passed, 1 deselected.
