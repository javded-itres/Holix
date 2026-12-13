# Holix Documentation (English)

Holix is a self-improving AI agent: memory, skills, MCP, CLI, TUI, API gateway, Telegram, and MAX.

**Install:** `uv tool install Holix` or see [INSTALLATION.md](INSTALLATION.md) (local **uv** path vs **Docker**).

> **Follow development:** [Telegram @helix_agent](https://t.me/helix_agent)

---

## Start here

| Step | Document |
|------|----------|
| 1. Install | [INSTALLATION.md](INSTALLATION.md) |
| 2. First run checklist | [START_HERE.md](START_HERE.md) |
| 3. Full learning path | [USER_GUIDE.md](USER_GUIDE.md) |
| Local IDE (one user) | [Holix Studio CE](https://github.com/javded-itres/holix-studio-ce) |

---

## Documentation map

### Install & configure

- [INSTALLATION.md](INSTALLATION.md) — Path A: uv / pipx · Path B: Docker
- [START_HERE.md](START_HERE.md) — checklist + command cheat sheet
- [CONFIGURATION.md](CONFIGURATION.md) — `.env`, YAML layers
- [MODELS.md](MODELS.md) — providers, `agent_models`, fallbacks
- [PROFILES.md](PROFILES.md) — isolation, SOUL/USER, jail, keys
- [PROFILE_ENCRYPTION.md](PROFILE_ENCRYPTION.md) — at-rest encryption

### Using Holix

- [TUI.md](TUI.md) — queue, todos, live process bar, copy
- [SLASH_COMMANDS.md](SLASH_COMMANDS.md) · [EXECUTION_MODES.md](EXECUTION_MODES.md)
- [CODE_MODE.md](CODE_MODE.md) — `run_code` / `tools_presentation`
- [CLI.md](CLI.md) — complete command reference
- [HUB.md](HUB.md) · [BROWSER_TOOLS.md](BROWSER_TOOLS.md) · [TOOLS.md](TOOLS.md) — `lsp`, `tool_search`, `send_chat_files`, `self_diagnose`, `research_site_pages`
- [MCP.md](MCP.md) · [MEMORY.md](MEMORY.md) — Chroma or pgvector

### Agents & automation

- [SUBAGENTS.md](SUBAGENTS.md) — types (TUI + Telegram/MAX), spawn, **supervisor**
- [ACP.md](ACP.md) — out-of-process coding agents (`run_acp_agent`)
- [A2A.md](A2A.md) · [LAUNCH.md](LAUNCH.md) · [CRON.md](CRON.md)
- [SUBAGENT_SUPERVISOR.md](SUBAGENT_SUPERVISOR.md) — design notes

### Integrations & API

- [TELEGRAM.md](TELEGRAM.md) · [MAX.md](MAX.md) · [CHANNELS.md](CHANNELS.md) — Slack, Discord, and other networks as packages
- [GATEWAY.md](GATEWAY.md) · [GATEWAY_API.md](GATEWAY_API.md)
- [Holix Studio CE](https://github.com/javded-itres/holix-studio-ce) — single-user local IDE (landing + Holix installer)
- [Holix Studio Cloud](https://holix-studio.ru) — teams and hosted Studio

### Extensions ecosystem

- [holix-sdk](https://github.com/javded-itres/holix-sdk) — separate package (PyPI: `holix-sdk`)
- [EXTENSION_CATALOG.md](EXTENSION_CATALOG.md) — ready-made extensions: purpose, features, Git, and install
- [EXTENSIONS.md](EXTENSIONS.md) — create extensions (step-by-step, mirrored in holix-sdk repo)
- [BUILD_WITHOUT_HOLIX.md](BUILD_WITHOUT_HOLIX.md) · [EXTENSION_GATEWAY.md](EXTENSION_GATEWAY.md)

### Security & operations

- [SECURITY.md](SECURITY.md) · [TERMINAL_SECURITY.md](TERMINAL_SECURITY.md)
- [DEPLOYMENT.md](DEPLOYMENT.md) · [LOGS.md](LOGS.md) · [DOCTOR.md](DOCTOR.md) · [TROUBLESHOOTING.md](TROUBLESHOOTING.md)

### Internals

- [ARCHITECTURE.md](ARCHITECTURE.md) · [CHANGELOG.md](../CHANGELOG.md) · [PYPI.md](PYPI.md)

---

## Russian

[../ru/README.md](../ru/README.md)

**Website:** [holix-agent.ru/docs](https://holix-agent.ru/docs)
