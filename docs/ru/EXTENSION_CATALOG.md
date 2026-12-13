# Каталог расширений Holix

Готовые пакеты вокруг агента. Ядро Holix их не содержит: пакет ставится рядом и находится по entry point или по папке. Как писать свой пакет: [EXTENSIONS.md](EXTENSIONS.md). API автора: [holix-sdk](HOLIX_SDK.md).

После установки перезапустите шлюз: `holix gateway restart`. Проверка: `holix extensions list` и `holix extensions agent-list`.

## Как ставить

Один и тот же пакет можно поставить двумя способами.

В окружение Holix:

```bash
git clone <адрес>
cd <каталог>
uv pip install -e .
```

Папкой профиля, без публикации в индекс пакетов:

```bash
mkdir -p ~/.holix/profiles/default/extensions
ln -sfn "$(pwd)" ~/.holix/profiles/default/extensions/<имя>
```

На сервере общая папка для всех профилей — `/var/lib/holix/extensions/<имя>`. Удалили папку или пакет — расширение выгружается.

Приватный репозиторий открывается только тем, кому выдан доступ. Ссылка на GitHub при этом та же.

## В ядре

| Имя | Зачем | Что делает | Установка |
|-----|--------|------------|-----------|
| Telegram | Бот в Telegram | Команды, голос, доступ по user id, шлюз сообщений | Уже в Holix. Настройка: [TELEGRAM.md](TELEGRAM.md) |
| MAX | Бот в мессенджере MAX | То же для MAX | Уже в Holix. Настройка: [MAX.md](MAX.md) |

