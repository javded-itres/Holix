# Инструменты coding-агента

Holix не копирует зоопарк из 27 tools. Новые имена ниже — полезная часть Claude Code, Codex и DeepSeek Harness. Все они идут через тот же `BaseTool`, реестр, ActionGuard и workspace jail, что `patch_file` / `grep`.

## Правки файлов: `patch_file` vs `apply_patch`

| Семейство моделей | Что вызывать |
|-------------------|--------------|
| Claude, Qwen, DeepSeek | `patch_file` — точный уникальный `old_string` → `new_string` (или `replacements=[…]`) |
| GPT / Codex | `apply_patch` — документ Codex (`*** Begin Patch` … `*** End Patch`) |

`write_file` — только создать файл или полностью заменить. Поиск — `grep` / `glob`, не `rg` / `find` в шелле. Если команда выглядит как `apply_patch <<'EOF' …`, Holix не исполняет шелл, а направляет в tool `apply_patch`.

`apply_patch` атомарный: любой hunk без точного уникального совпадения валит весь вызов (`code: hunk_mismatch`) и ничего не пишет. `dry_run=true` возвращает diff без записи на диск.

## Вопросы: `ask_user`

Доступен **во всех** слотах (main и субагенты). Параметр `questions` (1–5). У вопроса могут быть кнопки (до 8), `multi_select` и `allow_free_text`.

Старый вызов `question` + `context` работает (оборачивается в `questions[0]`). Цикл агента ждёт ответа или таймаута подтверждения (`code: timeout`).

TUI: модалка с кнопками и полем ввода. Telegram / MAX: inline-кнопки. Свободный текст — ответом на сообщение с вопросом.

## Удалённая оболочка: `ssh_exec`

Одна неинтерактивная команда на другой машине. `host` и `command` — разные аргументы. `host` — алиас из SSH-конфига или `user@host`. Скрипт передаётся в `stdin`. Включён BatchMode: запрос пароля сразу завершается ошибкой. Таймаут по умолчанию 120 секунд, максимум 600.

`run_terminal_command` не выполняет голые `ssh`, `scp` и `sftp`. Перед первым удалённым вызовом задачи откройте навык `holix-ssh` через `skill_view`. При ошибке покажите stderr и остановитесь. Не повторяйте с `ssh -v`.

Локальный запрет секретов профиля на `ssh_exec` не действует: путь вроде `/data/.holix/profiles/default/.env` — это файл на другой машине. Тот же путь в `run_terminal_command` на этом компьютере по-прежнему блокируется.

## Разовые фоновые задачи

`run_terminal_command` с `background=true` запускает конечную задачу **в этом чате** (`task_…`). Агент сразу получает id, а позже — пробуждение, в котором уже есть вывод. Пока задача идёт, не опрашивайте `list_agent_tasks`. Останавливайте её через `stop_agent_task`, не через `pkill`. Завершённые задачи остаются в `list_agent_tasks` после перезапуска окна (`profiles/<name>/data/agent_tasks.json`, последние 12 на чат).

`timeout` — сколько секунд инструмент ждёт на переднем плане (по умолчанию 30). Если команда ещё идёт, она продолжается как такой же `task_…`, в том числе в постоянной PTY-оболочке. Следующая команда в этой оболочке подождёт, пока задача не закончится. Steer и Stop по-прежнему её останавливают. Если в чате уже восемь фоновых задач, команда останавливается и инструмент возвращает ошибку таймаута.

`session_pr` привязывает этот чат к одному pull request (`bind`, `status`, `unbind`). См. [SLASH_COMMANDS.md](SLASH_COMMANDS.md). У `schedule_cron` есть `gate`: команда, пустой stdout которой пропускает этот запуск по расписанию.

Сервер, который должен продолжать работать, — это `start_background_process` и `list_background_processes`, а не `list_agent_tasks`. `background=true` на команде сервера (в том числе `.venv/bin/python -m uvicorn` и `uv run --python … uvicorn`) запускает этот процесс, а не задачу. Если задача потом открывает слушающий порт, Holix останавливает её и поднимает заново как фоновый процесс.

