# Holix как фреймворк для агентов

Holix уже запущенный агент. Свой агент собирается рядом с ним двумя способами. Шлюз, Telegram, MAX, медиа и старые импорты инструментов при этом остаются рабочими.

## 1. Приложение без импорта Holix

Мобильное приложение, сайт или сервис на другом языке ходят в шлюз по HTTP.

```bash
holix gateway start
```

Один ответ:

```bash
curl -s http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer hx_ВАШ_КЛЮЧ" \
  -H "Content-Type: application/json" \
  -d '{"model":"default","messages":[{"role":"user","content":"Сколько будет 2+2?"}]}'
```

Поток событий (`assistant.delta`, `tool.started`, `run.completed`):

```bash
curl -N http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer hx_ВАШ_КЛЮЧ" \
  -H "Content-Type: application/json" \
  -d '{"model":"default","messages":[{"role":"user","content":"Найди файл README"}],"stream":true}'
```

Ключ создаётся в профиле. Полный список маршрутов: [GATEWAY_API.md](GATEWAY_API.md). Приложение не импортирует `Holix` и `holix_sdk`.

## 2. Свой инструмент в пакете Python

Пакет регистрируется точкой входа. Holix подхватывает его при старте. Ядро не правят.

Дерево:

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
        self.description = "Повторить текст пользователя."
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
        commands.append(SlashCommandSpec(command="/echo", description="Повторить текст"))


def get_agent_extension() -> EchoExtension:
    return EchoExtension()
```

Установка и проверка:

```bash
uv pip install -e ./echo_agent
holix extensions agent-list
holix -p default run "вызови echo с текстом привет"
```

`BaseTool` из `holix.core.framework` — тот же класс, что `holix.core.tools.base.BaseTool`. Импорт `from core...` внутри самого Holix указывает на эти же модули. Образец в репозитории: `packages/holix-extension-demo` (`demo_echo` и `/demo`).

Если `requires_holix` новее установленного Holix, в журнал пишется предупреждение. Пакет всё равно загружается. То же с `holix_sdk.__api_version__`, когда он не равен `1`.

## 3. Свой процесс, тот же агент

Скрипт собирает агента так же, как CLI. Профиль и модель берутся из `~/.holix/profiles/<имя>`.

```python
import asyncio

from holix.core.framework import build_agent


async def main() -> None:
    agent, container = await build_agent("default", execution_mode="react")
    try:
        answer = await agent.run("Назови один файл в текущем каталоге", "script")
        print(answer)
    finally:
        await agent.close()
        await container.close()


asyncio.run(main())
```

`execution_mode="react"` действует только на этот процесс. Граф остаётся тем, который выбран в профиле. Пустой профиль не создаётся сам: сначала `holix -p default` или существующий профиль.

Память этого процесса своя: `data/memory/framework/` внутри каталога профиля. Основная база агента не открывается. Свой каталог задаётся так: `build_agent(..., memory_path="/путь/к/памяти")`. `memory=False` выключает долгую память и не открывает Chroma. `auto_skills=False` не предлагает и не записывает навык после хода. Обычный агент Holix этот выключатель не меняет.

Этот процесс не запускает TUI, Telegram, MAX и голос. Инструменты этих экранов (`send_chat_files`, `device_action`, `request_admin_support`) в список не попадают. Своё расширение передаётся в `extensions` и встаёт в тот же ход: инструменты, middleware модели и хуки цикла.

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

## 4. Свой экран со слэш-командами

Экран реализует `AgentHost`. Эти методы уже есть у TUI, Telegram и голосовой страницы. Остальные команды необязательны: маршрутизатор проверяет их наличие.

```python
from holix.core.framework import AgentHost


class Page:
    streaming_enabled = True

    def transcript_write(self, content) -> None:
        print(content)

    def action_help(self) -> None:
        self.transcript_write("/help — список команд")

    def action_clear_chat(self) -> None:
        self.transcript_write("диалог очищен")

    def _refresh_status_bar(self) -> None:
        return None


page = Page()
assert isinstance(page, AgentHost)
```

Команды Telegram идут через `holix_sdk.host`: `AgentCommands` и `normalize_slash_input`. Голосовая страница вызывает их так же.

## Что не меняется

Колесо Holix по-прежнему одно: `cli`, `core`, `api`, `integrations`, `holix_media`. Telegram, MAX и медиа включены как раньше. Новый агент — отдельный пакет с точкой входа, а не каталог внутри `core/`.
