# Coding-agent tools

Holix keeps a small tool set. New names below match the useful parts of Claude Code, Codex, and DeepSeek Harness — they go through the same `BaseTool` registry, ActionGuard, and workspace jail as `patch_file` / `grep`.

## File edits: `patch_file` vs `apply_patch`

| Family | Prefer |
|--------|--------|
| Claude, Qwen, DeepSeek | `patch_file` — exact unique `old_string` → `new_string` (or `replacements=[…]`) |
| GPT / Codex | `apply_patch` — Codex document (`*** Begin Patch` … `*** End Patch`) |

Use `write_file` only to create a file or replace it entirely. Prefer `grep` / `glob` over `rg` / `find` in the shell. If a shell command looks like `apply_patch <<'EOF' …`, Holix routes it to the `apply_patch` tool and asks the model to call that tool directly next time.

`apply_patch` is atomic: any hunk that does not unique-match fails the whole call (`code: hunk_mismatch`) and writes nothing. `dry_run=true` returns the intended diff without touching disk.

## Questions: `ask_user`

Available on **every** agent slot (main and sub-agents). Pass `questions` (1–5). Each item can have up to 8 option buttons, `multi_select`, and `allow_free_text`.

Legacy `question` + `context` still works (wrapped as `questions[0]`). The agent loop blocks until the human answers or the confirmation timeout fires (`code: timeout`).

TUI: modal with option buttons and a text field. Telegram / MAX: inline buttons (`callback_data` is a short token). Free text = reply to the question message.

## Remote shell: `ssh_exec`

One non-interactive command on another machine. `host` and `command` are separate arguments. `host` is an SSH config alias or `user@host`. A script goes in `stdin`. BatchMode is forced, so a password prompt fails at once. The default timeout is 120 seconds (maximum 600).

`run_terminal_command` refuses raw `ssh`, `scp`, and `sftp`. Load the skill `holix-ssh` with `skill_view` before the first remote call of a task. On failure, show stderr and stop. Do not retry with `ssh -v`.

The local profile-secret guard does **not** apply to `ssh_exec`: a path such as `/data/.holix/profiles/default/.env` is a file on the other machine. The same path in `run_terminal_command` stays blocked on this host.

## One-shot background tasks

`run_terminal_command` with `background=true` starts a finite job in **this chat** (`task_…`). The agent gets the id immediately and a later wake-up that already contains the output. Do not poll `list_agent_tasks` while it runs. Stop it with `stop_agent_task`, not `pkill`. Finished jobs stay in `list_agent_tasks` after the window restarts (`profiles/<name>/data/agent_tasks.json`, last 12 per chat).

The `timeout` argument is how long the tool waits in the foreground (default 30 seconds). If the command is still running, it continues as the same kind of `task_…`, including inside the persistent PTY shell. The next command in that shell waits until the task finishes. Steer and Stop still end it. When the chat already has eight background tasks, the command is stopped and the tool returns a timeout error.

`session_pr` binds this chat to one pull request (`bind`, `status`, `unbind`). See [SLASH_COMMANDS.md](SLASH_COMMANDS.md). `schedule_cron` accepts `gate`: a shell command whose empty stdout skips that scheduled run.

A server that must stay up is `start_background_process` and `list_background_processes`, not `list_agent_tasks`. `background=true` on a server command (including `.venv/bin/python -m uvicorn` and `uv run --python … uvicorn`) starts that tracked process instead of a task. If a task later opens a listen port, Holix stops it and restarts it as a background process.

## One model step

Several read-only tools in the same step (`risk_level: no`, except `ask_user` and plan-mode switches) run together. Writes and anything that asks for confirmation stay one at a time. A new TUI message during the step stops the current command (`run_terminal_command` or `ssh_exec`) and skips the calls that have not started.

## Git attribution

Commits the agent creates keep the human as author and add:

```text
Co-Authored-By: Holix agent <noreply@holix-agent.ru>
```

GitHub lists that name in Contributors when the address is on a GitHub account. The harness appends the trailer to `git commit -m` (local shell and `ssh_exec`) when it is missing.

## Jobs and sub-agents