Исходники ядра: [github.com/javded-itres/Holix](https://github.com/javded-itres/Holix).

## Публичные пакеты

### holix-sdk

Не расширение агента, а стабильный API, из которого пишутся расширения. Импорт только `holix_sdk`, без `core` Holix.

- Git: [javded-itres/holix-sdk](https://github.com/javded-itres/holix-sdk)
- Установка: `pip install holix-sdk`

### holix-media

Агент рисует картинки и видео и отправляет файлы в Telegram и MAX. В ядро это не встроено.

- Умеет: tools `generate_image` и `generate_video`, слэш `/imagine`, CLI `holix media imagine` и `holix media video`, провайдеры LiteLLM, OpenAI и xAI
- Git: [javded-itres/holix-media](https://github.com/javded-itres/holix-media)
- Установка: `git clone` и `uv pip install -e .` в то же окружение, что и Holix. Нужны Holix ≥ 1.1 и ключ выбранной модели

### holix-voice-ui

Страница живого голосового диалога. Сам голос по-прежнему на шлюзе `/v1/voice/live`. Пакет только открывает экран и команду `holix voice`.

- Git: [javded-itres/holix-voice-ui](https://github.com/javded-itres/holix-voice-ui)
- Установка: Holix подхватывает пакет сам, когда он есть в окружении. Точка входа `holix.extensions` → `voice_ui`
- Приложения Mac, iPhone, Android и Windows живут отдельно: [Holix Dialogue](https://github.com/javded-itres/holix-dialogue)

### mcp-collabora-holix

MCP-сервер, не пакет `holix.extensions`. Читает и правит DOC, XLS, PPT и файлы LibreOffice в одной папке. Collabora Online показывает тот же файл в браузере.

- Git: [javded-itres/mcp-collabora-holix](https://github.com/javded-itres/mcp-collabora-holix)
- Установка: как MCP-сервер Holix, каталог документов передаётся аргументом. См. README репозитория и [MCP.md](MCP.md)

## Приватные расширения шлюза

Их ставит прод [holix-billing-deploy](https://github.com/javded-itres/holix-billing-deploy). Локально — тот же `git clone` и `uv pip install -e .` либо симлинк в `extensions/`.

### holix-auth

Вход Apple или Google создаёт ключ диалога. Маршруты `GET /v1/auth/providers` и `POST /v1/auth/session`. В ядро не входит.

- Git: [javded-itres/holix-auth](https://github.com/javded-itres/holix-auth)
- Точка входа: `holix.extensions` → `auth`
- Google включается переменной `HOLIX_GOOGLE_CLIENT_ID`. Аудитория Apple — `HOLIX_APPLE_AUDIENCE`, по умолчанию `ai.holix.dialogue,ai.holix.dialogue.mac`

### holix-telegram-billing

Платные тарифы в Telegram: ЮKassa, Telegram Stars и демо-режим. Меню оплаты и ограничение сообщений. Код биллинга не попадает в ядро.

- Git: [javded-itres/holix-telegram-billing](https://github.com/javded-itres/holix-telegram-billing)
- Данные: `~/.holix/profiles/<профиль>/data/billing/state.json`
- Включение и тарифы — переменные `HOLIX_BILLING_*` в `.env` профиля

### holix-max-billing

То же для MAX: тарифы, пакеты запросов, ЮKassa. В MAX нет встроенных платежей, оплата идёт ссылкой.

- Git: [javded-itres/holix-max-billing](https://github.com/javded-itres/holix-max-billing)
- Установка папкой: `ln -sfn <клон> ~/.holix/extensions/holix-max-billing`
- Переменные: `HOLIX_MAX_BILLING_ENABLED`, провайдеры, тарифы и id администраторов

### holix-billing-console

Веб-консоль подписок и выручки для обоих биллингов. Sidecar шлюза, по умолчанию порт `8091`.

- Git: [javded-itres/holix-billing-console](https://github.com/javded-itres/holix-billing-console)
- Нужен хотя бы один биллинг в `extensions/` и пароль `HOLIX_BILLING_CONSOLE_PASSWORD`

### holix-user-settings

Мини-приложение настроек в Telegram и MAX: профиль, хранилище секретов и фоновые процессы. Агент сначала смотрит сейф, потом спрашивает человека.

- Git: [javded-itres/holix-user-settings](https://github.com/javded-itres/holix-user-settings)
- Sidecar на порту `8095`, команда мессенджера `/settings`
- Данные: `~/.holix/profiles/<профиль>/data/extensions/user_settings/`

### holix-prometheus

Метрики агента и LLM по профилям и отдельный Prometheus endpoint. Штатный `/metrics` ядра не меняется.

- Git: [javded-itres/holix-prometheus](https://github.com/javded-itres/holix-prometheus)
- Endpoint: `GET /extensions/prometheus/metrics`
- В комплекте заготовки дашбордов Grafana

### holix-alice

Навык Яндекс Алисы: вебхук навыка на шлюзе Holix.

- Git: [javded-itres/holix-alice](https://github.com/javded-itres/holix-alice)
- На проде вебхук: `https://messengers.holix-agent.ru/alice/webhook`

### holix-agent-metrics

Считает время агента, время LLM и токены и отдаёт их в метрики Holix Studio. Каналы: Studio, Telegram, MAX и CLI.

- Git: [javded-itres/holix-agent-metrics](https://github.com/javded-itres/holix-agent-metrics)
- Точки входа: `holix.agent.extensions` → `agent_metrics` и host-проверка здоровья

### holix-studio-telegram

Незнакомый человек пишет боту Studio и получает короткое представление и ссылку на сайт. Ответ «Да» запрашивает у Studio приглашение на бесплатный план. Свои организации переключаются командой `/orgs`.

- Git: [javded-itres/holix-studio-telegram](https://github.com/javded-itres/holix-studio-telegram)
- Нужны `STUDIO_PUBLIC_URL`, адрес HTTP Studio и общий секрет онбординга

## Holix Studio и плагины Workspace

### holix-studio

IDE поверх агента: дерево проекта, редактор, чат, настройки профиля. Лицензия отдельно от MIT-ядра, репозиторий закрытый.

- Git: [javded-itres/holix-studio](https://github.com/javded-itres/holix-studio)
- Запуск рядом с Holix: `uv sync --extra studio`, затем `holix studio serve`
- Одноместный публичный вариант и установщик: [holix-studio-ce](https://github.com/javded-itres/holix-studio-ce). Облако для команд: [holix-studio.ru](https://holix-studio.ru)

### holix-plugin-sdk

API пакетов Workspace. Плагин импортирует `holix_plugin`, а не закрытый код Studio.

- Git: [javded-itres/holix-plugin-sdk](https://github.com/javded-itres/holix-plugin-sdk)
- Установка при разработке: `pip install -e ../holix-plugin-sdk`

Плагины ниже ставятся архивом: `python3 scripts/package_zip.py`, затем в Workspace → Плагины → Архив.

| Плагин | Зачем | Git |
|--------|--------|-----|
| Календари | Неделя, месяц и день. Google, Apple, Яндекс и свой календарь. Агент создаёт события | [holix-plugin-calendars](https://github.com/javded-itres/holix-plugin-calendars) |
| Trello | Доски, списки, карточки и комментарии. Ключ хранится в пакете | [holix-plugin-trello](https://github.com/javded-itres/holix-plugin-trello) |
| Kaiten | Доски, колонки, карточки и комментарии | [holix-plugin-kaiten](https://github.com/javded-itres/holix-plugin-kaiten) |
| Jira | Проекты, задачи, переходы и комментарии | [holix-plugin-jira](https://github.com/javded-itres/holix-plugin-jira) |
| amoCRM | Сделки, контакты, задачи и воронки. Опрос новых сделок | [holix-plugin-amocrm](https://github.com/javded-itres/holix-plugin-amocrm) |
| Консультант сайта | Виджет, лиды, воронка, журнал и промпт консультанта | [holix-plugin-site-consultant](https://github.com/javded-itres/holix-plugin-site-consultant) |

## Рядом с агентом, но не расширения

| Продукт | Зачем | Git |
|---------|--------|-----|
| Holix Dialogue | Голос: веб, Mac, iPhone, Android, Windows | [holix-dialogue](https://github.com/javded-itres/holix-dialogue) |
| Holix Link | Доступ к папке за NAT без полного агента на компьютере пользователя | [Holix-Link](https://github.com/javded-itres/Holix-Link), `pipx install Holix-Link` |