## Один шаг модели

Несколько инструментов только для чтения в одном шаге (`risk_level: no`, кроме `ask_user` и переключателей режима плана) выполняются вместе. Запись и всё, что спрашивает подтверждение, идёт по одному. Новое сообщение в TUI во время шага останавливает текущую команду (`run_terminal_command` или `ssh_exec`) и пропускает вызовы, которые ещё не начались.

## Подпись коммитов

Коммиты, которые создаёт агент, оставляют автором человека и добавляют:

```text
Co-Authored-By: Holix agent <noreply@holix-agent.ru>
```

GitHub показывает это имя в Contributors, если адрес привязан к аккаунту. Если строки нет, harness дописывает её к `git commit -m` (локальная оболочка и `ssh_exec`).

## Джобы и субагенты

- `job_monitor` — `list` / `tail` / `wait` / `kill` для процессов `start_background_process`. Для tail/wait/kill нужен `job_id`.
- `subagent_control` — `list` / `status` / `send` / `interrupt` / `collect` для **уже запущенных** субагентов. Не порождает процессы (`delegate_to_subagent`). Только main / supervisor.
- `research_site_pages` — после первого `fetch_url` передать ограниченный список URL из `## Links on this page` и `goal`. Запускает субагентов `page_analyst` волнами `subagent_max_concurrent`, ждёт и возвращает брифы. Для разбора сайта/ресурса; пути не выдумывать, `web_researcher` для ссылок того же сайта не использовать. Только main / supervisor. Входит в ядро tools.
- `send_chat_files` — вложение в **чат Telegram/MAX** (альбом 2–10 в Telegram). В ядре tools. `read_file` / текст в ответе — это не доставка файла. Успех только если tool вернул `Sent N file(s)`.
- `self_diagnose` — разбор сессии (просьбы vs tools vs утверждения, упавшие tools, циклы, лимит шагов). Вызывает субагент `session_doctor` с чистым контекстом. Слоты: main / supervisor / `session_doctor`. Когда пользователь говорит «проверь себя», **main** должен запустить `session_doctor` (`fork=false`) и дождаться результата — не вызывать tool сам.
- `request_admin_support` — тикет администратору(ам) Telegram: разбор сессии, модель, снимок настроек (без секретов), где возникла проблема, логи. Пользователь **обязан подтвердить**; Deny — ничего не отправляется. Слоты: main / supervisor / `session_doctor`. Системные настройки этим tool не меняются.

## Поиск и ноутбуки

- `tool_search` — поиск builtin, MCP, skills и расширений. В LLM **tools** только **ядро** (файлы, shell, `lsp`, `ask_user`, `skill_view`, …). `generate_image` и `generate_video` входят в это ядро, если holix-media их зарегистрировал. Остальное (MCP, browser, SDD, SQL, notebook, jobs, session search, …) отложенное. `enable_matches=true` (по умолчанию) подключает совпадения **на эту сессию** (фильтр слота сохраняется). `HOLIX_LAZY_TOOLS=0` — полный каталог.

## Изображения и видео

`generate_image` и `generate_video` выбирают модель по тексту запроса. У каждого провайдера в `~/.holix/profiles/<profile>/extension_settings/media.yaml` есть `note` (для чего модель) и необязательный `accepts_reference`:

| `accepts_reference` | Когда |
|---------------------|--------|
| `false` | Только текст. Обычное «сгенерируй изображение» или «сгенерируй видео» идёт в эту модель. |
| `true` | Принимает референс. Вложенная картинка или просьба изменить, добавить или взаимодействовать с уже существующим изображением или роликом идёт в эту модель. |
| не задан | Подпись нет. Берётся, если подписанной модели нет. |

