# Каналы чата

Telegram и MAX остаются встроенными. Любая другая сеть подключается отдельным пакетом. Пакет не меняет ядро Holix и не пишет заново `/help`, `/new`, `/status` и остальные команды хоста. Инструменты агента, включая `send_chat_files`, те же, что у мессенджеров.

## Контракт

```python
from holix_sdk.channels import Channel, Transport

class SlackChannel(Channel):
    name = "slack"
    transport = Transport.HTTP  # HTTP, WEBSOCKET, SSE или GRPC

    async def send(self, peer_id, reply):
        ...  # отправить reply.text и reply.files
```

Регистрация одним из двух способов:

- группа точек входа `holix.channels` → `package.module:get_channel`
- метод host-расширения `register_channels(bucket)`, который добавляет `Channel`

Рабочий HTTP-пример: `packages/holix-channel-demo`.

После установки пакета перезапустите gateway. Holix сам вешает встроенный маршрут и вызывает `run()`, если пакет его переопределил (socket mode Slack, шлюз Discord, свой порт gRPC).

## Транспорты

| Транспорт | Встроенный маршрут | Что остаётся пакету |
|-----------|--------------------|---------------------|
| `http` | `POST /v1/channels/<name>` JSON `{peer_id, text}` → `{text, files}` | Проверка подписи сети и `shared_secret_env` |
| `sse` | `POST /v1/channels/<name>/stream` как `text/event-stream` (`content`, затем `done`) | Та же проверка секрета |
| `websocket` | `GET /v1/channels/<name>/ws`, текстовые кадры с тем же JSON | Та же проверка секрета |
| `grpc` | не на HTTP-порту | `grpc_bind` вида `host:port`. Сервис `holix.channels.v1.Channel`, метод `Post`, на входе и выходе JSON-байты. В окружении Holix нужен `grpcio` |

`GET /v1/channels/<name>/commands` отдаёт общее меню слэш-команд.

Если задан `shared_secret_env`, встроенные HTTP, SSE и WebSocket ждут заголовок `X-Holix-Channel-Token` с этим значением. Канал в интернет без секрета не оставляют. Это не ключ API Holix.

gRPC-клиент использует сырой кодек, без сгенерированного protobuf. `grpc_bind`, например `127.0.0.1:50061`, — адрес прослушивания.

## Ход диалога

`peer_id` становится беседой `ch_<канал>_<профиль>_<peer>`. Команды с `/` идут в тот же обработчик, что у TUI и мессенджеров. Остальной текст запускает ход агента в этом профиле. `send_chat_files` передаёт пути в `send` канала и в список `files` ответа.

`/new` открывает новый id беседы для того же peer. Канал не хранит свою копию таблицы команд.