- `job_monitor` — `list` / `tail` / `wait` / `kill` on `start_background_process` jobs. `job_id` required except for `list`.
- `subagent_control` — `list` / `status` / `send` / `interrupt` / `collect` on **already running** sub-agents. Does not spawn (use `delegate_to_subagent`). Main / supervisor only.
- `research_site_pages` — after the first `fetch_url`, pass a bounded list of URLs from `## Links on this page` plus the user `goal`. Spawns `page_analyst` sub-agents in waves of `subagent_max_concurrent`, waits, and returns their briefings. For site/resource analysis; do not invent paths and do not use `web_researcher` for same-site links. Main / supervisor only. Core tool (always on the LLM list).
- `send_chat_files` — attach local files to the **Telegram/MAX chat** (album of 2–10 on Telegram). Core tool. `read_file` / dumping text in the assistant message is not delivery. Only claim success if the tool returns `Sent N file(s)`.
- `self_diagnose` — autopsy of a session (full history: asks vs tools vs claims, failed tools, loops, step-limit). Used by the `session_doctor` sub-agent (clean context). Main / supervisor / `session_doctor`. When the user says «проверь себя», the **main** agent must spawn `session_doctor` (`fork=false`) and wait — not call this itself.
- `request_admin_support` — send a support ticket to Telegram admin(s) with session analysis, model, settings snapshot (no secrets), where it happened, and logs. **Always** asks the user to confirm; Deny sends nothing. Main / supervisor / `session_doctor`. Not for changing system settings.

## Discovery and notebooks

- `tool_search` — search builtin, MCP, skill, and extension names+descriptions. The LLM **tools** list is a **core set** (files, shell, `lsp`, `ask_user`, `skill_view`, …). `generate_image` and `generate_video` are on that list whenever holix-media has registered them. Everything else (MCP, browser, SDD, SQL, notebook, jobs, session search, …) is deferred. `enable_matches=true` (default) attaches top hits for **this session only** (slot allowlist still applies). `HOLIX_LAZY_TOOLS=0` sends the full catalog.

## Images and video

`generate_image` and `generate_video` choose a model from the prompt. Each provider in `~/.holix/profiles/<profile>/extension_settings/media.yaml` has a `note` (what that model is for) and an optional `accepts_reference`:

| `accepts_reference` | Use |
|---------------------|-----|
| `false` | Text prompt only. A plain «generate an image» or «generate a video» uses this model. |
| `true` | Accepts a reference. An attached picture, or a prompt that changes, adds to, or interacts with an existing image or clip, uses this model. |
| omitted | Not labeled. Used when no labeled model fits. |

Leave `provider` empty. The tool keeps an explicit provider id only when that model can do the request. Pass the attached file in `references`. If the prompt needs a reference and no file was passed, generation does not start. Call `describe_media_model` before generating: it lists the note, whether a reference is accepted, and the controls the model takes (seed, size, reference). The API key stays in the env var named by `api_key_env`, not in the yaml. A note can say the same thing as the flag (`text-to-image`, `reference`, `image-to-video`); the flag wins when both are set.

