# Holix as an agent framework

Holix is the running agent. A new agent is built beside it in two ways. The gateway, Telegram, MAX, media, and the existing tool imports keep working.

## 1. An application that does not import Holix

A mobile app, a website, or a service in another language calls the gateway over HTTP.

```bash
holix gateway start
```

One reply:

```bash
curl -s http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer hx_YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"default","messages":[{"role":"user","content":"What is 2+2?"}]}'
```

A stream of events (`assistant.delta`, `tool.started`, `run.completed`):

```bash
curl -N http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer hx_YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"default","messages":[{"role":"user","content":"Find the README"}],"stream":true}'
```

The key belongs to the profile. The route list is [GATEWAY_API.md](GATEWAY_API.md). The application does not import `Holix` or `holix_sdk`.

## 2. A tool in a Python package

The package registers an entry point. Holix loads it on startup. Core stays untouched.

Layout:

```text
echo_agent/
  pyproject.toml
  echo_agent/
    __init__.py
    tool.py
    extension.py
```

`pyproject.toml`:

```toml
[project]
name = "echo-agent"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["Holix>=1.1.24"]

[project.entry-points."holix.agent.extensions"]
echo = "echo_agent.extension:get_agent_extension"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["echo_agent"]
```

`echo_agent/tool.py`:

```python
from holix.core.framework import BaseTool


class EchoTool(BaseTool):
    def __init__(self) -> None:
        super().__init__()
        self.name = "echo"
        self.description = "Repeat the user's text."
        self.risk_level = "no"
        self.parameters = {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        }

    async def execute(self, text: str, **kwargs: object) -> str:
        return text
```

`echo_agent/extension.py`:

```python
from holix.core.framework import AgentExtensionBase, SlashCommandSpec

from echo_agent.tool import EchoTool


class EchoExtension(AgentExtensionBase):
    name = "echo"
    version = "0.1.0"
    requires_holix = ">=1.1.24"
    permissions = frozenset({"tools"})

    def register_tools(self, registry, agent) -> None:
        registry.register(EchoTool())

    def register_slash_commands(self, commands: list) -> None:
        commands.append(SlashCommandSpec(command="/echo", description="Repeat text"))


def get_agent_extension() -> EchoExtension:
    return EchoExtension()
```

Install and try it:

```bash
uv pip install -e ./echo_agent
holix extensions agent-list
holix -p default run "call echo with the text hello"
```

`BaseTool` from `holix.core.framework` is the same class as `holix.core.tools.base.BaseTool`. `from core...` inside the Holix repository is that same module. The repository sample is `packages/holix-extension-demo` (`demo_echo` and `/demo`).

When `requires_holix` is newer than the installed Holix, the log records a warning and the package still loads. The same happens when `holix_sdk.__api_version__` is not `1`.

## 3. Your own process, the same agent

A script builds the agent the way the CLI does. The profile and the model come from `~/.holix/profiles/<name>`.

```python
import asyncio

from holix.core.framework import build_agent


async def main() -> None:
    agent, container = await build_agent("default", execution_mode="react")
    try:
        answer = await agent.run("Name one file in the current directory", "script")
        print(answer)
    finally:
        await agent.close()
        await container.close()


asyncio.run(main())
```

`execution_mode="react"` applies only to this process. The graph stays the one selected in the profile. An empty profile is not created for you: start with `holix -p default` or an existing profile.

This process keeps its own memory under `data/memory/framework/` in the profile directory. It does not open the main agent database. Set the directory with `build_agent(..., memory_path="/path/to/memory")`. `memory=False` turns long-term memory off and does not open Chroma. `auto_skills=False` does not propose or write a skill after the turn. The ordinary Holix agent keeps its own skill setting.

This process does not start the TUI, Telegram, MAX, or voice. Their tools (`send_chat_files`, `device_action`, `request_admin_support`) stay off the list. Pass your own extension in `extensions`. It joins the same turn: tools, model middleware, and cycle hooks.

```python
from holix.core.framework import AgentExtensionBase, build_agent


class EchoExtension(AgentExtensionBase):
    name = "echo"
    permissions = frozenset({"tools"})

    def register_tools(self, registry, agent) -> None:
        registry.register(EchoTool())

    def register_cycle(self, cycle, agent) -> None:
        async def note(ctx, call_next):
            result = await call_next()
            return result

        cycle.on_tool(note)


agent, container = await build_agent("default", extensions=[EchoExtension()])
```

## 4. A screen that runs slash commands

The screen implements `AgentHost`. The TUI, Telegram, and the voice page already have these methods. Other commands stay optional: the router checks for them.

```python
from holix.core.framework import AgentHost


class Page:
    streaming_enabled = True

    def transcript_write(self, content) -> None:
        print(content)

    def action_help(self) -> None:
        self.transcript_write("/help — command list")

    def action_clear_chat(self) -> None:
        self.transcript_write("dialogue cleared")

    def _refresh_status_bar(self) -> None:
        return None


page = Page()
assert isinstance(page, AgentHost)
```

Telegram's commands go through `holix_sdk.host`: `AgentCommands` and `normalize_slash_input`. The voice page calls them the same way.

## What stays the same

The Holix wheel is still one package: `cli`, `core`, `api`, `integrations`, and `holix_media`. Telegram, MAX, and media stay included. A new agent is a package with an entry point, not a directory inside `core/`.
