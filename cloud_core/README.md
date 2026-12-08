# Jarvis Cloud Core (24/7)

> **Джарвис в Telegram (бот + Mini App + память + синхронизация с ноутбуком): см. [TELEGRAM_JARVIS.md](TELEGRAM_JARVIS.md).**

Облачная часть Джарвиса на VPS (Ubuntu + Docker). Ноутбук может быть выключен или во сне — команды ждут в очереди,
а когда он выходит на связь, Windows-нода (`cloud_node.py` в Джарвисе) забирает их и возвращает честный результат:
**готово**, **не выполнено + причина и подсказка** или **нужно подтверждение**.

## Что внутри
| Часть | Где |
|---|---|
| Очередь `queued → running → done / failed / cancelled`, аренда задачи (нода пропала → задача вернётся, после 3 раз — честный провал) | `server.py: Store` |
| Повтор команды с тем же `idempotency_key` / тем же сообщением Telegram не создаёт вторую задачу | `Store.add_task` |
| Карточки подтверждения: опасное (удалить, выключить, отправить…) ждёт «Да» в панели или в Telegram | `Store.decide`, `TelegramBridge` |
| Жёсткий запрет: деньги, пароли и коды, сдача экзаменов — не выполняются даже с «Да» (и ещё раз проверяется на ноутбуке) | `FORBIDDEN` |
| Расписание: `run_at`, `repeat_s` (не чаще раза в минуту) | `Store.due` |
| Wake-on-LAN с проверкой: «разбудил» — только когда нода прислала пульс | `wake_and_verify` |
| LLM-шлюз: провайдеры по очереди, переход дальше при 429 / таймауте / 5xx / битом JSON | `LLMRelay` |
| Веб-панель (тёмная, `#06080c`): ноутбук на связи, команды, карточки, задачи со «Стоп» и причинами провалов | `static/index.html` |

## Установка на VPS
```bash
git clone <ваш репозиторий> && cd jarvis/assistant/cloud_core
cp .env.example .env && nano .env          # ADMIN_TOKEN, NODE_TOKEN (разные, длинные), TG_TOKEN, TG_OWNER_ID …
docker compose up -d --build
curl -s http://127.0.0.1:8787/health
```
Панель слушает только `127.0.0.1`. Наружу — через Tailscale (`tailscale serve --bg 8787` → `https://<vps>.<tailnet>.ts.net`)
или Caddy с HTTPS. Токены по открытому HTTP не передавайте: нода на ноутбуке откажется от адреса не-https (кроме `*.ts.net`
и localhost).

## Подключение ноутбука
1. В `config.toml` Джарвиса:
   ```toml
   [cloud_node]          # не путать с [cloud]: там включение онлайн-ИИ (Groq)
   enabled = true
   url = "https://<vps>.<tailnet>.ts.net"
   node_name = "laptop"
   ```
2. Токен ноды — в окне Джарвиса (POST `/api/cloud/connect`), он сохраняется в Диспетчере учётных данных Windows.
   Голосом токен не принимается (иначе он попал бы в историю).
3. «Статус облака» — проверить связь.

## Telegram
Нужен **отдельный бот** для облака: бот на ноутбуке и облачный бот не могут читать один токен одновременно (409 Conflict).
Облачный бот слушает только `TG_OWNER_ID`: текст → задача; опасное → карточка с кнопками «✅ Да / ✖ Нет»;
результат задачи приходит обратно с причиной провала, если он был.

## Wake-on-LAN
Пакет WoL не проходит через интернет сам по себе. Рабочие варианты:
* домашний Raspberry Pi / роутер с Tailscale как subnet router, `WOL_TARGET` = broadcast-адрес домашней подсети,
  `network_mode: host` в compose;
* либо уже существующий `relay/wake_relay.py` на домашнем устройстве (Telegram-команда «включи ноутбук»).
Если ноутбук не вышел на связь за `WAKE_TIMEOUT` секунд, панель честно пишет «пакет отправлен, но не проснулся»
и что проверить (WoL в BIOS и драйвере; по Wi-Fi пробуждение часто не работает).

## API (Bearer-токен)
`POST /api/tasks {text, idempotency_key?, run_at?, repeat_s?}` · `GET /api/tasks` · `POST /api/tasks/{id}/cancel` ·
`GET /api/approvals` · `POST /api/approvals/{id} {decision: approve|deny}` · `GET /api/nodes` · `GET /api/events?after=` ·
`POST /api/wake` · `POST /api/llm/chat {messages, json_mode?}`.
Нода (токен ноды): `/api/node/heartbeat`, `/api/node/claim {wait≤25}`, `/api/node/result {id, status, result, defect}`,
`/api/node/extend`.

Тесты: `prime/tests/test_stage56_cloud.py`.
