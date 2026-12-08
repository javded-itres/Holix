# holix-channel-demo

Reference channel package. Install it next to Holix and restart the gateway.
Holix mounts `POST /v1/channels/echo` and runs the same slash commands and agent tools as Telegram and MAX.

```python
from holix_sdk.channels import Channel, Transport

class SlackChannel(Channel):
    name = "slack"
    transport = Transport.HTTP  # or WEBSOCKET, SSE, GRPC

    async def send(self, peer_id, reply):
        ...  # push reply.text and reply.files to Slack
```

Entry point group: `holix.channels`. A host extension can also implement `register_channels(bucket)`.
