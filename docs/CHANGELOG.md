# Changelog

## Unreleased

## 1.1.34 — 2027-01-02

### Added

- **Office board** — a group can list each bot's tasks, the shared SDD tasks, and the main request with its status. When the group has no folder of its own, the board uses the directory every member already shares. A phone path is not opened as a local tree.

- **Agent model** — the Agents editor can keep the model from the main settings or pin another available model. An empty choice follows the main settings when that model changes later.

### Tests

- The office board covers private todos, a shared SDD list, the main request, and two different working directories.

## 1.1.33 — 2027-01-02

### Added

- **Group working folder** — a bot group can share one working directory. On the computer the path has to exist. On the phone the folder stays on the phone.

- **Call a bot by name** — a schedule can be off («по вызову»). That bot does not start on a timer. In the group chat it answers only when the message names it, including `@name`. Bots that still have a schedule keep answering the group as before.

### Fixed

- **Manual bots** — starting a bot that has no schedule does not kick a run. Clearing the schedule stops the running task and leaves the bot stopped.

## 1.1.32 — 2027-01-02

### Added

- **Bot agent** — a bot can run as an existing agent from the Agents tab. The private chat, the group reply, and the scheduled run use that agent's instructions, skills, and tools. An empty choice keeps the main dialogue agent.

- **Phone calendar and mail** — `device_action` can read the phone calendar and add an event after the system permission. Mail opens the system composer or the Mail app. The person confirms a new event and a sent letter. iOS does not let the app read the Mail inbox.

- **Phone folder** — choosing a working folder on the phone no longer copies the files onto the gateway. The agent lists, searches, reads, and writes them on the phone with `device_action` `files` (`list`, `search`, `read`, `write`, `preview`, `open`).

- **Calendar and mail** — the iPhone and the Mac use the system calendar and the system Mail composer. The person allows the calendar and confirms each letter. Apple does not let the app read the Mail inbox, Messages, or SMS.

### Fixed

- **Desktop tool approval** — a live Desktop chat shows the approval card. Voice conversations were waiting with no card because the approval flag did not reach the tool task.

- **Phone folder upload** — a file chosen on the phone is stored only inside that profile's phone workspace. A path that tries to leave the folder is refused.

- **Bot group notes** — a scheduled result posted to the group chat is no longer cut after 800 characters.

## 1.1.31 — 2027-01-02

### Changed

- **Desktop bots** — the schedule is a plain choice: every 15 or 30 minutes, every hour, every 3 hours, every day, weekdays, or a custom interval. The card shows that sentence. The stored value stays a cron expression.

- **Desktop on Linux and Windows** — Linux opens the same desktop page as Mac, with its own window, a local agent, and the same folder and file actions. Windows can preview and open a file from the files tab the way Mac does.

### Fixed

- **Desktop bots** — deleting a bot or a group works. The Desktop window cannot show a confirmation dialog, so the delete button asks for a second click.

## 1.1.30 — 2027-01-02

### Fixed

- **Dialogue library** — generated images and videos stay in the library after Desktop is reopened. The shelf keeps its tokens, and settings also lists the files already saved under each workspace `media` folder.

- **Dialogue file tab** — «Просмотр файлов» opens the workspace of the current chat. A folder picked for that chat stays its workspace. The tab no longer starts in the home directory.

- **Dialogue task status** — a background job in the live chat reports when it starts and when it finishes. A failure, including a zero exit whose log contains a traceback, starts a follow-up turn so the agent can tell the user and continue. A finished image or video does the same, so the rest of the request continues, and the follow-up is told not to generate that file again. Reconnecting reports a failure from the last two hours and a success from the last 15 minutes.

- **Dialogue background shell** — a `run_terminal_command` that moves to the background no longer ends the live turn with an empty reply. Only `generate_image` and `generate_video` still close the step so a second generation is not started.

- **Dialogue media paths** — a tool result or reply that names an existing image or video shows that file in the live chat from any directory, including a Windows drive path. The page still loads it only through an unguessable token.

### Added

- **Desktop bots** — an autonomous bot keeps a standing job on this computer (mail, calendar, sites, images, posts) on a schedule. The Desktop Bots tab lists them and starts or stops each one. Chat creates and checks them with `save_bot` and `control_bot`. Bots in one group leave notes for each other and pick up that work on the next run. Each bot has a private chat with the user, and a group has one shared chat. A bot can keep its own working directory; an empty one uses the profile folder. Create and edit a bot in a dialog that uses the window: the brief fills the left side, and the other fields stay full width. Groups are created on their own, then chosen from that list. A group chat shows each bot with its own icon and its own message. Card actions are icon buttons. A scheduled run uses that bot's own dialogue, so the chat shows each step and the session keeps the same memory and context compression as the main chat.

- **Session recap** — the TUI and the Desktop chat show a one-line `Recap —` footnote of what this conversation already did. The sentence is display-only and is not written into the chat history.

- **Custom agents** — `save_custom_agent` stores a reusable sub-agent on the current profile so it shows in the Agents tab and can be started in its own chat. Asking to create an agent does not run `holix profile create`.

- **Generation queue** — `generation_queue` shows how many image and video jobs are waiting. `generate_image` and `generate_video` include that count when they start a background task, and the chat reply tells the user.

## 1.1.29 — 2026-12-30

### Added
- **Messenger voice replies** — Telegram and MAX can speak the agent's answer before the text. A voice note from the user is answered with a voice note, then the text. The switch `voice_replies` (voice page, or `HOLIX_MESSENGER_VOICE_REPLIES`) speaks every reply, including plain text. In Studio workflows, a Voice node connected to the chat agent does the same when the request came from Telegram or MAX, and an inbound Telegram voice note is spoken even without that node.

## 1.1.28 — 2026-12-30

### Fixed

- **Video download** — a finished Hub video is fetched from `/v1/videos/{id}/content` on the provider base. A file URL on another host, including the OpenComfy LAN address, is no longer the first download.

## 1.1.27 — 2026-12-29

### Added

- **Goal steer** — `/goal steer` and a typed Dialogue message during an active goal add an instruction instead of cancelling the turn. A goal longer than 8000 characters is rejected. When the continuation budget ends the goal, the reply says the limit stopped it.
- **Shared session** — a TUI and a Dialogue page on the same conversation warn that the other client does not see unsaved edits. The exclusive TUI lock stays.
- **Prompt budget** — `/status` and `/skills` show SOUL.md against 200 lines or 25KB and the token cost of each skill.
- **MCP progress** — a long MCP tool call appears in the Dialogue activity list with its progress message.
- **Context reserve** — history is compressed before the new user message is stored, counting that message and a short reply so the new text is not summarized away.
- **Reply quote** — Dialogue can quote a message or a code block. The composer shows a chip that jumps back to the source, and the next turn sends the quote to the agent.
- **Terminal pattern guard option** — `HOLIX_TERMINAL_DANGEROUS_PATTERNS` (default `true`) controls the destructive-pattern layer independently of the command whitelist. Setting it false turns the layer off for `run_terminal_command`, `ssh_exec`, and cron gates; `holix profile whitelist dangerous status|enable|disable` writes the per-profile toggle.
- **Advice** — open questions, background processes, tasks, and quiet todos stay out of the chat until the user accepts one. A calendar change or an edit outside the pinned workspace can pause for a preview first.
- **Voice page tools** — the live dialogue socket can list todos, watch a background job, and search the session.

### Fixed

- **Tool call JSON** — a model that glues two JSON values into one `arguments` string is repaired before the next completion. llama.cpp no longer answers HTTP 500 with `unexpected '{'`.
- **`curl | sh` false positives** — the destructive-pattern regex no longer matches `sh` inside an argument or a later command. `curl … | python3 …`, a model named `DFlash2`, and `docker exec … sh -c` pass; `curl … | sh`, `| bash`, `| sudo sh`, `| /bin/sh`, and `curl … | tee … | sh` stay blocked.
- **Python executor** — assignments are visible inside a generator or comprehension in the same snippet.

### Tests

- Concatenated tool arguments keep the first object. A glued tool name splits when each part is a registered tool.

## 1.1.26 — 2026-12-29

### Added

- **Fact history** — replacing a semantic fact closes the old value with `valid_from` / `valid_until`. `remember_fact` can read that history or the value at a time. The forget question names the source conversation and message.
- **Current facts** — `core_memory` keeps a profile block under 2048 characters. It is loaded on every turn after the user accepts a replacement.
- **Nightly memory draft** — while cron is running, Holix flags duplicate and contradictory facts once a day and leaves them for `review_memory`. The pass does not delete rows.
- **Voice agent binding** — a live dialogue uses that agent's prompt, MCP servers, and skills for the run. A voice event keeps the conversation id of the run that emitted it. The voice socket can list, save, and delete agents.
- **Plain speech** — spoken replies spell temperatures, currencies, and percents, and drop symbols the voice should not read. The role block stays at the start of the chat and tool prompts.

### Fixed

- **PTY shell** — `run_terminal_command` runs the body in a non-interactive bash. An unclosed quote or heredoc is a syntax error instead of a prompt that waits forever and leaves a background task running. If that shell is already stuck waiting for input, Holix resets it and runs the command once more.
- **Calculator** — `calculate` and `math_calculator` walk an arithmetic tree. Attribute access, indexing, comprehensions, and other Python syntax are rejected. A huge factorial or exponent is rejected before it runs.
- **Gateway ports** — freeing a listen port does not kill the Holix gateway process.

### Tests

- The calculator rejects attribute access, comprehensions, and an oversized factorial or exponent.

## 1.1.25 — 2026-12-16

### Added

- **Agent framework surface** — `core.framework` re-exports `BaseTool` and `AgentExtensionBase`, builds an agent with `build_agent`, and describes the slash-command host. A `requires_holix` or SDK API mismatch is logged and the extension still loads. `memory_path` chooses the memory directory. `auto_skills=False` skips skill proposals for that agent, including its sub-agents. A framework agent does not start the TUI, Telegram, MAX, or voice. `extensions=[...]` still joins that agent's turn. External packages import `holix.core` (the same modules as `core`). See `docs/en/FRAMEWORK.md` and `docs/ru/FRAMEWORK.md`.
- **Live voice dialogue** — the turn runs the tool loop unless the page pins `chat`. Slash commands use the same handler as Telegram. Each conversation keeps its own transcript. The page can upload a photo or document, bind Telegram and MAX user ids to the dialogue profile, and answer a plan review. `device_action` can share text, open a URL, and read or write files the app can see. While the agent thinks or speaks, the microphone does not cut the turn. A phrase waits about 1.2 s of silence before it ends. See `docs/en/VOICE_LIVE.md` and `docs/ru/VOICE_LIVE.md`.

### Changed

- **holix-sdk** — the Holix package depends on `holix-sdk==0.1.1`.

### Fixed

