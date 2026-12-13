# Holix extension catalog

Ready-made packages around the agent. Holix core does not vendor them: a package is installed beside the agent and discovered by an entry point or a folder. To write your own, see [EXTENSIONS.md](EXTENSIONS.md). The author API is [holix-sdk](HOLIX_SDK.md).

After installing, restart the gateway: `holix gateway restart`. Check with `holix extensions list` and `holix extensions agent-list`.

## How to install

The same package can be installed in two ways.

Into the Holix environment:

```bash
git clone <url>
cd <directory>
uv pip install -e .
```

As a profile folder, without publishing to a package index:

```bash
mkdir -p ~/.holix/profiles/default/extensions
ln -sfn "$(pwd)" ~/.holix/profiles/default/extensions/<name>
```

On a server, the shared directory for every profile is `/var/lib/holix/extensions/<name>`. Remove the folder or the package and the extension unloads.

A private repository opens only for people who were granted access. The GitHub URL stays the same.

## In core

| Name | Why | What it does | Install |
|------|-----|----------------|---------|
| Telegram | A Telegram bot | Commands, voice, access by user id, message gate | Already in Holix. Setup: [TELEGRAM.md](TELEGRAM.md) |
| MAX | A MAX messenger bot | The same for MAX | Already in Holix. Setup: [MAX.md](MAX.md) |