Поле `provider` оставляйте пустым. Явный id сохраняется, только если эта модель подходит запросу. Вложенный файл передавайте в `references`. Если запрос требует референс, а файла нет, генерация не стартует. Перед генерацией вызовите `describe_media_model`: там подпись, принимает ли модель референс, и какие параметры она берёт (seed, размер, референс). Ключ API лежит в переменной из `api_key_env`, не в yaml. То же можно написать в `note` (`text-to-image`, `референс`, `image-to-video`); если заданы и флаг, и подпись, решает флаг.

`generation_queue` показывает, сколько генераций сейчас в очереди, и не запускает новую. `generate_image` и `generate_video` в том же ответе пишут `Сейчас в очереди на генерацию: N.` — это число нужно сказать пользователю. Число берётся из `queue_ahead` провайдера (эта задача плюс те, что впереди). Если провайдер список не отдал, считаются фоновые задачи генерации этого процесса.
- `session_search` — короткие сниппеты из **этой сессии**, памяти, других сессий и trajectory (не полные транскрипты). Сначала это, потом `web_search` / `fetch_url`. Один и тот же URL в сессии повторно не качать. Разбор сайта: только ссылки из `## Links on this page` у `fetch_url`, пути не выдумывать; если ссылок много — `research_site_pages`.
- `search_document` / `read_document` — длинные PDF, DOCX, Markdown и другие тексты режутся на фрагменты и лежат на диске. В чат попадает короткая карточка, не весь файл. `search_document` ищет фрагменты по вопросу (`doc_id` или `path`). `read_document` читает несколько фрагментов подряд. Индекс принадлежит текущей сессии: другая сессия эти файлы не видит, а удаление сессии стирает её фрагменты. Субагент, запущенный из этой сессии, получает карточки и оба инструмента. Несколько файлов в одной сессии различаются по `doc_id`. Не просите прочитать все 30 страниц разом.
- `remember_fact` — записать текущее значение факта. Старое закрывается окном действия и читается через `history` или `as_of`. В строке остаются диалог и реплика. Слоты: main / supervisor.
- `core_memory` — прочитать или предложить короткий блок текущих фактов (2048 символов), который входит в каждый ход. `propose` пишет только после согласия. Слоты: main / supervisor.
- `review_memory` — правка памяти вместе с пользователем. `action=review` показывает факты с ключом, сводки сессий и целые диалоги: текст, время и подсказка (`keep`, `forget`, `revise`). `action=confirm` спрашивает, что забыть, и в вопросе пишет, что хранится в каждой записи, а не только «эпизод» или «сессия». Неотмеченное остаётся. `action=apply` удаляет сразу, если пользователь уже сказал, что убрать: ключи в `forget` и/или `keep_days` (оставить последние N дней, остальное стереть). Текущую сессию `keep_days` не трогает. Забытый диалог удаляет переписку в SQLite, векторы поиска и сводки этой сессии. Забытая сводка удаляет только её. Слоты: main / supervisor. `/forget` по-прежнему стирает только текущую сессию. Ключи профиля (`user_display_name` и соседние) — зеркало `USER.md`: забывание не правит файл, синхронизация профиля может вернуть их.
- `notebook_edit` — replace / insert / delete ячейки `.ipynb` внутри jail (`cell_id`, иначе `cell_index`).
- `lsp` — **навигация**: hover / definition / references / symbols / implementation; `diagnostics` — один известный файл (не lint всего репозитория). Language server для типа файла (Python jedi или pylsp, JS/TS, Go, Rust, JSON/HTML/CSS, YAML, Bash, …). Нет сервера → `{ok: false, code: lsp_unavailable, install: […], fallback: grep}`. Настройка: `holix lsp setup`, `holix doctor`. Review/analyze: не крутить pytest и не поднимать приложение, пока не попросили. Не пайпить тесты в `tail`/`head` (прячет код выхода). Цикл run/debug — только **после** правок кода.
- `plan_mode` — `enter` / `exit` / `status`. В режиме плана наружу отдаются только read-only tools; записи возвращают `plan_mode_blocked`. Выход с непустым планом спрашивает Approve / Revise. План пишется в `.holix/plans/`.

### Language servers (`lsp`)