`generation_queue` shows how many generations are waiting and does not start one. `generate_image` and `generate_video` include `Generation queue now: N.` in the same reply; tell the user that number. The number is the provider's `queue_ahead` (this job plus the ones in front). If the provider does not return the list, Holix counts its own running generation tasks.
- `session_search` — short snippets from **this conversation**, memory, other sessions, and trajectory traces (not full transcripts). Use before `web_search` / `fetch_url` when the answer may already be in the session. Do not refetch a URL already fetched this conversation. Site analysis: follow `## Links on this page` from `fetch_url`, do not invent paths; if that list is long, call `research_site_pages`.
- `search_document` / `read_document` — long PDF, DOCX, Markdown, and other text files are split into fragments on disk. The chat gets a short card, not the whole file. `search_document` finds fragments by the question (`doc_id` or `path`). `read_document` reads a few consecutive fragments. Documents belong to the current session: another session cannot search or open them, and deleting that session removes its index. A sub-agent spawned from this session receives the cards and these two tools. Several files in one session stay separate by `doc_id`. Do not ask the agent to read all 30 pages at once.
- `remember_fact` — store the current value of one keyed fact. The previous value is closed with a validity window and can be read with `history` or `as_of`. The row records the conversation and the user message. Main / supervisor.
- `core_memory` — read or propose the short current-facts block (2048 characters) that is loaded on every turn. `propose` writes only after the user accepts. Main / supervisor.
- `review_memory` — correct memory with the user. `action=review` lists keyed facts, episode summaries, and whole sessions, each with the stored text, a time, and a suggestion (`keep`, `forget`, `revise`). `action=confirm` asks what to forget; the question quotes each row, not only "episode" or "session". Unselected rows stay. `action=apply` deletes immediately when the user already said what to drop: pass `forget` keys and/or `keep_days` (keep the last N days, delete the rest). `keep_days` does not delete the current session. Forgetting a session removes its SQLite transcript, search vectors, and episode summaries. Forgetting an episode removes that summary only. Main / supervisor. `/forget` still wipes only the current session. Profile mirrors (`user_display_name` and its neighbors) come from `USER.md`: forgetting one does not edit that file, and a later profile sync can restore it.
- `notebook_edit` — replace / insert / delete a cell in a `.ipynb` inside the jail (`cell_id` first, else `cell_index`).
- `lsp` — **navigate** with hover / definition / references / symbols / implementation; `diagnostics` is for one known file (not a repo-wide lint). Uses an installed language server for the file type (Python jedi or pylsp, JS/TS, Go, Rust, JSON/HTML/CSS, YAML, Bash, …). Missing server → `{ok: false, code: lsp_unavailable, install: […], fallback: grep}`. Setup: `holix lsp setup`, `holix doctor`. Review/analyze: do not pytest-loop or start the app unless asked. Do not pipe tests to `tail`/`head` (hides the real exit code). The run/debug loop applies only **after** the agent changed code.
- `plan_mode` — `enter` / `exit` / `status`. While on, only read-only tools are offered; writes return `plan_mode_blocked`. Exit with a non-empty plan asks Approve / Revise. Plans save under `.holix/plans/` when that store is already used.

### Language servers (`lsp`)

The `lsp` tool talks to **installed** servers on PATH (plus in-process Python `jedi`). It does not download compilers itself. `holix lsp setup` installs the servers you pick **and** missing toolchains they need (Node.js, Go, rustup, Ruby, Homebrew formulae).

| Language | Server | Install |
|----------|--------|---------|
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
holix lsp status                 # what is ready
holix lsp setup                  # interactive picker (recommended / all / missing / optional / 12,go)
holix lsp setup --yes            # recommended, no prompt
holix lsp setup --all            # every catalog server + toolchains
holix lsp setup --missing        # everything not ready
holix lsp setup --optional       # Go, Rust, C/C++, Vue, …
holix lsp setup --ids go,rust,vue
# mixed selection (prompt or --ids):
#   recommended,go,rust
#   python js go
holix doctor                     # reports missing servers
holix doctor --fix               # installs Pyright when missing
holix bootstrap                  # offers recommended install on first-run setup
```

`action=status` lists ready servers without a file path.

## Slot allowlists (defaults)

| Tools | Slots |
|-------|--------|
| `apply_patch`, `job_monitor`, `notebook_edit` | `main`, `coder` |
| `ask_user`, `tool_search`, `session_search`, `lsp` | all |
| `subagent_control`, `plan_mode`, `research_site_pages` | `main`, `supervisor` |
| `self_diagnose`, `request_admin_support` | `main`, `supervisor`, `session_doctor` |

## Aliases (foreign names)

Models trained on Claude Code / Codex / Cline often emit other names. Holix maps them:

| Foreign name | Holix tool |
|--------------|------------|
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
| `Monitor`, `TaskOutput`, `TaskStop` | `job_monitor` (action inferred: list / tail / kill) |
| `SendMessage` | `subagent_control` (`action=send`) |
| `EnterPlanMode` / `ExitPlanMode` | `plan_mode` (`enter` / `exit`) |
| `LSP` | `lsp` |
| `SessionSearch`, `search_history` | `session_search` |
| `NotebookEdit` | `notebook_edit` |

Aliases are resolve-only for short names (`Read`, `Bash`, …) so an MCP tool can still own that name.

## Code mode

`tools.apply_patch(...)`, `tools.job_monitor(...)`, and the other new names are on the generated SDK. Writes stay serial; `risk_level: no` tools may use `tools.parallel`. `ask_user` remains forbidden inside a `run_code` program (interactive). Inner calls still go through ActionGuard and the jail.
