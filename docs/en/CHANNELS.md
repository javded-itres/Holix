# Chat channels

Telegram and MAX stay built in. Any other network is a separate package. The package does not edit Holix core and does not reimplement `/help`, `/new`, `/status`, or the other host commands. The agent tools, including `send_chat_files`, are the same ones the messenger hosts use.

## Contract

```python
from holix_sdk.channels import Channel, Transport

class SlackChannel(Channel):
    name = "slack"
    transport = Transport.HTTP  # HTTP, WEBSOCKET, SSE, or GRPC

    async def send(self, peer_id, reply):
        ...  # push reply.text and reply.files
```

Register it in one of two ways:

- entry point group `holix.channels` → `package.module:get_channel`
- host extension method `register_channels(bucket)` that appends a `Channel`

`packages/holix-channel-demo` is a working HTTP example.

Restart the gateway after installing the package. Holix mounts the built-in route and starts `run()` when the package overrides it (Slack socket mode, a Discord gateway, a private gRPC port).

## Transports

| Transport | Built-in route | What the package still does |
|-----------|----------------|-----------------------------|
| `http` | `POST /v1/channels/<name>` JSON `{peer_id, text}` → `{text, files}` | Verify the remote signature inside `send` or by subclassing, and set `shared_secret_env` |
| `sse` | `POST /v1/channels/<name>/stream` as `text/event-stream` (`content`, then `done`) | Same secret check |
| `websocket` | `GET /v1/channels/<name>/ws` text frames of the same JSON | Same secret check |
| `grpc` | not on the HTTP port | Set `grpc_bind` to `host:port`. Service `holix.channels.v1.Channel`, method `Post`, JSON bytes in and out. Requires `grpcio` in the Holix environment |

`GET /v1/channels/<name>/commands` returns the shared slash menu.

If `shared_secret_env` is set, every built-in HTTP, SSE, and WebSocket call must send header `X-Holix-Channel-Token` with that env value. A channel aimed at the public internet sets this. The header is not a Holix API key.

A gRPC client uses the raw codec, not a generated protobuf stub. `grpc_bind` such as `127.0.0.1:50061` is the listen address.

## Turn

`peer_id` becomes the conversation `ch_<channel>_<profile>_<peer>`. `/commands` go through the same handler as the TUI and the messengers. Other text starts an agent turn on that profile. `send_chat_files` delivers paths through the channel `send` method and the reply `files` list.

`/new` starts a new conversation id for that peer. The channel does not keep its own copy of the command table.