Инструмент `lsp` ходит в **установленные** серверы в PATH (и встроенный Python `jedi`). Сам компиляторы не качает. `holix lsp setup` ставит выбранные серверы **и** недостающие тулчейны (Node.js, Go, rustup, Ruby, формулы Homebrew).

| Язык | Сервер | Установка |
|------|--------|-----------|
| Python | **Pyright** (`pyright-langserver`) | `pip install "Holix[lsp]"` / `pip install pyright` |
| JS / TS | `typescript-language-server` | `npm install -g typescript typescript-language-server` |
| JSON / HTML / CSS | vscode langservers | `npm install -g vscode-langservers-extracted` |
| YAML | `yaml-language-server` | `npm install -g yaml-language-server` |
| Bash | `bash-language-server` | `npm install -g bash-language-server` |
| Dockerfile | `docker-langserver` | `npm install -g dockerfile-language-server-nodejs` |
| Go | `gopls` | `go install golang.org/x/tools/gopls@latest` |
| Rust | `rust-analyzer` | `rustup component add rust-analyzer` |
| C / C++ | `clangd` | `brew install llvm` / `apt install clangd` |

```bash
holix lsp status                 # что готово
holix lsp setup                  # выбор: recommended / all / missing / optional / 12,go
holix lsp setup --yes            # рекомендованные, без вопросов
holix lsp setup --all            # весь каталог + тулчейны
holix lsp setup --missing        # всё, что ещё не ready
holix lsp setup --optional       # Go, Rust, C/C++, Vue, …
holix lsp setup --ids go,rust,vue
# смешанный выбор (промпт или --ids):
#   recommended,go,rust
#   python js go
holix doctor
holix doctor --fix               # поставит Pyright, если его нет
holix bootstrap                  # при первой настройке — recommended
```

`action=status` — список готовых серверов без пути к файлу.

## Слоты (по умолчанию)

| Tools | Слоты |
|-------|--------|
| `apply_patch`, `job_monitor`, `notebook_edit` | `main`, `coder` |
| `ask_user`, `tool_search`, `session_search`, `lsp` | все |
| `subagent_control`, `plan_mode`, `research_site_pages` | `main`, `supervisor` |
| `self_diagnose`, `request_admin_support` | `main`, `supervisor`, `session_doctor` |

## Алиасы

Модели, обученные на Claude Code / Codex / Cline, часто зовут чужие имена. Holix их резолвит:

| Чужое имя | Tool Holix |
|-----------|------------|
| `Read` | `read_file` |
| `Write` | `write_file` |
| `Edit`, `StrReplace` | `patch_file` |
| `Grep` | `grep` |
| `Glob` | `glob` |
| `Bash`, `shell`, `shell_command` | `run_terminal_command` |
| `WebSearch` / `WebFetch` | `web_search` / `fetch_url` |
| `TodoWrite`, `update_plan` | `todo_write` |
| `Skill`, `use_skill` | `skill_view` |
| `Agent`, `Task` | `delegate_to_subagent` |
| `ApplyPatch`, `apply-patch` | `apply_patch` |
| `AskUserQuestion` | `ask_user` |
| `ToolSearch` | `tool_search` |
| `Monitor`, `TaskOutput`, `TaskStop` | `job_monitor` (action: list / tail / kill) |
| `SendMessage` | `subagent_control` (`action=send`) |
| `EnterPlanMode` / `ExitPlanMode` | `plan_mode` (`enter` / `exit`) |
| `LSP` | `lsp` |
| `SessionSearch`, `search_history` | `session_search` |
| `NotebookEdit` | `notebook_edit` |

Короткие имена (`Read`, `Bash`, …) только резолвятся, чтобы MCP мог занять то же имя.

## Code mode

`tools.apply_patch(...)` и остальные новые имена есть в SDK. Записи — последовательно; read-only можно через `tools.parallel`. `ask_user` внутри программы `run_code` по-прежнему запрещён. Внутренние вызовы идут через ActionGuard и jail.