Core source: [github.com/javded-itres/Holix](https://github.com/javded-itres/Holix).

## Public packages

### holix-sdk

Not an agent extension. It is the stable API extensions are written against. Import only `holix_sdk`, not Holix `core`.

- Git: [javded-itres/holix-sdk](https://github.com/javded-itres/holix-sdk)
- Install: `pip install holix-sdk`

### holix-media

The agent generates images and video and sends the files to Telegram and MAX. This is not built into core.

- Can: tools `generate_image` and `generate_video`, slash `/imagine`, CLI `holix media imagine` and `holix media video`, LiteLLM, OpenAI, and xAI providers
- Git: [javded-itres/holix-media](https://github.com/javded-itres/holix-media)
- Install: `git clone` and `uv pip install -e .` into the same environment as Holix. Needs Holix ≥ 1.1 and a key for the chosen model

### holix-voice-ui

The live voice conversation page. Speech itself stays on the gateway at `/v1/voice/live`. The package only opens the screen and the `holix voice` command.

- Git: [javded-itres/holix-voice-ui](https://github.com/javded-itres/holix-voice-ui)
- Install: Holix loads the package when it is present in the environment. Entry point `holix.extensions` → `voice_ui`
- The Mac, iPhone, Android, and Windows apps live separately: [Holix Dialogue](https://github.com/javded-itres/holix-dialogue)

### mcp-collabora-holix

An MCP server, not a `holix.extensions` package. It reads and edits DOC, XLS, PPT, and LibreOffice files in one folder. Collabora Online shows the same file in the browser.

- Git: [javded-itres/mcp-collabora-holix](https://github.com/javded-itres/mcp-collabora-holix)
- Install: as a Holix MCP server, with the document directory passed as an argument. See the repository README and [MCP.md](MCP.md)

## Private gateway extensions

Production installs them through [holix-billing-deploy](https://github.com/javded-itres/holix-billing-deploy). Locally, use the same `git clone` and `uv pip install -e .`, or a symlink under `extensions/`.

### holix-auth

Sign in with Apple or Google and receive a dialogue API key. Routes: `GET /v1/auth/providers` and `POST /v1/auth/session`. Not part of core.

- Git: [javded-itres/holix-auth](https://github.com/javded-itres/holix-auth)
- Entry point: `holix.extensions` → `auth`
- Google is enabled with `HOLIX_GOOGLE_CLIENT_ID`. The Apple audience is `HOLIX_APPLE_AUDIENCE`, default `ai.holix.dialogue,ai.holix.dialogue.mac`

### holix-telegram-billing

Paid Telegram plans: YooKassa, Telegram Stars, and a demo mode. Payment menu and a message gate. Billing code stays out of core.

- Git: [javded-itres/holix-telegram-billing](https://github.com/javded-itres/holix-telegram-billing)
- Data: `~/.holix/profiles/<profile>/data/billing/state.json`
- Switch and plans are `HOLIX_BILLING_*` variables in the profile `.env`

### holix-max-billing

The same for MAX: plans, request packs, and YooKassa. MAX has no built-in bot payments, so checkout is a link.

- Git: [javded-itres/holix-max-billing](https://github.com/javded-itres/holix-max-billing)
- Folder install: `ln -sfn <clone> ~/.holix/extensions/holix-max-billing`
- Variables: `HOLIX_MAX_BILLING_ENABLED`, providers, plans, and admin ids

### holix-billing-console

A web console for subscribers and revenue of both billing packages. Gateway sidecar, port `8091` by default.

- Git: [javded-itres/holix-billing-console](https://github.com/javded-itres/holix-billing-console)
- Needs at least one billing package under `extensions/` and `HOLIX_BILLING_CONSOLE_PASSWORD`

### holix-user-settings

A Telegram and MAX settings mini app: profile, a secrets vault, and background processes. The agent checks the vault before asking the person.

- Git: [javded-itres/holix-user-settings](https://github.com/javded-itres/holix-user-settings)
- Sidecar on port `8095`, messenger command `/settings`
- Data: `~/.holix/profiles/<profile>/data/extensions/user_settings/`

### holix-prometheus

Agent and LLM metrics by profile, plus a separate Prometheus endpoint. Core `/metrics` is unchanged.

- Git: [javded-itres/holix-prometheus](https://github.com/javded-itres/holix-prometheus)
- Endpoint: `GET /extensions/prometheus/metrics`
- Grafana dashboard stubs are included

### holix-alice

A Yandex Alice skill: the skill webhook on the Holix gateway.

- Git: [javded-itres/holix-alice](https://github.com/javded-itres/holix-alice)
- Production webhook: `https://messengers.holix-agent.ru/alice/webhook`

### holix-agent-metrics

Reports agent time, LLM time, and tokens into Holix Studio metrics. Channels: Studio, Telegram, MAX, and CLI.

- Git: [javded-itres/holix-agent-metrics](https://github.com/javded-itres/holix-agent-metrics)
- Entry points: `holix.agent.extensions` → `agent_metrics` and a host health probe

### holix-studio-telegram

An unknown person who messages the Studio bot gets a short pitch and a link to the site. Answering “Yes” asks Studio for a free-plan invite. Their own organizations switch with `/orgs`.

- Git: [javded-itres/holix-studio-telegram](https://github.com/javded-itres/holix-studio-telegram)
- Needs `STUDIO_PUBLIC_URL`, the Studio HTTP address, and the shared onboarding secret

## Holix Studio and Workspace plugins

### holix-studio

An IDE on top of the agent: project tree, editor, chat, and profile settings. The license is separate from the MIT core, and the repository is private.

- Git: [javded-itres/holix-studio](https://github.com/javded-itres/holix-studio)
- Run next to Holix: `uv sync --extra studio`, then `holix studio serve`
- The public single-user installer: [holix-studio-ce](https://github.com/javded-itres/holix-studio-ce). Teams: [holix-studio.ru](https://holix-studio.ru)

### holix-plugin-sdk

The Workspace package API. A plugin imports `holix_plugin`, not the private Studio code.

- Git: [javded-itres/holix-plugin-sdk](https://github.com/javded-itres/holix-plugin-sdk)
- For development: `pip install -e ../holix-plugin-sdk`

The plugins below install from a zip: `python3 scripts/package_zip.py`, then Workspace → Plugins → Archive.

| Plugin | Why | Git |
|--------|-----|-----|
| Calendars | Week, month, and day. Google, Apple, Yandex, and a local calendar. The agent creates events | [holix-plugin-calendars](https://github.com/javded-itres/holix-plugin-calendars) |
| Trello | Boards, lists, cards, and comments. The key stays inside the package | [holix-plugin-trello](https://github.com/javded-itres/holix-plugin-trello) |
| Kaiten | Boards, columns, cards, and comments | [holix-plugin-kaiten](https://github.com/javded-itres/holix-plugin-kaiten) |
| Jira | Projects, issues, transitions, and comments | [holix-plugin-jira](https://github.com/javded-itres/holix-plugin-jira) |
| amoCRM | Leads, contacts, tasks, and pipelines. Polls for new leads | [holix-plugin-amocrm](https://github.com/javded-itres/holix-plugin-amocrm) |
| Site consultant | Widget, leads, funnel, journal, and the consultant prompt | [holix-plugin-site-consultant](https://github.com/javded-itres/holix-plugin-site-consultant) |

## Next to the agent, not extensions

| Product | Why | Git |
|---------|-----|-----|
| Holix Dialogue | Voice client: web, Mac, iPhone, Android, Windows | [holix-dialogue](https://github.com/javded-itres/holix-dialogue) |
| Holix Link | Reach a folder behind NAT without a full agent on the user's computer | [Holix-Link](https://github.com/javded-itres/Holix-Link), `pipx install Holix-Link` |