- **Voice screen** — the conversation page is the public package [holix-voice-ui](https://github.com/javded-itres/holix-voice-ui) at tag `v0.1.0`. `uv sync` installs it, and `holix voice` serves the page. HolixDialogue stays the native app project.

### Tests

- A rejected voice during a reply leaves that reply running and does not start a turn.
- Framework memory paths compare the same way on Windows.

## 1.1.24 — 2026-12-12

### Added

- **Chat channels** — a package can connect Slack, Discord, or another network without editing Holix core. Entry point `holix.channels` or host method `register_channels`. Built-in transports are HTTP, SSE, WebSocket, and gRPC (`grpcio` when the channel opens a port). Slash commands and agent tools, including `send_chat_files`, are the shared host ones. Public types live in `holix_sdk.channels` (`holix-sdk` 0.1.1). Reference package: `packages/holix-channel-demo`. See `docs/en/CHANNELS.md` and `docs/ru/CHANNELS.md`.
- **Standalone binary** — macOS, Linux, and Windows builds install `holix` without Python. `scripts/install-binary.sh` and `scripts/install-binary.ps1` download the archive. Gateway and Telegram re-exec the same binary. The binary release tag is `holix-bin-vX.Y.Z` and does not publish to PyPI.
- **Live voice** — `POST` WebSocket `/v1/voice/live` keeps one dialogue for the browser page and an Asterisk AudioSocket call. The turn starts in chat mode and switches to tools on a command. Speech interrupts the agent except while a tool is running. The screen is the sibling project HolixDialogue. See `docs/en/VOICE_LIVE.md` and `docs/ru/VOICE_LIVE.md`.
- **Device actions** — during a live dialogue the agent calls the connected phone or Mac with `device_action` (call, message, camera, photo, contacts, location, notification).

### Fixed

- **Companion memory** — cron, Telegram, MAX, and speech processes set `HOLIX_COMPANION_PROCESS` and do not open the gateway Chroma database.

### Tests

- Voice live, chat mode, device actions, speaker lock, and settings.

## 1.1.23 — 2026-12-02

### Added

- **Pull request watch** — `/pr bind owner/repo#N` and `session_pr` remember one PR for the current chat. The gateway polls about every 3 minutes. A new failing check or a new review comment continues that chat: fix, push, and reply on the same PR. The first poll only records a baseline. Green checks and an unchanged red set do not start a turn. A Telegram or MAX chat runs in the gateway. A TUI chat claims the turn while the window is open; after about 90 seconds the gateway runs it. The gateway must be running.
- **Cron gate** — `/cron add <schedule> :: <task> :: <command>` and `schedule_cron(gate=...)` run one command before the agent. Empty stdout, a non-zero exit, or a 20 second timeout skips the run (`last_status=skipped`) and does not send a chat notification. Non-empty stdout is added to the cron prompt.
- **Shell timeout handoff** — when `run_terminal_command` is still running at its foreground timeout, the command continues as a `task_…` in the same chat. This includes the persistent PTY shell. Steer and Stop still end the command. A chat that already has eight background tasks gets the previous timeout error and the process is stopped.
- **Skill inline shell** — `` !`command` `` in a skill body is replaced with `[inline shell refused]` before the model sees the skill. The command is not run. `allow_inline_shell: true` in the skill frontmatter keeps the text.
- **Shorter context summary** — compression tries one shorter summary when the first summary is too long or the call fails, then falls back to an extract. Lines that only say “Continue the session goal” are left out of the stored summary.
- **MCP OAuth** — `holix mcp add --transport http --oauth` and `holix mcp login <name>` store a refresh token under the profile. The gateway refreshes it when `mcp-remote` starts and passes `Authorization` through the environment. A server without dynamic registration should keep using `--header`.

### Fixed

- **Skill inline shell** — the usual skill parser now redacts `` !`command` `` as well. `skill_view` no longer shows the command.
- **MCP OAuth** — the profile token file is AES-256-GCM. A plain JSON file already on disk is read once and rewritten sealed.

### Tests

- Live scenarios `live_74`–`live_79` cover the timeout handoff, skill redaction, cron gate, pull-request watch, context compression, and MCP OAuth refresh.

## 1.1.22 — 2026-11-04

### Fixed

- **TUI typing** — a normal prompt no longer rebuilds slash suggestions. Nested skills are indexed once, so `/` autocomplete does not reread the skills tree on every character.

### Added

- **Workspace snapshots** — `workspace_snapshot` and `/snapshot` keep a shadow git outside the project `.git`. Revert and redo restore files. Set `file_snapshots_enabled` or `HOLIX_FILE_SNAPSHOTS=1` to capture automatically before the first write of a turn.
- **Permission rules** — `.holix/permissions.yaml` and `<profile>/permissions.yaml` use `allow` / `ask` / `deny`. The last matching rule wins. `sandbox.network: deny` blocks networked shell commands.
- **Semantic code index** — `semantic_search` and `/index enable` search functions and classes with a local token index. Off until enabled (`HOLIX_CODE_INDEX=1` or `code_index_enabled`).
- **Nested instructions** — `read_file` appends the nearest subdirectory `AGENTS.md` / `CLAUDE.md` / `rules.md` once per session.
- **Session goal** — `/goal` and `session_goal` keep one objective across turns. `ask_user` is refused while it is active. A denied confirmation or Stop pauses it.
- **Small model** — `small_model` / `HOLIX_SMALL_MODEL` runs context compression, episodic summaries, and session titles. `suggest_commit_message` builds a subject line from a diff. Titles show in the TUI.
- **Background sub-agents** — `delegate_to_subagent(..., background=true, paths=[...])` injects the result into the conversation. The parent must not edit those paths or poll.
- **Session worktree** — `/worktree bind` and `session_worktree` check out `session/<id>` under `.holix/worktrees/`, copy `.env`, and run `.holix/worktree-setup.sh`. File tools follow that checkout. This is separate from SDD.
- **ACP todos and context** — `holix acp` forwards the session checklist and context occupancy to the client as `holix_todos` and `holix_context`.

## 1.1.21 — 2026-10-28

### Added

- **Workspace skills and MCP** — when you ask the agent to add a skill or connect an MCP server, it writes `<workspace>/.holix/` (`workspace_holix`). That directory is readable inside the workspace. Skills and MCP servers there are added to the profile and override the same name. Profile config, `.env`, and other profiles stay blocked. Model, providers, and auth are not taken from this directory.
- **Remote MCP** — `holix mcp add --transport http --url …` stores an HTTP server. Holix starts `npx -y mcp-remote`, a stdio bridge that speaks HTTP and falls back to SSE. An `http://` URL gets `--allow-http`. Headers are passed as `--header Name:${ENV}`.
- **Paste a skill or MCP link** — a link dropped in chat is installed into `<workspace>/.holix/` (`workspace_holix` `install_link`). Skills come from GitHub, GitLab, skills.sh, ClawHub, or a raw `SKILL.md`. An `…/mcp` URL uses `mcp-remote`; an `…/sse` URL stays on SSE. A git MCP server is cloned only when the repo has a real entrypoint.
- **Telegram recognition** — an empty vision model uses the Studio recognition image model when one is saved, and otherwise the session pin. A saved audio model is sent to the chat hub. `local` keeps faster-whisper. An explicit whisper environment still wins.

## 1.1.20 — 2026-10-26

### Fixed

- **Agent process environment** — shell commands, the persistent shell, `execute_python`, `run_code`, git, LSP, and ACP no longer inherit variables whose names hold a key, token, or password. The gateway process keeps them.
- **Telegram photos** — an empty `HOLIX_TELEGRAM_VISION_MODEL` (or `default`) describes the image with the model pinned to that chat. `search_model` looks through provider catalogs for a recognizer and skips image generators such as Flux. A concrete name still uses only that model.
- **Background services** — a server started with `run_terminal_command` `background=true` is a tracked process, not a `task_…`. That includes `.venv/bin/python -m uvicorn` and `uv run --python …`. A task that opens a listen port is moved the same way. Tests and builds stay tasks.

### Added

- **SDD review before archive** — `sdd_status` shows the real spec delta (`delta_review`) and one `next` step. Archive warns when a change drops a scenario or leaves text behind, and refuses requirement titles that differ only by case. `skip_specs` lets a refactor or docs change through without invented requirements. Each task can say `done_when`. Checked boxes are not an archive.
- **Steer the current turn** — while the agent is running, Enter stops the current command, skips the remaining tool calls of that step, and continues with the new text. A message the turn did not read stays queued. Ctrl+S still cancels the turn.
- **Parallel reads** — consecutive no-risk tools in one model step run together. Writes, `ask_user`, and plan-mode switches stay one at a time.
- **Automatic session check** — `session_doctor` starts on its own when a turn contradicts tool results (invented task id, a repeated identical call, three failures of one tool, or an unproven “done” after honesty retries). `auto_session_doctor` defaults to on. Set it `false` or `HOLIX_AUTO_SESSION_DOCTOR=0` to leave the check to «проверь себя».

### Fixed

- **A2A Agent Card** — installed skills assigned to the main agent are listed on the card. The old lookup called a method that does not exist, so callers only saw the generic assistant. When the gateway requires an API key, the card says a bearer is required and does not include the key.

### Fixed

- **Session rewrite** — compressing or sanitizing a loaded tail no longer deletes earlier rows the turn never loaded. `/compress` still rewrites the whole session.
- **Context meter** — a fill warning keeps the last provider prompt size. The meter no longer flashes a smaller recount of stored messages.
- **Idle summary** — a chat that has been quiet for about 30 minutes and is already in the warning band is summarized before the next reply.

## 1.1.19 — 2026-10-18

### Fixed

- **Session history** — a new turn loads the chat from the first stored message to the last, unless the profile sets `conversation_history_limit`. The context meter, `/status`, and `/compress` use that same span.
- **Workspace root** — a session pinned at the profile root does not enter `projects/` or pick the first product folder there.
- **Project org id** — shell and file writes cannot change `org_id` in `.holix/project.json`.
- **Remote shell** — `ssh_exec` no longer applies the local profile-secret path block. A remote `.holix` path is the other machine's files. `run_terminal_command` still blocks those paths on this host.
- **Background generation** — a wake-up after a finished background task may start another generation. A reflexion retry of the same picture still cannot.

## 1.1.18 — 2026-10-12

### Added

- **Remote shell** — `ssh_exec` runs one command on another machine. The host and the remote command are separate arguments, BatchMode is forced, and a script goes in `stdin`. `run_terminal_command` refuses raw `ssh`, `scp`, and `sftp`. The skill `holix-ssh` is the procedure.

### Fixed

- **Background task report** — the "Background task started" note is not shown as the chat reply. When a finished job wakes the agent and the reply is empty, or the idle-list stop says there is nothing running, the wake-up's own output is shown instead. Finished jobs stay in `list_agent_tasks` after the window restarts. Stop a `task_…` job with `stop_agent_task`, not `pkill`.
- **Git worktrees** — worktrees stay off unless the profile turns them on. An analysis sub-agent uses the pinned worktree, and a project server for a change runs in that worktree when worktrees are enabled.

### Changed

- **Context meter** — the TUI and `/status` show the last model prompt size (input plus cache reads and writes, without the reply) over the model window, the same way Claude Code's status line does. A recount of stored chat messages is only the fallback before that figure exists.
- **Todo reminder** — after three tool rounds with an open checklist and no `todo_write`, the next step gets a short reminder to refresh the list. That reminder stays in the agent loop and is not saved as a user message.
- **TUI background processes** — the process bar, the work line, and process list/stop stay in the chat that started them. Another open window no longer shows or stops those processes.
- **LLM step timeout** — a model step that sends no reply waits 600s before Holix aborts it. The previous default was 300s. A profile can set `llm_step_timeout`.

## 1.1.17 — 2026-10-10

### Added

- **Default personality** — `~/.holix/global/SOUL.md`, or `HOLIX_DEFAULT_SOUL` / `HOLIX_DEFAULT_SOUL_FILE`, is saved into the active profile when its soul is still the built-in text and is copied into every new profile. A profile `SOUL.md` you already changed is left as-is. Docker Compose passes the same variables.
- **MikroLLM neighbors** — `a2a.mikrollm` (`url` plus `token` or `token_file`) loads `GET /a2a/directory` into `a2a_list_agents`. A name that exists only in that directory is sent with `POST /a2a/messages`. A configured `remote_agents` URL still waits for the remote reply.
- **A2A streaming client** — a configured remote is called with `message/stream`. SSE events are folded into the task. An upstream without that method receives `message/send`.
- **Auto-selected model** — when System One accepts a chat model, Telegram and MAX show that id on the live status line, including when it matches the current model.

### Fixed

- **Shell results** — `grep` with no matches is reported as "No matches", and a usage-only exit 2 as "Unrecognized command". A traceback stays an error.
- **Empty model reply** — the main agent continues the turn after an empty answer, the same way a sub-agent already does, instead of closing on the placeholder.
- **OpenSpec CLI tasks** — checkbox lines `1.1 [main, s] … Зависит от 1.1–1.3` are read as Holix assignee, size, and depends_on. The first status or task read rewrites `tasks.md` into nested fields so Studio can move the change.
- **TUI and MCP stderr** — a stdio MCP server that crashes writes its traceback to `~/.holix/logs/mcp-stderr.log` instead of the terminal, so the full-screen TUI stays up.
- **TUI and the memory index** — a TUI window does not open the on-disk Chroma index. That index stays with the gateway. Each window keeps its own state file under `~/.holix/tui-sessions/` and will not attach to a conversation another live window already holds.
- **Repeated tool lines** — a tool event already on the agent bus is not emitted again. The graph runner was putting each yielded tool line back on that bus, so one call was drawn hundreds of times.
- **Plan text in the TUI** — entering or leaving plan mode prints the plan in the chat, including when approval is skipped. Switching the chat to plan or hybrid mode prints the current plan again. The approval question includes the plan.
- **Windows TUI session lock** — the conversation lock loads without `fcntl`, which Windows does not ship.

### Changed

- **Plan step budget** — `max_steps_per_plan_step: 0` means a plan step has no ReAct cap, the same as `max_steps: 0` for the whole run. The default stays 5.
- **Sub-agent questions** — `ask_user` prompts and the final summary follow the profile interface language, not the language of the task brief.

### Tests

- Several TUI windows keep separate session files and do not attach to a conversation another live window holds.
- A tool event already delivered on the bus is not emitted again.
- Plan mode publishes its text even when approval is skipped.
- A live ClawHub search that times out is skipped, the same way an HTTP 5xx response already is.

## 1.1.16 — 2026-10-01

### Added

- **Extended mode** — Telegram and MAX can show the configured image and video model list in chat only after that user turns the option on in the status menu. It is off by default.

### Fixed

- **Generation task** — the visible task title follows the profile language (`Генерация изображения` / `Image generation`), not the model prompt. After the file arrives, the running-task note is removed and no technical follow-up is posted.

### Tests

- Extended mode hides and shows the media-model list.
- A delivered image does not become the chat's fallback text.

## 1.1.15 — 2026-10-01

### Fixed

- **Adult content flag** — saving a profile no longer drops `allow_adult_content` when the in-memory value was never set. Explicit `true` or `false` still wins. Anyone 17 or under stays forbidden.
- **Generated files** — Telegram and MAX send the image or video without the prompt, model, seed, or path underneath. A button on that message opens the generation details. A follow-up that only repeats those lines is not posted.

### Tests

- Sparse and full profile saves keep an on-disk adult-content flag.
- A generated photo is sent with an empty caption and a details button.

## 1.1.14 — 2026-10-01

### Fixed

- **Background bots** — agreeing to start a bot no longer ends the turn after a background install. `/bin/sh` rewrites a command-word `source` to `.`. `python telegram_channel_publisher.py` and `--run-bot` are refused in `run_terminal_command` and must go through `start_background_process`. The turn stays open until that process has started.

### Tests

- POSIX `source` rewrite, publisher launch detection, and the honesty nudge after «да».

## 1.1.13 — 2026-10-01

### Added

- **How to work** — `/help` has a guide with examples: what the agent can do, how to write a task, what to do when the context fills up, and how to ask it to diagnose a failed run. Telegram and MAX buttons still edit the same message.
- **Long documents** — PDF, DOCX, ODT, Markdown, and other text files longer than a short note are split into fragments in the profile (`documents.db`). The turn sees a card, not the whole file. `search_document` and `read_document` pull the fragments the question needs. The index is per session: `/new` does not see the previous task's files, and forgetting that session removes them. A sub-agent spawned from that session receives the document cards and the same search tools.
- **Memory review** — `review_memory` lists keyed facts, episode summaries, and whole sessions, suggests what looks stale, duplicated, or contradicted, and lets the user choose what to forget or rewrite. The question quotes what each row stores. `action=apply` deletes immediately when the user already said what to drop, including `keep_days` (keep the last 7 days and delete the rest). The current session is kept unless named. Forgetting a session also removes its transcript, search vectors, and episode summaries. See `docs/en/MEMORY.md` and `docs/ru/MEMORY.md`.

### Changed

- **Help menu** — Telegram and MAX `/help` buttons edit the same message instead of sending a new one. `/help` itself still opens a new message.
- **Slash menu** — the TUI command list is one row per family (`/mcp`, `/hub`, `/spec`, `/cron`, `/launch`, `/skills`, `/subagents`, `/plan`, `/process`, `/copy`). Subcommands stay on the same command. Old names still run: `/model`, `/process-stop`, `/memory-clear`, `/plan-confirm`, `/subagent-spawn`, `/hub list`, `/spec propose`, `/1`–`/4`.
- **Image and video models** — `generate_image` / `generate_video` pick a text-only or reference model from the prompt, each provider's `note`, and `accepts_reference`. Leave `provider` empty and pass `references` when the user attached a picture or asked to change one. See `docs/en/TOOLS.md` and `docs/ru/TOOLS.md`.
- **TUI** — the live prompt and current work stay visible, Markdown renders while a selection still copies as plain text, and startup asks whether to resume the last session.
- **Background tasks** — a background command stays with the same agent. A trailing “I'll check” no longer ends the turn without a tool call.
- **holix-media** — ships with Holix and stays idle until a provider is configured.
- **Studio** — the agent no longer writes Studio cron notifications. Studio owns that when it starts.

### Fixed

- **Model switch** — the open chat is sent to the newly selected model. The existing context stays.

### Tests

- Session document index, sub-agent document cards, and memory review (including `keep_days`).
- Help guide, in-place Telegram/MAX help edits, TUI media links, and media model selection.
- Background tasks, action honesty, and the default TUI entry.

## 1.1.12 — 2026-09-25

### Added

- **Connected providers: refresh models and set the default** — `holix models refresh`
  and `holix models default`, the same actions in `holix models setup` and
  `holix chat` (`/model refresh`, `/model default`), the TUI `/models` picker
  (r / d), and Telegram/MAX provider screens (↻ Список, «Нажатие: по умолчанию»).
- **MikroLLM in `holix bootstrap`** — interactive question to install MikroLLM
  via GitHub `scripts/install.sh`, print admin URL + password,
  issue an `sk-` key, enable **Hub network member**, and add Holix provider
  `mikrollm` as default (`MIKROLLM_API_KEY` / `MIKROLLM_API_BASE`) with agent
  model **`auto`** (hub default node). Flags: `--skip-mikrollm`, `--with-mikrollm`.
- **MikroLLM provider preset** — `mikrollm` in `holix models setup` / `models add`:
  OpenAI `/v1` gateway (default `127.0.0.1:4000`), key `${MIKROLLM_API_KEY}`,
  host `${MIKROLLM_API_BASE}`.
- **TUI media links** — `generate_image` / `generate_video` tool results show a
  clickable `file://` (or https) link; click opens the file in the OS viewer.
- **Session doctor** — «проверь себя» / check yourself spawns a `session_doctor`
  sub-agent with a **clean context** (`fork=false`, isolated memory). It autopsies
  the parent session, explains the failure, and coaches prompts/feature use. It
  does **not** change system settings.
- **Admin support ticket** — `request_admin_support` sends session analysis,
  model, settings snapshot (no secrets), surface, and logs to Telegram
  admin(s) (`HOLIX_TELEGRAM_ADMIN_USER_ID` plus optional
  `HOLIX_TELEGRAM_ADMIN_EXTRA_USER_IDS`). The user **must confirm**; Deny
  sends nothing.
- **Sub-agent step-limit toggle** — profile setting for ReAct step limits on
  sub-agents, with the type manager in the TUI.

### Changed

- **MAX slash menu** — short user-facing set (help/menu/status/models/sessions/new/clear/stop/skills/lang) plus billing `start`, `tariffs`, `pay`, `subscription`, `topup`, `invite`, `promo` (and `settings` when the extension is on). Aliases (`billing`, `referral`, …) still work as commands but are not duplicated in the 32-slot MAX menu.
- **Admin-only extension settings on messengers** — Telegram/MAX **bot admin** may
  `manage_agent_extensions` (create/enable/disable/reload and `settings_get` /
  `settings_set`). Regular users only `list` / `registered`. Local CLI/TUI stays
  the operator.

### Fixed

- **Telegram inbound photos** — the agent prompt tells it to pass saved
  attachment paths to `generate_image` / `generate_video` as `references`
  when the user asks to edit, combine, or animate them.
- **Telegram / MAX `/stop`** — «стоп» / `/stop` cancel the live agent run. Host
  objects are created per message; cancel state now lives on the shared chat
  session so a new Host can stop the in-flight turn (tools + asyncio task).
- **MAX webhook** — gateway lifespan uses the host profile (`HOLIX_PROFILE` /
  `-p production`), not `HELIX_PROFILE`/`default`. Production no longer fails
  startup when MAX is in webhook mode. A webhook init error no longer takes
  down the whole gateway.
- **Telegram inbound** — replies and quotes (`message.quote`, `reply_to_message`
  text/caption/file/photo) are folded into the agent prompt. Follow-up text
  waits until in-flight attachment downloads finish, so a file without a caption
  is not dropped when the next message arrives during save.
- **PTY** — the master fd is guarded against reuse after close.

### Tests

- Provider model refresh/default, MikroLLM bootstrap and catalog preset.
- Telegram inbound (reply, quote, file race, photo references) and `/stop` on the shared session.
- MAX short command menu and webhook host profile.
- Session doctor, admin support tickets, and admin-only extension settings.
- TUI media links, sub-agent step-limit toggle, PTY fd close.

## 1.1.11 — 2026-09-18

### Added

- **SDD project pin** — `sdd_init` / `sdd_create_change` bind the conversation
  workspace to the directory that owns `openspec/` (file tools + terminal).
  A live git worktree still overlays that pin. `/change leave` and archive drop
  the worktree bind but keep the project pin.
- **SDD spec repo** — Studio `.holix/project.json` `repos[].role=spec` is the
  only OpenSpec root for that product. `sdd_*` write there; `sdd_init` in a
  `role=code` clone is refused. Without `role=spec`, SDD uses only clones that
  already contain `openspec/` (no scatter into every repo). File-tool jail stays
  the product directory so all member clones stay in scope.
- **Telegram / MAX** — per-profile default `max_steps` is set from `/menu` →
  **Steps** (presets 30/60/90/120/180/300) or `/steps N` (10–500). Stored on
  the Holix profile like Reflexion/pipeline.

### Fixed

- **Session todos** — a fully completed/cancelled checklist is dropped at the
  start of the next user turn (prompt, TUI bar, Telegram/MAX live card). It no
  longer repeats in every following message.
- **SDD archive** — a full domain spec with ``### F-1. Title`` (no
  ``## ADDED Requirements`` / ``### Requirement:``) merges into
  ``openspec/specs`` instead of refusing the archive. Common after RU/agent fill.
- **SDD worktree jail** — git objects under the linked clone `.git` (`GIT_DIR` /
  `--git-dir`) are allowed so agents can merge from a worktree; the clone
  working tree stays blocked.

### Changed

- **Self-diagnose** — autopsies the full session (history + trajectory): failed
  tools, false «готово», loops, step-limit, unanswered asks. Returns `plan.do_now`
  / `ask_user` / `auto_fix`. Skill patches only when the session is about wrong
  file delivery. Tools are taken from chat messages, not only trajectory.

- **Step budget** — auto-extend no longer treats `TimeoutError:` / `error` inside
  source dumps as a hung tool. When auto-extend cannot continue, the **main**
  agent pauses with Continue (+`max_steps_extend_by`) / Abort instead of
  dumping a diff as the final message. User continues are capped by
  `HOLIX_MAX_STEPS_USER_MAX_EXTENSIONS` (default 10). TUI, Telegram, and MAX
  show the two-button prompt. Sub-agents still auto-extend, then fail with a
  step-limit error (no dump).

### Tests

- Error-token health check, dump-as-final auto-extend, Continue/Abort pause.
- Messenger per-profile `max_steps` persist + Telegram/MAX picker callbacks.
- SDD project pin overlay, leave-keeps-pin, nested `sdd_init`, worktrees off.
- Dedicated spec repo (`repos[].role=spec`): init/create/list refuse code clones.
- Without `role=spec`, SDD uses existing `openspec/` clones only (no scatter).
- Finished session todos drop on the next user turn.
- Worktree jail allows clone `.git` only; clone working tree stays blocked.

## 1.1.10 — 2026-09-04

### Added

- **SDD worktree on process waiters** — `wait_subagent_result`, `delegate_to_subagent`,
  `list_subagents` (`to_status_dict`), and `sdd_apply` dispatch jobs expose
  `worktree` when a Studio process waiter is bound to `.holix/worktrees/<change_id>`.

### Tests

- Handle status, dispatch job fields, and `wait_subagent_result` JSON include `worktree`.

## 1.1.9 — 2026-09-03

### Added

- **SDD + Studio processes** — spawn of an assignee bound to a Studio process
  is a process waiter (`followed_process`). `wait_subagent_result` /
  `list_subagents` / `sdd_apply` / `sdd_dispatch` expose that the job is a
  process run; the SDD task is done only after the process finishes, not the
  first child step. Process-step jobs (`p-*` / «You are a step in a Studio
  process») do not auto-check `tasks.md`. `sdd_check_task` does not cancel
  the process waiter.

### Changed

- **pgvector** — `CREATE EXTENSION vector` is skipped when the extension is
  already present (native Postgres: deploy installs it as superuser; the
  `holix` role is not superuser). Extra `all` includes `psycopg`.

### Tests

- Process-step auto-check skip, `followed_process` on dispatch / status,
  `sdd_check_task` does not terminate a process waiter.

## 1.1.8 — 2026-09-03

### Added

- **Site page research** — `research_site_pages` fans out `page_analyst` sub-agents
  over real links from `fetch_url` (`## Links on this page`) so the main agent
  does not crawl dozens of URLs itself. Waves respect `subagent_max_concurrent`.
  If sub-agents are off, the tool fetches the same bounded list directly.
- **Chat file delivery** — `send_chat_files` is a core tool (always on the LLM list
  with lazy tools). Prompt: Telegram/MAX attachments go through that tool, not
  `read_file` / `cat`.
- **Self-diagnose** — `self_diagnose` inspects the current session (user asks vs
  tools vs claims, LLM turn stats, skills). Trigger phrases such as «проверь себя»
  / «ты отвечаешь неправильно» / «check yourself». Honesty nudge if the model
  replies without the tool. Can stage a skill patch for wrong chat-delivery
  procedures.

### Changed

- **`fetch_url`** — HTML pages include real `href`s under `## Links on this page`;
  do not invent paths. Same URL is not refetched in one conversation.
- **Session first** — look in this conversation before `web_search` / a new crawl.
- **Step budget** — extra `max_steps` are not granted when recent tools are only
  `fetch_url` / `web_search`.

### Docs

- Telegram/troubleshooting/overview point at the tools above (no contract copy).

## 1.1.7 — 2026-08-31

### Fixed

- **Terminal** — enable `pipefail` in bash only (dash `/bin/sh` skips it);
  `pytest | tail` with FAILED in output is reported as Error even when the
  pipe's exit code is 0.
- **Final answer** — pytest / traceback dumps are not shown as the assistant
  reply when the model hits max steps (short note + first FAILED line instead).
- **Holix init** — phrases like «инициализацию Holix» / `HOLIX.md` expand to the
  same `/init` prompt (and seed `.holix/HOLIX.md` when missing).
- **Studio product SDD** — `sdd_create_change` no longer keeps free-form slugs
  (`stars-key-for-non-members`); it allocates `{task_prefix}-{n}` from
  `.holix/project.json` and adds a board task so analysis can run.

### Tests

- Terminal pipefail / red-pytest-as-error, init-intent expansion, product
  change ids, messenger and `pick_best_tool_final` skip pytest dumps.

## 1.1.6 — 2026-08-31

### Changed

- **System prompt** — navigate code with `lsp` (`symbols` / `hover` / `definition` /
  `references` / `implementation`); `diagnostics` is one-file, not a repo lint.
  Review/analyze must not pytest-loop or start the app unless asked. Test commands
  must not be piped to `tail`/`head` (hides the real exit code). The run/debug
  loop applies only after the agent changed code.

### Tests

- Prompt and `lsp` tool description assert navigation-first wording.

## 1.1.5 — 2026-08-31

### Fixed

- **ReAct read/test loops** — step budget no longer extends when an implement/fix
  task only reads files or re-runs a failing pytest without `write_file`.
- **Introspection guard** — block `inspect.getsource` / `dir()` / `__code__`, not
  every `python -c … import`. Refusal text is generic (no DaData). Echoing that
  refusal as the final answer is treated as an honesty retry (`write_file`).
- **Trajectory** — `ToolCallResultEvent` is `tool_call_result`, not generic `error`.
- Terminal tool output drops `DEBUG`/`TRACE` log lines (pytest + aiosqlite noise).

## 1.1.4 — 2026-08-31

### Changed

- **Claude-style deferred tools** — the LLM `tools` list is a core set
  (files, shell, `lsp`, `ask_user`, `skill_view`, `tool_search`, …). MCP,
  browser, SDD, SQL, notebook, jobs, and other builtins load via
  `tool_search` (`enable_matches=true` by default) for this session.
  Registered tools stay executable. `HOLIX_LAZY_TOOLS=0` restores the full
  catalog.

### Tests

- Live LLM **69–71**: initialized agent offers the core schema only; the model
  must `tool_search` before `session_search` / `notebook_edit`, and
  `enable_matches` attaches those tools for the rest of the session.

## 1.1.3 — 2026-08-30

### Added

- **Coding-agent tools** — `apply_patch` (Codex multi-file patch, atomic, jail + ActionGuard),
  `job_monitor`, `subagent_control`, `tool_search`, `session_search`, `notebook_edit`,
  `plan_mode`, `lsp` (multi-language: **Pyright** default for Python, then
  basedpyright/pylsp/jedi; JS/TS, Go, Rust, JSON/HTML/CSS, YAML, Bash, …;
  `holix lsp setup` / `holix doctor`). `holix lsp setup` is an interactive
  picker (recommended / all / missing / optional / ids / `recommended,go,rust`)
  and installs chosen servers **plus** missing toolchains (Node, Go, rustup,
  Ruby, Homebrew formulae). `ask_user` now takes `questions[]` with
  option buttons, blocks the loop, and is available on main as well as sub-agents.
  Aliases: `ApplyPatch`, `Edit`→`patch_file`, `EnterPlanMode`, `Task`/`Agent`, `Monitor`/`TaskStop`,
  and the rest of the Claude/Codex leaked names. GPT/Codex prefer `apply_patch`;
  Claude/Qwen/DeepSeek prefer `patch_file`. See [TOOLS.md](en/TOOLS.md).

### Changed

- **Leaner agent context** — load 80 recent messages (was 200); older tool dumps
  cap at 1.2k chars (last 6 tools stay at 6k); auto-compress at 70% of the window
  (warn at 55%). System prompt no longer repeats the tool catalog (schemas stay on
  the API `tools` list); measured system-prompt tokens replace the 4k reserve guess.
  Memory injection skips the current chat and compress-summaries; CLAUDE.md is
  skipped when AGENTS.md is already loaded.

## 1.1.2 — 2026-08-29

### Added

- **pgvector agent memory** — `HOLIX_VECTOR_BACKEND=pgvector` stores conversation,
  LTM, and skill embeddings in Postgres (`HOLIX_VECTOR_DSN` / `STUDIO_DATABASE_URL`,
  table `holix_vectors`, MiniLM 384-d). Default remains on-disk Chroma. Sub-agents
  share pgvector instead of isolating a temp Chroma dir (avoids Studio SIGSEGV/502).
  Optional extra: `pip install 'Holix[pgvector]'`.

## 1.1.1 — 2026-08-29

### Fixed

- **Chroma PersistentClient singleton** — opening two `PersistentClient`s on the same directory segfaults in `chromadb_rust_bindings` (Studio 502 after SDD apply via sub-agents). Conversation memory and LTM now share one client per path; extra Studio sessions and in-process sub-agents reuse it.

## 1.1.0 — 2026-08-27

Code mode, SDD git worktrees, OS sandbox, persistent PTY, ACP, session todos, and Telegram/MAX stability.

### Added

- **SDD git worktrees** — `sdd_create_change` creates a linked git worktree (`.holix/worktrees/<id>`, branch `change/<id>`) and binds the conversation to it. File tools, terminal, and sub-agents use that tree. `/change` lists, switches, or leaves. `HOLIX_WORKTREE=0` keeps the old in-place scaffold. Main clone stays on its current branch. After `sdd_archive`, if the only uncommitted files are under `openspec/`, Holix commits them (`sdd_archive <id>`) and `git worktree remove`. Extra dirty files keep the tree and return porcelain status. Gateway/Telegram start runs `git worktree prune` and, when over `git_worktrees_max`, drops archived+clean trees.
- **Telegram/MAX `/help` guide** — scenario menu with inline submenus (getting started, chat, sub-agents, skills, SDD, models, memory, cron, MCP, permissions, files, commands). Sub-agents submenu covers type setup (`/subagent-types`), spawn, and Code mode. `/help sub` opens it directly. `/start` uses the same menu.
- **Session todos** — `todo_write` replaces a per-conversation checklist (pending / in_progress / completed / cancelled). The list is sticky at the top of TUI (under the process bar) and in Telegram/MAX live status. `/todos` reprints it. Not proof of work — real tools still required. See [TUI.md](en/TUI.md).
- **Search-replace first** — edit existing files with `patch_file` (`old_string`/`new_string` or `replacements`). `write_file` is for new files or a full rewrite. Coder/writer types now include `patch_file`; Code mode SDK says the same. Claude-style `StrReplace` args work.
- **Process-exit wakeup (TUI)** — when a live background process disappears, Holix queues a turn (or runs one if idle) so the agent can inspect the log instead of busy-polling. User `/process-stop` does not auto-wake. Cap: 3 consecutive wakes until the next real user prompt.
- **Session trajectory** — append-only JSONL of agent events (tools, finals, subprocesses, todos) under `profiles/<name>/data/trajectory/`. `/trace` (optional `N` or `search <query>`) in TUI/Telegram/MAX. Streaming token deltas are not stored. Secrets in tool args are redacted.
- **OS sandbox + `/permission`** — session presets `workspace-write` (Seatbelt/bwrap, writes only in workspace/tmp), `read-only` (no mutating tools), `danger-full-access` (unconfined, auto-allow HIGH). Default: workspace-write when jail is on, otherwise danger-full-access. Restricted modes fail closed if no backend. `HOLIX_PERMISSION_MODE` overrides the default. Not written to `config.yaml`.
- **Skills on-demand** — the system prompt gets a compact name+description index (suggested first). Full `SKILL.md` bodies load only via `skill_view`. Bundled/hub skills are no longer inlined.
- **Persistent PTY** — on POSIX, `run_terminal_command` keeps a per-conversation shell (`cd` / `export` stick). `/pty on|off|reset`. Disable with `HOLIX_PTY=0`. Not on Windows.
- **Sub-agent fork** — `delegate_to_subagent(..., fork=true)` or `/subagent-spawn --fork` seeds the child with completed parent turns (not the in-flight tool call). Isolated tools, PTY, todos, and permission. Default remains a fresh spawn.
- **ACP client** — `run_acp_agent` drives an out-of-process [Agent Client Protocol](https://agentclientprotocol.com) coding agent (`HOLIX_ACP_COMMAND`, e.g. `grok --acp`). Fresh session; permission prompts auto-answered (`HOLIX_ACP_PERMISSION=reject|allow`).
- **Code mode (opt-in)** — `tools_presentation: native | code | both` in profile `config.yaml` (default `native`). In `code` the model calls only `run_code` and writes a Python program against a generated SDK; each inner `tools.name(...)` still goes through ActionGuard and the workspace jail. Isolated subprocess; no nested `run_code` / `execute_python`. See `docs/en/CODE_MODE.md`.

### Fixed

- **Parallel sub-agent confirmations** — Telegram/MAX kept one inline keyboard and cleared callback tokens when the next `run_code` asked for approval. Sibling jobs waited forever (`confirmation_timeout=0`). Each prompt now has its own buttons; unused tokens stay. Sub-agent conversations time out after 300s and continue (deny) instead of hanging.
- **LangGraph `database is locked`** — each overlapping graph (Telegram, Studio host sessions, sub-agents) opened its own SQLite connection to `checkpoints.db`. WAL still serializes writers; a 30s wait then failed the turn. One shared connection per process now; sub-agent graphs use in-memory checkpoints; writers wait up to 60s; autocommit so LangGraph SELECTs do not hold a read transaction.
- **Browser launch hang** — Chromium `launch` is capped at 30s and no longer holds the session lock, so a stuck launch cannot block `close()`. Context/browser close has an 8s timeout. `browser_open` maps `networkidle` to `load` (long-polling pages never go idle).
- **PTY write busy-loop** — non-blocking `os.write` to the persistent shell used `except BlockingIOError: continue` on the asyncio loop. When the slave stopped reading (full output buffer / large command) Telegram spun at 100% CPU, `getUpdates` sockets stuck in `CLOSE_WAIT`, and the bot looked dead. Writes now sleep, drain output, and honor the command timeout.
- **Code mode `import tools`** — the worker already injects `tools`; models still write `import tools` / `from tools import …`. That used to raise `ImportError: Import of 'tools' is not allowed`. Those imports now alias the SDK. `os` and other unsafe modules stay blocked.
- **Code mode multiline strings** — wrapping the program in `def __holix_user()` no longer `textwrap.indent`s the interior of `"""..."""` / `'''...'''`. `write_file` was saving extra leading spaces on every line after the first (e.g. `requirements.txt`).
- **Code mode workspace cwd** — `run_terminal_command` from a program (and with jail off) starts in `workspace_root`, same as relative `write_file` / `list_directory`.
- **Code mode honesty** — nudges tell the model to call `run_code`, not native `write_file` / `run_terminal_command`.
- **Code mode servers** — `start_background_process` / `check` / `stop` / `restart` / `list` are allowed inside the program. `run_terminal_command` still refuses uvicorn and points at `tools.start_background_process(...)`.
- **Streaming LLM open timeout** — if the proxy accepts TCP but never sends HTTP headers, the first ReAct step no longer waits on httpx's 600s read timeout. Open uses `llm_step_timeout` (default 300s).
- **Honesty vs clarifying questions** — a first-turn spec quiz («прежде чем писать код… напишу код после ответа») is no longer treated as an unexecuted work claim.
- **Code mode surfaces** — TUI / Telegram / MAX show a collapsed `run_code` card (`description` + inner tool names), not the program body. Inner ActionGuard confirms are unchanged.
- **Code mode per-slot presentation** — `tools_presentation_by_slot` (e.g. `coder: code` while `main` stays `native`).
- **Code mode read-only parallel** — `tools.parallel(("read_file", {…}), ("grep", {…}))` for `risk_level: no` tools. Writes stay serial. Caps: `code_mode_wall_timeout_s`, `code_mode_max_inner_calls`, `code_mode_parallel_readonly`.
- **Messenger sub-agent manager** — Telegram/MAX Sub-agents menu: Code mode for main (`native`/`code`/`both`), list of built-in and custom types, create from a description (type is listed immediately), generate/write personality, description, tools, model, temperature, per-type Code mode. Built-in overlays persist in `subagents/overlays.json`. `/code-mode`, `/subagent-types`.
- **Relative tool paths with jail off** — `.` / `src/foo` resolve against `workspace_root`, not process CWD (macOS LaunchAgent often resets cwd to `$HOME`, which hung Telegram on `list_directory`).
- **Terminal `>/dev/null`** — safety still blocks `/dev/tcp` and raw disks, but `curl … >/dev/null` / `2>/dev/null` is allowed (whitelist off was still matching `>\s*/dev/`).
- **Code mode worker errors** — user `IndexError` / `ImportError` no longer dump a Holix `worker.py` traceback into the chat. `import os` says to use tools. Native tool calls in `code` mode show a wrap-into-`run_code` example.
- **TUI prompt queue** — if the agent is still running, Enter queues the next prompt (yellow bar between transcript and input). Click a row to edit, × to drop. Queued prompts run in order after the current turn. Ctrl+S stops the current turn and leaves the queue.
- **TUI live process bar** — the top of the screen lists only OS-alive background processes (all of them). Stopped/crashed jobs are removed; the bar polls every 2s. Click a row for its log.
- **Docs** — TUI (queue + live process bar), Code mode, Telegram/MAX type manager. One canonical page per topic; site nav grouped; TOC on long pages.
- **TUI workspace** — tools use the directory where `holix tui` was launched (not `profiles/<name>/workspace`). Telegram/MAX keep the profile workspace. Not written to `config.yaml`.

### Tests

- Git worktree bind/archive/prune; shared SQLite checkpointer and in-memory sub-agent saver.
- Code mode worker/SDK, ACP client, PTY, todos, trajectory, OS sandbox, permission presets.
- TUI prompt queue, live process bar, todo list, launch workspace.
- Telegram/MAX help guide and sub-agent type manager.
- Parallel messenger confirmation tokens; sub-agent confirmation 300s timeout.
- Browser launch timeout / `networkidle`→`load`; `skill_view` on-demand bodies; sub-agent fork.
- PTY module imports on Windows (`fcntl` is POSIX-only). `/change` is reserved; Telegram/MAX menu stays at 32 commands (`/pty` remains TUI/CLI).
- ReAct system prompt ignores MagicMock `subagent_system_prompt` / skills (unit tests).

## 1.0.18 — 2026-08-24

### Added

- **Forwarded Telegram / MAX messages** — the agent processes reposts: text, photos, videos, animations, video notes, and files. MAX flattens `link.type=forward` (original text/attachments live on the linked message). Forwards without a caption still run the agent instead of waiting for a follow-up task.
- **Messenger live sub-agent watch** — `/subagents` in Telegram and MAX lists jobs with buttons. Tapping one shows the last 5 steps, refreshed every 5 seconds, with Stop and Exit. Only one sub-agent can be watched per chat.
- **Background process logs** — the pinned process notice in Telegram/MAX has **Watch logs** and **Stop process**. Watch logs opens a live tail (every 5 seconds) of the process log file.
- **Background process pins** — Telegram/MAX pin by script. The same script replaces the previous pin; different scripts stay pinned together. Dead or stopped processes unpin automatically.

### Fixed

- **Sub-agent waits for the human** — when the supervisor (or `ask_user`) asks a question, the job pauses ReAct steps until the reply. After the answer, stale tool-loop traces are ignored until a new step, so the supervisor no longer kills the job as `loop` before the model can follow the answer.
- **Tests stay in the terminal** — `pytest` / `uv run pytest` / `npm test` / builds are refused by `start_background_process` and must use `run_terminal_command`. Background processes start only when the user asked to run in the background or to start a long-lived server/bot.
- **Telegram/MAX sub-agent questions after the main turn** — `ask_user` / supervisor prompts were emitted, but the messenger unsubscribed from the event bus when the parent run finished, so waiting jobs never showed a question in the chat. A session-lifetime listener now posts a dedicated message (job id in the title and Reply button), truncates huge tool dumps, logs send failures, and uses the profile locale (ru). Supervisor copy names the job (`coder-2`) instead of a generic «Кодер».
- **Long-session honesty loop** — action-honesty nudges (`[Action honesty…]`) are graph-only and no longer saved into conversation history. Streaming also no longer writes «Сделаю…» to memory before the honesty check. A fat Telegram session was few-shotting the model to narrate without tools, then refusing after 3 retries; a new chat worked because it had a clean context.
- **Built-in sub-agent models** — `coder` / `researcher` / … now use `agent_models.<type>` when that slot is set (e.g. `coder` → `ornith-1.5:35b`). Previously only custom types with `model_slot` could leave the parent model, so switching `main` to kimi also moved Holix `coder` workers onto kimi.
- **Honesty empty final** — a ReAct honesty retry (`is_final=False`, no tools) no longer goes to Reflexion and finalize with an empty answer. The graph loops back to `react`.
- **`holix subagent list`** — lists jobs for the whole profile (Telegram, Studio, CLI), not only the current process. `holix -p PROFILE subagent …` registers the command (lazy CLI load).
- **Telegram/MAX sub-agent questions** — when several jobs wait (`coder-1`, `coder`, …) the bot no longer dumps CLI `/subagent-reply`. Each question has a Reply button; free text opens a picker; a Telegram reply to the question message goes to that job.
- **MAX profile switch** — session profile change attaches background listeners with the polling/webhook client, not a missing `HelixMaxBot._client`.
- **ReAct pause gate** — `wait_while_paused` is awaited only for a real coroutine (not a `MagicMock` handle on test agents). Sub-agent detection requires a string `subagent_system_prompt`.

### Tests

- MagicMock agents are not treated as sub-agents; `_apply_supervisor_guidance` does not await mock pause.
- MAX `_get_session` mapped/fallback profiles no longer require `HelixMaxBot._client`.

## 1.0.17 — 2026-08-22

### Added

- **Telegram visible-profiles plugin hook** — Studio (and other extensions) can restrict `/profile` to the profiles a messenger user is allowed to use. Switching persists the Telegram user→profile map.

## 1.0.16 — 2026-08-22

### Fixed

- **Telegram empty final after tools** — honesty retries still left `final_response` empty after MCP/tools succeeded (project list, Yandex share). The graph now fills the final from tool results, and messengers format MCP JSON (`sdd_projects`, public URLs) instead of dumping JSON or showing «Агент завершился без ответа». Telegram also sends a plain-text fallback if HTML parse fails.
- **Ollama 400 on `/api/chat`** — do not send `think: false` for models that do not support thinking (that 400s the native API). Normalize tool schemas and message content. Fall back to OpenAI `/v1` if native chat still rejects the request.
- **Cron delivery** — Telegram / MAX results go to the **active** chat session (not `cron-<id>` in `/sessions`). Studio opens a **new** chat session per run. Telegram notify uses real HTML (no `<br>`). Cron worker registers messenger hooks.

### Tests

- Graph loop copies MCP project-list tool output into `FinalResponseEvent`.
- `pick_best_tool_final` formats Studio project JSON and prefers share URLs over earlier errors.
- Cron delivery channels, active-session pick, Studio new-session file, Telegram HTML without `<br>`.

## 1.0.15 — 2026-08-22

### Fixed

- **Telegram empty final** — ReAct honesty retries can finish a run with empty `final_response`. The graph now always emits `FinalResponseEvent` so Telegram/MAX deliver tool output or a fallback instead of «Агент завершился без ответа». Presenter also fills from recent tools if the live buffer is still `running`.

### Tests

- Graph loop emits an empty final when honesty cleared the answer.

## 1.0.14 — 2026-08-21

Custom slash commands, HOLIX.md bootstrap with AGENTS.md/CLAUDE.md/rules.md, native Ollama chat, and an LM Studio preset.

### Added

- **Custom slash commands** — markdown files in `.holix/commands/` (project) and `~/.holix/commands/` (user). `review.md` → `/review`; nested `test/unit.md` → `/test:unit`. Supports YAML frontmatter (`description`, `argument-hint`, `allowed-tools`, `model`), `$ARGUMENTS` / `$1` placeholders, `/commands` and `/commands reload`, and listing in `/help`. Project files override user files.
- **Project instruction files** — `AGENTS.md`, `CLAUDE.md`, and `rules.md` / `RULES.md` at the repo root (and nested packages) are loaded with `.holix/HOLIX.md`.
- **HOLIX.md bootstrap** — search four levels (Studio `projects/<slug>/<repo>`), create a skeleton when missing, and migrate a repo-root `HOLIX.md` into `.holix/HOLIX.md`.

### Fixed

- **Ollama native `/api/chat`** — Ollama providers use the same native chat path as LiteLLM `ollama_chat/` (not OpenAI `/v1`). Set `metadata.native_chat: false` to keep `/v1`. Optional `metadata.num_ctx` / `think`.
- **LM Studio preset** — `lmstudio` is OpenAI `/v1` on port 1234 (`LMSTUDIO_HOST`). It is not wrapped in Ollama native chat.
- **Ollama reasoning models empty Telegram replies** — Kimi K2 / Qwen3 put tokens in `message.reasoning` and leave `content` empty unless thinking is off. Holix now sends `think: false` (and `enable_thinking: false`) to Ollama-like endpoints. Opt in with provider `metadata.enable_thinking: true`.
- **`/init` runs in ReAct** — TUI no longer switches the session to Plan & Execute (that opened a plan-review gate instead of writing `.holix/HOLIX.md`). Same as Studio / Telegram / MAX.

### Tests

- Custom slash parse/expand, `/commands`, reserved names, allowed-tools aliases.
- Instruction-file discovery and HOLIX.md skeleton / migrate.
- Ollama native client, think-off extras, LM Studio stays on `/v1`.

## 1.0.13 — 2026-08-21

SDD artifact read/patch, persist-tool honesty, empty ReAct recovery after writes, and a higher step-budget default.

### Added

- **SDD tools** — `sdd_read_artifact` (proposal/design/tasks/delta specs) and `sdd_update_spec` (add/modify/remove a requirement with a main-spec preview). Status/write/update tools are available to sub-agents.
- **Step budget** — default `HOLIX_MAX_STEPS_MAX_EXTENSIONS` 3→10; profile can set `max_steps_extend_by` / `max_steps_max_extensions` / `max_steps_hard_cap`.

### Fixed

- **Honesty persist evidence** — `write_file` / `patch_file` / `sdd_update_spec` count as filled artifacts; honesty-nudge user turns no longer wipe that evidence.
- **Empty ReAct sub-agents** — after successful writes, an empty model reply is summarized as the final instead of failing the job.
- **Terminal whitelist** — `HOLIX_TERMINAL_COMMAND_WHITELIST` comes from the execution profile `.env`, not the Studio process env.

### Tests

- Delta spec patch add/modify/remove, `sdd_read_artifact` / `sdd_update_spec` tools.
- Honesty `write_file` evidence and nudge-not-a-new-request.
- Sub-agent empty-final recovery after persist tools.
- Terminal whitelist follows the conversation profile.

## 1.0.12 — 2026-08-20

`uv tool install "Holix[all]"` installs the latest release, and `holix --version` prints the package version.

### Fixed

- **`Holix[all]` on PyPI** — drop unpublished `holix-extension-demo` from the `all` extra so the resolver no longer backtracks to 0.1.21.
- **`holix --version` / `-V`** — print the installed package version and exit (no profile required). `holix version` still shows the panel.

## 1.0.11 — 2026-08-19

Staged skill proposals (no live write until approve), child jobs on the same ReAct engine as main, and skill-review UX in CLI, API, Telegram, and MAX.

### Added

- **Skill staging** — session self-improve and `skill_manage` open a pending draft; live `SKILL.md` is written only after approve (or auto-apply for high-quality patches). Tools: `skill_view` / `skill_manage`.
- **Quality + curator** — heuristic quality score/tier, duplicate/junk gates, and a deterministic archive of stale agent-created skills (`_archive`, no deletes of protected skills).
- **Learn** — `/learn <hint|url>` (a local path is handed to the agent to read via tools) and `holix skills pending|approve|reject`.
- **Achievements** — skill-hygiene counters next to the skills dir.
- **ReAct sub-agents** — process/async jobs run a filtered `HolixAgent` on the parent graph (honesty, compression, empty-reply continue). Runtime supervisor drains `guidance` / `revise` / `cancel` into the same turn.
- **Messenger review** — Telegram and MAX post staged-skill notices with approve/reject buttons.

### Fixed

- **Unfinished announcements** — «Let me start with…» / «Начну с…» after tools is not a finished step.
- **Empty child replies** — blank LLM output retries instead of closing the job.
- **Timeouts** — `subagent_process_timeout` default 3600s; supervisor idle 300s so a slow model call is not hung. Supervisor knobs are on the runtime config and profile.
- **Textual tool calls** — broader Qwen/Hermes XML recovery; timeout markers treated as aborted finals.

### Tests

- Skill proposal, quality, curator, dedup, live path, tools, slash `assign=True`, live-LLM lifecycle (not in CI).
- Sub-agent ReAct runner, supervisor empty-reply, unfinished-work honesty, textual tool-call recovery, achievements.

## 1.0.10 — 2026-08-17

MCP tools per agent slot, fewer coder tool-loops, and live provider model lists without stale catalog aliases.

### Added

- **MCP by slot** — connect the union of assigned MCP servers, fill popular configs (e.g. Context7), harvest tools when a slow `npx` server becomes ready, and filter tool schemas by agent slot.
- **Process-mode MCP** — child processes start assigned MCP even when the parent profile only had a stub manager.
- **Supervisor loop diagnosis** — structured “what is stuck / what is known / what to fix”; escalate to `ask_user` before stopping a looping sub-agent.

### Fixed

- **Coder loops** — detect service launches across languages; treat inspect/`python -c` and no-op rewrites as non-progress; tighten step-budget and supervisor guidance (venv package hunts, inspect, noop writes).
- **Stale model aliases** — do not inject `default_model` / catalog `popular_models` that `/v1/models` did not return (drops leftovers like `qwen3.8-27b-mac1`).

### Tests

- MCP assignment, service/introspect/test-run signals, step budget, supervisor `ask_user` escalation, live model-id filter.

## 1.0.9 — 2026-08-15

Tool-call recovery and aliases, CPU-safe Chroma embeddings, LangGraph checkpoint size guard, and LTM context-recall tests.

### Added

- **Tool name aliases** — map foreign / leaked tool names to Holix tools so models that invent alternate names still dispatch correctly.
- **Textual tool-call recovery** — recover tool calls embedded in assistant text when the provider omits structured `tool_calls`.
- **File tools** — `grep_files`, `glob_files`, and `delete_file` for safer workspace search and removal workflows.
- **Checkpoint size auto-reset** — when `checkpoints.db` (+ WAL/SHM) exceeds `HOLIX_CHECKPOINT_MAX_MB` (default **200**), Holix deletes and recreates an empty DB on the next graph open; `HOLIX_CHECKPOINT_AUTO_PRUNE` toggles the guard. Does not touch `memory.db` / LTM.
- **reg.ru DNS-01 hooks** — deploy helpers for ACME DNS challenge (`holix-studio-deploy/scripts/dns-hooks/`).

### Fixed

- **Chroma embeddings on weak/CPU hosts** — force ONNX MiniLM on CPU and avoid CoreML paths that stall or misbehave on macOS.
- **Confirmation / tool schema** — tighter alias dedup and confirmation handling for recovered tool calls.

### Tests

- LTM context recall: paraphrase semantic/episodic/strategic search, `memory_retrieval_node` injection, `/forget` vs LTM, profile isolation, path layout.
- Checkpoint auto-prune (over/under limit, cooldown, settings → runtime bytes).
- Tool schema dedup, textual tool-call recovery, chroma embeddings CPU path.

## 1.0.8 — 2026-08-14

Tool confirmation UX, context overflow from huge tool dumps, reasoning-only answers, and test harnesses.

### Added

- **Confirmation policy on the TUI** — status and ready banner show `auto_allow_threshold` / `non_interactive` so it is clear why the confirmation modal may not appear.
- **Unattended / bench policy** — `HOLIX_UNATTENDED` / `HOLIX_BENCH` force `auto_allow_threshold=high` and disable plan review without setting `non_interactive` (which would deny high-risk tools).
- **Env aliases** — `AUTO_ALLOW_THRESHOLD`, `HOLIX_AUTO_ALLOW_THRESHOLD`, `NON_INTERACTIVE`, `HOLIX_NON_INTERACTIVE` documented in `.env.example`.
- **Reasoning-only short answers** — recover explicit `Answer:` / numeric results when the model returns empty `content`.
- **User-case journeys** — `tests/user_cases` (scripted LLM + real tools) and `scripts/test_tui.sh` / `scripts/test_live_llm.sh`.
- **Release skill** — «сделай релиз» / `/make-release` opens a PR, waits for GitHub CI, merges to `main`, and tags the next version.

### Fixed

- **TUI confirmation modal hang** — `/1`–`/4` or agent stop while a modal is open now releases the lock and pumps the next queued confirmation.
- **Runaway tool output** — cap terminal stdout/stderr, graph tool messages, and conversation memory; sanitize oversized tool rows on reload, token usage, and compress so one dump cannot report 600%+ context.
- **DuckDuckGo Instant Answer** — accept HTTP 202 and parse JSON regardless of content-type.
- **Wheel metadata vs twine** — pin hatchling `<1.30` so builds keep Core-Metadata 2.4 (twine 6.2 rejects 2.5).

### Tests

- ConfirmationPresenter queue + external resolve.
- `sanitize_messages_tool_content` bounds token usage.
- Recover short answers from reasoning.
- User-case, TUI Pilot, and live-LLM harnesses (`live_llm` stays out of CI).

## 1.0.7 — 2026-08-08

Terminal safety when whitelist is off, and SDD archive merge gates.

### Fixed

- **Destructive terminal patterns with whitelist off** — `HOLIX_TERMINAL_COMMAND_WHITELIST=false` still blocks `rm -rf`, `curl|sh`, `mkfs`, `dd`, shutdown/reboot, etc. (`blocks_dangerous_patterns` always applied).
- **SDD archive without merge** — `archive` refuses to move a change unless delta specs merge into main `openspec/specs/<domain>/spec.md` (unless `force=true`).
- **Plan path resolution** — relative plan paths resolve against profile `workspace_root`, not process CWD (Studio list/open plans).

### Tests

- Terminal dangerous patterns when whitelist is disabled.

## 1.0.6 — 2026-08-05

Agent reliability for messengers: anti-monologue pipeline, classic/modern switch, background process history, and workspace access for admin (jail-off) profiles.

### Added

- **Agent pipeline switch** — `classic` (≈1.0.2 quiet UX) vs `modern` (full anti-monologue honesty); Telegram/MAX menu + `HOLIX_AGENT_PIPELINE` (default classic).
- **Reflexion / meta toggles** — Telegram and MAX status menus can turn self-refinement on/off (default off on production profiles).
- **Pin background process notices** — Telegram pins a process message with stop; MAX pins in groups when admin.
- **Background process history** — stopped rows stay in `background_processes.json` (up to 30 days) with restart command via `list_background_processes`.
- **Chat max_tokens default 8192** — `HOLIX_AGENT_CHAT_MAX_TOKENS` raised to reduce mid-answer truncation loops.
- **Content-loop metrics** — `/metrics` reports `content_loop_collapsed`.

### Fixed

- **Monologue collapse** — harden `collapse_repetitive_text` for `bot.py` dots, mid-loop typos (`bot_bot`), ellipsis-glued spam; stream abort + hard-trim; classic path never ships multi-KB loops.
- **Classic mid-task stop** — force tools on action requests; never finish on «сделаю/создаю/запускаю» without tool calls; pathological loops nudge on classic too.
- **Truncation notice not final** — modern does not treat system truncation wall as a completed task.
- **Own workspace when jail off** — admin/ops may `mv`/`cp` into `…/profiles/<name>/workspace`; secrets and other profiles stay blocked.
- **Clear access-denied terminal errors** — sudo / Permission denied explained in RU for the agent and user.
- **Untracked bot launches** — block long-running bots/servers via `run_terminal_command` (use `start_background_process`).
- **Messenger status streaming** — no live monologue paint when the answer is posted separately.
- **Ruff I001** — import order in Telegram/MAX interactive pickers (CI).

### Tests

- Monologue collapse with `bot.py` + typo variant; classic patho honesty; terminal workspace allow when jail off; background process stopped history; access-denied messages.

## 1.0.5 — 2026-08-05

Messenger reliability: no draft-answer spam, think-tag stripping, and UX toggles.

### Added

- **Sub-agents menu toggle** — Telegram/MAX `/status` panel can enable or disable `enable_subagents` for the active profile (persisted + live agent tools sync).

### Fixed

- **Draft FinalResponse spam** — successful ReAct drafts no longer emit `FinalResponseEvent` before Reflexion; messengers receive a single final after the graph finishes (stops TG/MAX monologue spam like «Что сделаю… Начинаю»).
- **Think/CoT markup in content** — strip `<think>…</think>` and similar tags from assistant text before delivery.
- **Plan monologue without tools** — honesty nudge when the model only narrates a plan («Что сделаю», «Начинаю») without tool calls.
- **Subagent metering** — emit `LLMCallCompleted` for model.calls dashboards on sub-agent runs.
- **Terminal whitelist** — honor profile whitelist toggle over systemd env.
- **Subagent confirmations** — stamp parent `conversation_id` on tool confirmations.

### Tests

- Strip think markup; plan monologue honesty; react defers FinalResponseEvent; messenger subagents settings.

## 1.0.4 — 2026-08-04

Plan-mode UX, OpenTelemetry GenAI conventions, and SDD safety during planning.

### Added

- **Plan-build live progress** — `ThinkingEvent` phases while the plan is generated (context, handbook, LLM wait heartbeats every ~12s, quality retries, save/ready) so Studio/Telegram show the agent is working.
- **OpenTelemetry GenAI** — optional `Holix[otel]` instrumentation (`core/monitoring/genai_otel.py`) with GenAI semantic-convention spans (`chat {model}`, `plan holix`) and token/duration metrics; auto-setup when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Docs: [OBSERVABILITY.md](en/OBSERVABILITY.md).
- **Meta/reflect token metering** — MetaAgent analyze/evaluate emit `LLMCallCompletedEvent` with duration for Studio dashboards.

### Fixed

- **Plan mode must not bootstrap SDD** — planning only **reads** `openspec/` and may run `/init` for `HOLIX.md`; no `sdd_init` / `sdd_apply` / `sdd_propose` in plan prompt tools or generated steps.
- **CI** — drop private `holix-studio` git pin from `uv.lock` so public Actions can `uv sync` without private-repo credentials.

### Tests

- Plan progress, GenAI OTEL no-op, plan SDD guard, planning context (no sdd_init suggestion).

## 1.0.3 — 2026-08-03

Plan orchestration quality, SDD task sizing, and runtime/resource fixes since 1.0.2.

### Added

- **Stable plan identity** — `plan_id` stays in graph state so draft and confirm overwrite one plan file instead of spawning orphans; progress persists and confirmed plans resume without re-review.
- **Plan step checkboxes** — GFM checkboxes track step status through execution; markdown builder/parser keep progress in the plan document.
- **Planning context** — when planning, load `HOLIX.md` and OpenSpec specs; run `/init` pre-scan if the handbook is missing (`core/project/planning_context.py`).
- **Workspace root resolve** — `/init` and planning context resolve against the project workspace root (`core/project/workspace_root.py`).
- **SDD task sizing & resource limits** — task sizing helpers, runtime resource limits (including safe skip of `systemd-run --scope` when Access denied), and subagent runtime registry improvements.

### Fixed

- **Hybrid / auto orchestration** — hybrid mode aligned with plan step orchestration; routers and step orchestration share the same plan-step path.
- **Reasoning-only LLM text** — plan steps no longer treat empty/reasoning-only model responses as final answers.
- **Plan review guard** — resolve the active review guard from the current agent instance (fixes stale guard after rebinds).
- **Telegram messenger admin** — fall back to process environment when profile env lacks admin id.

### Tests

- Plan dedupe, resume, review, planning context, workspace root, step orchestrate, resource limits, react timeout/reasoning empty.

## 1.0.2 — 2026-07-31

Runtime orchestration, Reflexion, A2A, production Docker, and multi-user deploy ergonomics.

### Added

- **A2A (Agent2Agent)** — Holix as A2A **server** (Agent Card + JSON-RPC `/a2a` + REST + **SSE streaming** via `message/stream` / `/a2a/message:stream`) and **client** (`a2a_list_agents`, `a2a_discover`, `a2a_send_message`, `a2a_get_task`). Profile `a2a:` config / `HOLIX_A2A_*`. Docs: [A2A.md](en/A2A.md).
- **Reflexion (main agent)** — after a draft answer, meta evaluator scores quality (+ tool trajectory); low scores inject verbal self-feedback and retry ReAct (`reflect` node). Defaults: `enable_meta_agent` / `enable_self_refinement` **on**. Docs: [EXECUTION_MODES.md](en/EXECUTION_MODES.md#reflexion-self-critique).
- **Step budget extension** — at `max_steps`, health-check may grant more steps when the agent is still progressing (`HOLIX_MAX_STEPS_EXTEND_*`). Applies to main graph/legacy loop and sub-agents.
- **Subagent supervisor (runtime)** — background watcher detects loop / thrash / hang / stall and injects **guidance** into the same job (async + process). Events: `SubAgentSupervisorEvent`.
- **Subagent supervisor (graph)** — in `plan_and_execute`, after `collect`: rework failed wave jobs with repair instructions; merge keeps successes (`prior_job` supersede). Design: [SUBAGENT_SUPERVISOR.md](en/SUBAGENT_SUPERVISOR.md).
- **Docker production stack** — `docker-compose.yml` (full agent / gateway-only / Ollama profiles), `docker-compose.prod.yml`, `docker/env.example`, entrypoint modes (`agent`, `gateway`, extensions pip/drop-in), bootstrap for profile `shared` + workspace jail. Docs: [INSTALLATION.md](en/INSTALLATION.md#path-b--docker).

### Changed

- Default `subagent_default_process_mode` documented as **`async`** (process still available with spawn fallback).
- Mode graphs wire `meta_agent` and `reflect` into `react`, `hybrid`, and `plan_and_execute`.
- Companion autostart flags: `HOLIX_TELEGRAM_AUTOSTART` / `HOLIX_MAX_AUTOSTART` for gateway-only containers.
- Docker default profile is **`shared`** (production-safe; `default` remains dev-only).

### Docs

- Updated EN/RU: EXECUTION_MODES, SUBAGENTS, CONFIGURATION, ARCHITECTURE, MEMORY, INSTALLATION, DEPLOYMENT; supervisor design plan under `docs/plans/`.

## 1.0.1 — 2026-07-29

Patch release focused on **tool isolation**, **gateway security**, and **cooperative cancel** so Studio/agent runs fail closed on secrets and stay killable.

### Fixed

- **`execute_python`** — runs in a **subprocess** with restricted builtins; safe `__import__` for allowlisted modules (fixes `ImportError: __import__ not found`); cooperative cancel + hard timeout kill process tree
- **Terminal cancel** — `run_terminal_command` honours run cancellation and kills the process group on cancel/timeout
- **Workspace jail** — absolute paths under the profile workspace allowed when jail root is set; profile secrets / `$HOLIX_HOME` / caches stay blocked
- **Hub HTTPS** — hub source fetch prefers HTTPS and records commit SHA when available
- **Subagents** — safer spawn/store handling for custom types and cancel/status paths
- **Gateway / API keys** — profile-scoped API key permissions; confirmation and permission checks tightened for unattended / high-risk tools
- **Hermes runs** — run status transitions and cancel semantics (avoid marking cancelled too early; respect exec/read capability checks)

### Security

- Block shell access to Holix profile directories and secrets even when workspace jail is off
- Unattended contexts cannot run unrestricted python/node-style tooling without permission
- Shared permission/confirmation state across parallel agents improved for Studio multi-run

### Tests

- `tests/test_code_executor.py`, `tests/test_terminal_cancel.py`, `tests/test_hub_https.py`, `tests/test_api_key_profile_scope.py`

## 1.0.0 — 2026-07-25

**First stable major release.** Holix graduates from the 0.1.x beta line to a production-oriented 1.0 API for the agent runtime, extension ecosystem, messenger hosts, and gateway.

### Highlights

- **Extension platform** — installable host/agent extensions via `holix-sdk`, drop-in folders, sidecars, Telegram/MAX plugin APIs, and agent self-extension (local only)
- **SDD + subagent runtime** — structured task graph, registry, and hardened gateway orchestration for multi-step work
- **Messenger production** — MAX Long Polling as supervised OS subprocess; billing auto-onboard; dual-path health for extensions
- **Studio companion (optional package)** — browser IDE, workspace tree, agent WebSocket, preview origins
- **Security** — shared `PermissionManager` across parallel agents; terminal whitelist extras can be removed; Windows path/whitelist fixes
- **Browser** — WebM session recording tools for agent-driven browser work
- **Docs** — holix-docs site: full Extensions + holix-sdk guides (RU/EN), self-extension modes, Support Desk tutorial examples

### Added

#### Extensions & holix-sdk
- **Extension framework** — discovery of host (`holix.extensions`) and agent (`holix.agent.extensions`) entry points plus profile/global drop-in folders
- **`holix-sdk`** — stable public package for extension authors (`ExtensionBase`, `AgentExtensionBase`, capabilities, host/i18n/models bridges)
- **Gateway companions** — host extensions mount FastAPI routes and optional **sidecars** on `holix gateway start`
- **Messenger plugin APIs** — `register_telegram` / `register_max`: commands, handlers, message gates, access checks, callbacks
- **Agent self-extension** — tool `manage_agent_extensions` (list/create/disable/enable/reload/quarantine); skill `/holix-extensions`
- **Hot-reload** — local CLI/TUI sessions load new drop-in tools without full process restart
- **Self-extension policy** — create/reload allowed only in **local single-operator** mode; denied on multi-user Telegram/MAX hosts (`HOLIX_SELF_EXTENSIONS` override)
- **Kill-switches** — `agent_extensions_control.yaml`, `HOLIX_AGENT_EXTENSIONS_OFF`, `HOLIX_AGENT_EXTENSIONS_DISABLED`
- **Reference package** — `packages/holix-extension-demo` (tool, slash, LLM middleware)

#### SDD & agents
- **SDD task graph** — structured change/task execution model
- **Subagent runtime registry** — lifecycle tracking, binding slots, gateway-oriented orchestration
- **Layered architecture / DI providers** — cleaner runtime composition and action honesty paths

#### Studio (optional holix-studio extension)
- **MVP local serve** — IDE panel, Monaco editor, agent chat over WebSocket
- **Workspace tree** — create/upload/move/delete files and directories; CWD display
- **Agent chat** — streaming init, markdown preview, resizable/collapsible panels
- **Preview** — browser preview preference; FE/BE public origins and Vite HMR guidance for agents
- **Profile credentials** — Studio login material generated on profile create when applicable

#### Runtime & tools
- **Browser video** — WebM recording tools for agent sessions
- **Background processes** — `list_for_profile` on process registry; better Next.js/generic port detection from logs
- **Security** — remove terminal whitelist extras; share profile `PermissionManager` across parallel agents

#### Messengers
- **MAX** — Long Polling runs as OS subprocess under gateway supervisor (avoids in-process hang); explicit polling allowed in production
- **Billing auto-onboard** — when billing is enabled, skip admin approval queue for MAX (and consistent TG path)
- **Extension instance fix** — gateway `mount_gateway` uses the same host extension instances as `on_startup` (stateful billing/health)

#### Documentation (holix-docs site)
- Full **Extensions** guide (RU/EN): architecture, install, drop-ins, self-extension modes, Support Desk tutorial (no Studio/billing product docs on that page)
- Dedicated **holix-sdk** reference with module map and code samples
- Site nav + SEO for `extensions` and `holix-sdk`

### Fixed

- **MAX hang** — concurrent in-process agent creation under polling replaced by supervised subprocess
- **Empty billing health providers** — host extension remount no longer loses `_service` state
- **Webhook FastAPI 422** — nested `Request` import treated as query param; module-level import pattern documented
- **Windows** — path handling, terminal whitelist aliases (`ls`/`cp` style), CI-portable tests
- **Env bootstrap** — shell-lock behavior and `/v1/models` profile routing in tests
- **Agent** — skip unreadable directories when discovering `HOLIX.md`
- **Ports** — treat listening sockets as busy; Windows/Unix listener detection
- **Studio** — WebSocket delivery, auth-free static assets, file tree move/delete, spurious end-of-run errors, SaaS workspace ownership / browser preview preference
- **Ruff / CI** — lint cleanups, security extras in CI, subagent binding slot bug

### Changed

- **Version** — package `Holix` **1.0.0** (semver major: production/stable classifier; extension contracts documented as SDK API v1)
- **PyPI classifier** — `Development Status :: 5 - Production/Stable` (was Beta)
- **Messenger hosts** — force `self_extensions_enabled=False` for Telegram/MAX multi-user agents
- **Extension mount lifecycle** — CLI and gateway registration iterate `_loaded_extensions` after startup (same instances)

### Security

- Parallel agents on one profile share permission state consistently
- Terminal whitelist extras removable without full reset
- Multi-user bots cannot self-author extensions into shared agent state by default

### Upgrade notes (0.1.x → 1.0.0)

1. **Install:** `pip install -U Holix` or `pipx upgrade Holix` (or your pinned deploy image).
2. **Python:** still requires **≥ 3.12**.
3. **Extensions:** authors should depend on `holix-sdk>=0.1.0` and declare `requires_holix` appropriately; drop-ins under `~/.holix/profiles/<p>/extensions/` continue to work.
4. **Self-extension:** only local CLI/TUI; Telegram/MAX bots return `self_extensions_denied` on create/reload.
5. **MAX:** ensure gateway supervisor starts MAX as subprocess (default after this release); restart gateway after upgrade.
6. **Host webhooks:** import FastAPI `Request` at module level (not inside nested handlers) to avoid HTTP 422.
7. **Breaking expectations (behavioral, not silent renames):**
   - Multi-user messengers no longer allow agent-authored drop-ins.
   - Extension HTTP mounts must not assume a second discover cycle creates a fresh service instance for webhooks.
8. **Optional products** (billing, studio) remain separate packages; core 1.0.0 does not require them.

### Documentation

- `docs/en|ru/EXTENSIONS.md` — expanded author + operator guide
- holix-docs: `/docs/extensions`, `/docs/holix-sdk` (deployed site)

## 0.1.21 — 2026-07-06

### Added
- **Telegram sub-agent background delivery** — results are sent asynchronously so chat handlers are not blocked for minutes
- **Web-research dispatch** — `search_intent` / `web_research` modules and `web-researcher` bundled skill for explicit sub-agent research requests
- **`subagent_owner` pinning** — `/subagents` lists handles after spawns even when the main agent is re-initialized

### Fixed
- **Telegram sub-agent silence** — log send failures; deliver results on `delegate_to_subagent` completion
- **Agent init race** — serialize Telegram agent initialization with a per-chat lock

### Changed
- **Sub-agent delegation** — only on explicit user request (`/subagent-spawn`, delegate tool), not automatic web-search routing
- **Version** — package `Holix` 0.1.21

## 0.1.20 — 2026-06-26

### Fixed
- **Cron jobs never running** — scheduler no longer pre-registers wrapper tasks, so `run_cron_job` is not self-skipped with “already running”
- **Strict LLM providers (tool ordering)** — defer context notes during tool-call turns; repair orphan `tool` messages after context truncation (Groq/Mistral `role 'tool' after role 'user'`)

### Changed
- **Version** — package `Holix` 0.1.20

## 0.1.19 — 2026-06-25

### Fixed
- **Strict LLM providers (Groq, Mistral, LiteLLM)** — sanitize chat history before API calls: strip `agent_soul` metadata, fold extra `role:system` turns into user context notes (fixes [#41](https://github.com/javded-itres/Holix/issues/41))

### Changed
- **Version** — package `Holix` 0.1.19

## 0.1.18 — 2026-06-23

### Fixed
- **Empty model responses** — pass `max_tokens` (default `8192`, env `HOLIX_AGENT_MAX_TOKENS`) in ReAct steps so reasoning models (`coder`, `smart`) return visible answers
- **Telegram vision** — use `resolve_assistant_text` for reasoning-only vision completions

### Changed
- **Version** — package `Holix` 0.1.18

## 0.1.17 — 2026-06-21

### Added
- **Global cron scheduler** — one gateway tick loop runs due jobs across all Holix profiles; per-profile job storage and visibility unchanged
- **Cron profile index** — mtime-cached `jobs.json` discovery, periodic full scan, `HOLIX_CRON_MAX_CONCURRENT` run limit
- **Telegram image router** (optional) — classify image overviews and route to specialist vision models (`HOLIX_TELEGRAM_IMAGE_ROUTER_ENABLED`)

### Fixed
- **Cron not running for user profiles** — jobs created under `admin` (or any mapped profile) execute when gateway runs on `docs`
- **Telegram attachments** — store files under the named Holix profile, not shared `data_dir`
- **Telegram gateway startup** — start polling before per-user menu registration; skip eager `set_my_commands` on boot; typing during agent init
- **Telegram vision** — prefer vision-capable LiteLLM aliases (`vision-auto`, `gemini-flash`, `auto`) over text-only models

### Changed
- **Version** — package `Holix` 0.1.17
- **Cron worker** — standalone worker schedules all profiles by default (`--profile` kept for legacy single-profile mode)

### Documentation
- **Information architecture** — one canonical page per topic; merged multi-profile and launch-subagents docs into TELEGRAM, MAX, SUBAGENTS
- **INSTALLATION** (EN/RU) — unified Path A (uv/pipx) and Path B (Docker); QUICKSTART → START_HERE cheat sheet
- **USER_GUIDE** — learning path with links only (removed from site nav)
- **Site /docs** — regrouped sidebar (install, daily use, agents, integrations, reference); CLI moved to end
- **MCP, MODELS, MEMORY** (EN/RU) — dedicated canonical pages; CONFIGURATION links instead of duplicating
- **RU parity** — ARCHITECTURE and LOGS full translations; LICENSING_STRATEGY (RU) + EN stub
- **holix-docs** — nav/SEO for mcp, models, memory; client redirects (quickstart→start-here, merged stubs); marketing links to subagents

## 0.1.16 — 2026-06-18

### Added
- **Cron auto-create from chat** — recurring requests in natural language (RU/EN) in Telegram, MAX, and TUI automatically create gateway cron jobs; `schedule_cron` agent tool as fallback
- **Russian schedule parsing** — `каждый день в 10 утра`, `в 8 вечера`, `каждые 30 минут`, etc.
- **Unified `/stop`** — `cli/shared/agent_stop.py` cancels agent workers, run tasks, confirmations, plan reviews, and sub-agents (TUI, Telegram, MAX)
- **TUI process viewer** — modal to list/stop background processes; `/process` and `/process-stop` slash commands
- **Background process paths** — `core/runtime/background_paths.py`: cwd from `working_directory` → jail → workspace; venv in PATH, `PYTHONUNBUFFERED`
- **Port-aware cleanup** — `cleanup_before_start` stops only same-session processes or port conflicts (not all profile processes)

### Fixed
- **Plan mode** — sub-agent delegation and reasoning-only stalls; plan review flow improvements
- **Cron schedule parser** — `every day at 10 am` no longer misparsed as 5-field cron
- **Terminal safety** — Holix profile dirs and `.runtime-cache` blocked even when workspace jail is off
- **`/init` locale** — runs in profile UI language (`/lang ru` | `en`)
- **Background shell** — `bash -lc` instead of fragile `exec source …` for venv activation

### Changed
- **Version** — package `Holix` 0.1.16

### Documentation
- **CRON** (EN/RU) — dedicated page: auto-create from chat, schedule formats (RU/EN), `/cron`, `holix cron`, `schedule_cron`
- **SLASH_COMMANDS, CLI, TUI, USER_GUIDE, TELEGRAM, TERMINAL_SECURITY** (EN/RU) — `/stop`, `/process`, cron auto-create, Holix path blocking without jail
- **holix-docs** — version 0.1.16, `cron` nav slug, SEO, synced content

## 0.1.15 — 2026-06-15

### Added
- **Development plan report (Plan & Hybrid)** — before execution, the agent shows an 8-section BA-style approval document: summary, stages, priorities, dependencies, risks, manual actions, estimates, recommended stack; plus execution steps
- **Plan clarification step** — when the task is ambiguous (`needs_clarification`, `clarifying_questions`), the agent asks questions **before** plan approval; answers regenerate the plan; reply `продолжай с допущениями` / `proceed with assumptions` to skip
- **Project plan storage** — confirmed plans saved to `./.holix/plans/` (`.md` + `.json`); planner reads existing plans from this directory by default
- **Plan generation tuning** — `plan_generation_timeout` default 600s, `plan_generation_max_tokens` 12000; timeout retries increase time instead of cutting tokens; truncated JSON triggers retry
- **`holix launch`** — external coding CLIs in tmux (Linux/macOS): setup wizard, per-profile bindings, session management (`attach`, `send`, `chat`, `output`, `kill`)
- **Supported agents** — Claude Code, OpenCode, Grok Build, GigaCode, Aider; per-agent `holix launch <id>` and `holix launch <id> status`
- **Holix profile models in external CLIs** — Claude gateway/LiteLLM env; OpenCode via generated `opencode.json` + `OPENCODE_CONFIG` (`holix/<model>`); Grok Build via `config.toml` + `GROK_HOME` and positional initial task
- **Auto-install** in `holix launch setup` for curl/npm/uv installers (OpenCode, Grok Build, Claude, Aider); binary detection in `~/.opencode/bin`, `~/.grok/bin`, …
- **Interactive relay** — `holix launch chat` forwards text and terminal keys (arrows, Tab, Esc, digits 1–9) to tmux panes
- **Agent tool** — `external_cli` for launch/send/output/list_sessions (assigned sub-agents only)
- **Sub-agent CLI assignment** — `holix launch setup` field **Assign to sub-agent** (`agent_slot` in bindings); tool injected only for matching sub-agent types
- **TUI `/launch`** — modal to assign or unassign sub-agents per external CLI; `/launch list` in transcript
- **Sub-agent types** — profile `subagents/types.json`, TUI `/subagent-types` (prompt, skills, MCP, model, external CLI)
- **Docs** — [SUBAGENTS.md](en/SUBAGENTS.md) (EN/RU): sub-agent types, spawn, slash commands, limits, custom type wizard
- **Docs** — [LAUNCH.md](en/LAUNCH.md), [LAUNCH_SUBAGENTS.md](en/LAUNCH_SUBAGENTS.md) (EN/RU), CLI reference sections

### Changed
- **Versioning** — package version is fixed manually in `pyproject.toml` and `cli/__init__.py`; Hatch auto-bump on `uv build` removed
- **`holix tui`** — always launches the code-style TUI; legacy dashboard removed (`HOLIX_TUI_LEGACY` no longer supported)
- **`external_cli` access** — main agent no longer has the tool; launch/send/output require an enabled binding whose `agent_slot` matches the calling sub-agent type
- **Codex CLI and Codex App** — temporarily removed from `holix launch` registry
- **Plan directory** — `./.holix/plan/` renamed to `./.holix/plans/` (legacy `plan/` still listed when reading)
- **Sub-agent default mode** — `subagent_default_process_mode` default `async` (with process spawn fallback on macOS)

### Documentation
- **EXECUTION_MODES** (EN/RU) — clarification flow, development report, plan storage
- **CONFIGURATION** (EN/RU) — plan generation env vars, `.holix/plans/`

## 0.1.14 — 2026-06-14

### Added
- **MAX messenger integration** — multi-user bot parity with Telegram: per-profile `max.env`, allowlist, user map, admin CLI (`holix max map`, `max requests`, `max admin`), access requests, profile auth/seed, `holix_max` gateway API
- **MAX UX** — live presenter, separate final answer, approval short tokens, outbound file delivery, typing indicator, user removal helpers
- **Shared messenger layer** — `integrations/messenger/` for access requests, user profiles, final content normalization, user removal
- **Gateway companions** — MAX webhook reload on `gateway reload`, `gateway status` / `max status` summaries, doctor parity
- **Profile name validation** — path-injection guard for profile names and paths under `~/.holix/profiles`
- **Live UI i18n** — localized messenger progress labels per profile locale
- **LLM response helpers** — `core/llm/` utilities for extracting agent text from provider responses
- **Docs site decoupling** — remove bundled `web-docs/`; gateway worker sets `HOLIX_WEB_DOCS_DIR` when unset (external holix-docs repo)

### Fixed
- **Messenger final answers** — stream accumulated text when LLM returns placeholder final; prefer tool/subagent results over preamble
- **Gateway startup** — skip invalid profile names in runtime cache; auto-detect web-docs directory
- **Tests** — hub slash registry under profiles root, whitelist env via `HOLIX_HOME`, mock agent profile name coercion
- **CI** — ruff import fixes across MAX/Telegram modules

### Changed
- **Version** — package `Holix` 0.1.14 on PyPI

## 0.1.13 — 2026-06-13

### Added
- **Profile encryption at rest** — optional AES-256-GCM for profile `.env`, `SOUL.md`, `USER.md`, `telegram.env`, SQLite memory (`memory.db`, `ltm.db`, checkpoints), and Chroma vector store; Argon2id-wrapped DEK in profile metadata
- **`HOLIX_ENCRYPTION_MODE`** — policy `off` / `linux-production` / `on`; Linux production path auto-enables encryption on supported hosts; mode is OS-scoped, not gated only on `HOLIX_ENV`
- **Gateway profile unlock** — `HOLIX_UNLOCK_KEY` unlocks encrypted profiles in gateway/API; invalid key treated as locked for memory access
- **Gateway seal** — lock encrypted profiles after gateway stop; multi-profile API unlock flow (PR-6)
- **`holix profile crypto`** — enable/disable encryption, migrate unencrypted profiles, bulk workspace migration, `decrypt-workspace` for legacy encrypted agent files
- **Platform-managed quotas** — per-profile workspace size limits reconciled on create/profile ops
- **Runtime cache hardening** — stale gateway/runtime cache recovery; deploy scripts for dedicated `holix` system user (`deploy/scripts/setup-holix-runtime-user.sh`, gateway seal helper)
- **Profile deletion** — `holix profile delete` (`--yes`, `--skip-notify`); `DELETE /api/holix/profiles/{id}?notify=true`; optional Telegram notify to mapped users; protected profiles `default`, `docs`, `global`
- **Workspace path privacy** — jailed profile users see workspace-relative paths in tool output and agent replies; Telegram admin and gateway `admin` API keys still see absolute paths
- **Sub-agent orchestration** — `plan_and_execute` can run coordinated multi-agent waves; spawn results return reliably to the parent session
- **Gateway lifecycle** — `holix gateway reload` (config/companion refresh) vs `holix gateway restart` (full stop/start); docs companion port preserved across reload
- **Hermes API** — `GET /v1/models` lists configured LLM models from active profile; `/v1/runs/{id}` poll returns terminal `status` compatible with Hermes clients
- **Production admin profile** — when `HOLIX_ENV=production`, auto-create `admin` Holix profile and copy settings from `default` (config + env overrides) on gateway start, env change, and `--set-admin` approval
- **Telegram menu policy (isolated mode)** — per-user slash-command menu; non-admins do not see `/message` or `/init`; `/cron` and read-only `/mcp` show only the user’s own profile tasks/servers; `/status` panel hides Profile picker for non-admins
- **Telegram UX** — agent final answer posted as a separate message (live card shows progress only); approval/plan callback tokens hardened (short `callback_data`, idempotent double-tap, `/yes` fallback); no expiry on confirmation/plan-review waits
- **Encrypted env editing** — `holix profile env --edit` and `gateway configure` read/write encrypted profile `.env`; decrypt-aware dotenv loaders across CLI, API, and Telegram

### Security
- **Auth and IDOR** — close cross-profile access gaps in management API; stricter profile-scoped permissions; block risky shell chaining patterns in terminal tool policy
- **Production profile policy** — implicit `default` profile blocked when `HOLIX_ENV=production`; explicit named profiles required (`holix -p <name> …`)

### Fixed
- **Gateway startup** — defer agent warmup to background task so Telegram polling is not blocked for minutes; avoid duplicate cron/Telegram companions when supervisor manages the process; profile registry init moved off the event loop via `asyncio.to_thread`
- **Gateway Telegram on `uv tool install`** — require `uv tool install ".[telegram]"` (or `--with aiogram`); bot no longer silently skipped when token lives only in encrypted `telegram.env`
- **Telegram env loading** — empty `TELEGRAM_BOT_TOKEN` in shell/global no longer masks token from encrypted `telegram.env`; gateway loads `telegram.env` after unlock
- **Telegram user mapping fallback** — gateway host profile can read bindings from `default/telegram-users.json`
- **Workspace plaintext policy** — agent `workspace/` stays unencrypted (git-friendly); outbound Telegram attachments decrypt legacy encrypted workspace files once
- **Crypto edge cases** — read encrypted `telegram.env` without raw UTF-8 decode; `HOLIX_UNLOCK_KEY` invalid → memory locked; Linux-only production encryption enforcement
- **SQLite paths** — API keys DB and profile memory DBs resolve under `HOLIX_HOME` (fixes from 0.1.12 carry-over validated on multi-profile gateway)
- **CI portability** — encryption, runtime cache, path, and locale tests isolated from developer machine env

### Documentation
- **PROFILE_ENCRYPTION** (EN/RU) — dedicated site page: encrypted vs plaintext assets, OS policy table, unlock key, gateway/systemd, workspace migration
- **Path visibility** — PROFILES mermaid flow, gateway API table, Telegram/USER_GUIDE callouts, TROUBLESHOOTING FAQ (EN/RU)
- **Profile delete, encryption, Telegram deploy** — PROFILES, CLI, GATEWAY_API, TELEGRAM, DEPLOYMENT, CONFIGURATION, SECURITY (EN/RU); web-docs rebuilt
- **SEO** — `profile-encryption` slug in sitemap/nav; updated meta for profiles, configuration, security, deployment, telegram

### Changed
- **Confirmation timeouts** — `CONFIRMATION_TIMEOUT=0` and `PLAN_REVIEW_TIMEOUT=0` disable approval waits (Telegram `/yes` / `/no` and inline buttons)
- **Version** — package `Holix` 0.1.13 on PyPI

## 0.1.12 — 2026-06-12

### Added
- **Bootstrap web search** — optional search provider setup during `holix bootstrap` (`--skip-search`)
- **Telegram admin broadcast** — `/message all` and `/message PROFILE` with draft confirmation
- **Telegram inline access approval** — approve/reject buttons on admin notifications
- **curl installer** — locale-aware first-run bootstrap wizard
- **Yandex Webmaster** verification file `yandex_a50e5af9baf076d1.html` for holix-agent.ru

### Fixed
- **Gateway health check** — accept Hermes `{"status":"ok"}` on startup/reload (no false “not healthy”)
- **Gateway docs companion** — reload state before printing docs URL after `--with-docs`
- **Telegram profiles** — unlock approved users without interactive profile key; seed LLM settings from bot profile
- **Telegram isolation** — non-admins no longer see profile list; switch hidden profiles via `/profile name key`
- **Gateway SQLite paths** — API keys DB and profile memory DBs resolve under `HOLIX_HOME`
- **LTM SQLite** — prepare `ltm.db` and colocate paths with `memory.db`
- **Bootstrap on old CPUs** — pin `numpy<2.4` for Chromadb on x86 without AVX2
- **web-docs chat widget** — align DOM ids with `helix-chat-*` selectors

### Changed
- **Version** — package `Holix` 0.1.12 on PyPI

## 0.1.11 — 2026-06-11

### Changed
- **Rebrand Helix → Holix** — CLI command `holix`, PyPI package `Holix`, repo `javded-itres/Holix`
- Management API prefix `/api/holix/`; env vars `HOLIX_*`; data dir `~/.holix` (legacy `HELIX_HOME` supported)
- Project context file `.holix/HOLIX.md` (legacy `HELIX.md` still read)

### Added
- **Multi-profile gateway (v0.2)** — one uvicorn process, `ProfileAgentRegistry`, per-profile Telegram + cron companions
- **Hermes-compatible API** — `/v1/models`, `/v1/capabilities`, `/v1/responses`, `/v1/runs` (SSE), `/api/jobs`, `/api/sessions`; session header aliases `X-Holix-*` / `X-Hermes-*`
- **Holix Management API** — `/api/holix/` profiles, models, skills, MCP, config/env, global settings; profile key auth (`X-Holix-Profile-Key`)
- **Telegram admin API** — `/api/holix/profiles/{id}/telegram/*` (setup, requests approve/reject, admin, map, sync-menu)
- **`HOLIX_REQUIRE_AUTH=true`** by default — public without key: only `GET /health`, `GET /v1/health`
- **Profile identity** — `SOUL.md`, `USER.md`, `INIT.md` per profile; first-run onboarding with `save_agent_soul`, `save_user_profile`, `complete_agent_initialization`
- **SOUL injection** — pinned agent soul in every session and after context compression
- **Telegram admin** — single admin via `telegram requests approve --set-admin`; `telegram admin show|clear`
- **Telegram access flow** — admin notifications on `/start`; slash menu hidden until approve; `telegram sync-menu`

### Documentation
- **GATEWAY_API.md** (EN/RU) — **complete API reference** (~110 endpoints): auth, Swagger Authorize, Hermes, sessions, jobs, `/api/holix/`, admin, metrics, docs-chat; curl examples per section
- **GATEWAY.md** (EN/RU) — interactive `/docs`, API key bootstrap, metrics endpoints, bundled docs site
- **CLI.md**, **SECURITY.md**, **README** (EN/RU) — gateway API keys (`hx_` vs `hp_`), two-layer auth, docs-chat token
- **web-docs** — nav label "Complete API Reference" / "Полный справочник API", updated SEO for `gateway-api`
- **PROFILES**, **CONFIGURATION**, **USER_GUIDE**, **START_HERE**, **DOCTOR** (EN/RU) — agent identity files and onboarding
- **CHANGELOG** — unreleased features from `feature/telegram-profiles`

### Fixed
- **CI** — ruff, SOUL-related tests, Python 3.12 annotations, Linux port checks, Windows pytest/doctor encoding
- **`holix doctor --no-llm`** — skips live LLM endpoint probe (deterministic checks only)

## 0.1.8 — 2026-06-10

### Added
- **`holix telegram map`** — bind Telegram user id → Holix profile (`set`, `list`, `remove`, `bind`, `import`) for a shared bot
- Auto profile routing per Telegram chat from `telegram-users.json` / `HOLIX_TELEGRAM_USER_PROFILES`
- **TELEGRAM_MULTI_PROFILE** (EN/RU) — one bot vs multiple bots, isolation, mapping guide

### Documentation
- **CLI**, **CONFIGURATION**, **USER_GUIDE**, **TELEGRAM**, **PROFILES** (EN/RU) — `telegram map` and user→profile bindings
- **INSTALLATION** (EN/RU) — dedicated Windows section (PowerShell, data paths, typical workflow)
- **instruction.md** — quick reference at repo root

### Fixed
- **CI (ruff)** — auto-fix import/style across `core`, `cli`, `api`, `integrations`, `tests`; restore TUI re-exports and session rename handler
- **Telegram MCP remove picker** — stray profile-picker block removed from `_show_mcp_remove_picker`
- **Sub-agent tool guard** — pass `data_dir` into permission checks in subprocess
- **Tests** — isolated telegram vision settings; skill slug names in assignments test

## 0.1.7 — 2026-06-10

### Added
- **`holix profile whitelist`** — `add`, `list`, `enable` for per-profile terminal command whitelist
- **web-docs SEO** — per-page meta, `sitemap.xml`, `robots.txt`, clean `/docs/<slug>` URLs
- **Docs chat widget** — stable thinking indicator, auto-navigation to first doc link in reply
- **Yandex Webmaster** verification file at site root

### Documentation
- **TERMINAL_SECURITY** (EN/RU) — whitelist, dangerous patterns, confirmations, allowed/forbidden commands
- **EXECUTION_MODES** (EN/RU) — ReAct, Plan, Hybrid, Auto with prompt examples and plan approval flow
- **PROFILES**, **CLI**, **CONFIGURATION**, **SECURITY**, **DEPLOYMENT** (EN/RU) — whitelist CLI and site build/SEO

### Fixed
- **Docs sidebar** — `execution-modes` and `terminal-security` pages visible in navigation
- **Locale in LLM replies** — `/lang ru|en` forces all user-facing responses in the selected language (agent, plan steps, docs chat)

## 0.1.6 — 2026-06-09

### Documentation
- **Profiles & Isolation** (EN/RU) — per-profile `.env`, gateway, Telegram, workspace jail
- **Profile access keys** — optional protection for profile switching (`profile key`, `--protect`, `HOLIX_PROFILE_KEY`)
- **Telegram channel** [@helix_agent](https://t.me/helix_agent) linked in README and TELEGRAM guides
- **DEPLOYMENT** — per-profile gateway, systemd `holix-gateway@`, docs-server env vars
- **CONFIGURATION**, **CLI**, **GATEWAY**, **USER_GUIDE** updated for profiles and multi-gateway setup
- Donation link updated to Boosty

### Added
- **Per-profile isolation** — `.env`, gateway state/logs, Telegram bot, workspace jail per profile
- **Optional profile access keys** — off by default; opt-in via `profile create --protect` or `profile key init`
- **`holix profile`** — `env`, `jail`, `key status|init|rotate|disable`
- **`--no-verify-ssl`** on `holix models setup` and `holix models add` for self-signed/internal LLM endpoints
- Cross-session memory search tools (`search_session_memory`, `read_session_memory`)
- Telegram: send generated files to chat; paginated `/skills` picker
- Per-profile gateway deployment (`holix-gateway@.service`)

### Fixed
- Custom provider setup: `probe_provider is not defined`
- Gateway legacy state and orphan companion workers
- Context compression at 95% after tools and on session load
- Graph `max_steps` check before tool dispatch in plan mode
- Runtime data stored under profile dir instead of project CWD
- CLI hints omit `-p default` for active profile

## 0.1.5 — 2026-06-07

### Added
- **Yandex Metrika** on holix-agent.ru (counter 109712139, SPA page-view tracking)

### Security
- Path traversal fix for `GET /v1/plans/{plan_id}`
- Hide exception details in API/streaming unless `HOLIX_LOG_DEBUG`
- XSS hardening in web-docs SPA (slug validation, safe DOM rendering)
- API key hashing requires `HOLIX_API_KEY_PEPPER` (HMAC-SHA256 only)
- Strict URL hostname matching for provider presets and GitHub sources
- CI workflow: explicit `permissions: contents: read`

## 0.1.4 — 2026-06-07

### Added
- **web-docs** — marketing landing page (advantages, capabilities, use cases, Russian software emphasis)
- Separate **Documentation** tab with hub, sidebar navigation, and search

### Changed
- Site default language set to **Russian** (`ru`)
- Install guides and PyPI docs updated for `Holix`

## 0.1.3 — 2026-06-07

### Changed
- PyPI distribution renamed to **`Holix`**; Python **`>=3.12`**; heavy deps moved to extras (`browser`, `telegram`, `voice`, `tui-web`, `windows`, `all`)
- CI: Python 3.12/3.13/3.14 matrix, `build` job with `twine check` and wheel smoke install
- Publish workflow: build + publish jobs, tag `v*` trigger, Trusted Publishing (OIDC), smoke install before upload
- Documentation and web-docs: PyPI install as default path (`pipx install Holix`)

### Added
- **web-docs** — dark documentation site with search, EN/RU, mobile layout (`holix docs`)
- **Gateway docs companion** — optional `--with-docs` / `HOLIX_GATEWAY_WITH_DOCS`
- Auto-seed `~/.holix/.env` and `.env.example` on first `HOLIX_HOME` setup
- Hatch build hook for patch version bump on `uv build` (`HOLIX_NO_VERSION_BUMP=1` to disable)

### Security
- Shared permission manager, gateway auth hardening, SSRF checks, subagent API key via env, chat locking

### Fixed
- web-docs routing for in-page TOC anchors, home route (`#/`), mobile search and sidebar menu
