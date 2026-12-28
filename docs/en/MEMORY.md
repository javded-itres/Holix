# Memory

Holix stores conversation history and long-term knowledge per profile: **SQLite** for structured data and **ChromaDB** for semantic search.

Data path: `~/.holix/profiles/<name>/data/memory/` (encrypted when [profile encryption](PROFILE_ENCRYPTION.md) is enabled).

---

## What is stored

| Layer | Role |
|-------|------|
| Conversation | Messages per `conversation_id` (TUI session, Telegram chat, `cron-<id>`, API) |
| Episodic / strategic | Summaries and extracted facts from successful runs |
| Reflexion episodes | Quality critiques / retries (`metadata.type=reflexion` or `self_refinement`) |
| Semantic (Chroma) | Embeddings for `/memory` and `holix memory search` |
| Skills index | Chroma index for `holix skills search` (related, not chat memory) |
| LangGraph checkpoints | Technical graph-state snapshots in `checkpoints.db` (not chat/LTM knowledge) |

The agent retrieves relevant past context automatically during runs; you can also search explicitly.

`remember_fact` stores the current value of a keyed fact and records the conversation and user message it came from. Replacing the text closes the previous value (`valid_from` / `valid_until`) instead of erasing it. `action=history` lists closed values. `action=as_of` returns the value that was valid at an ISO time. Forgetting the fact deletes the current row and that history.

`core_memory` is a separate block, at most 2048 characters, loaded in full on every turn. `action=propose` writes it only after the user accepts. Long-term search still returns older facts.

While the cron scheduler is running, Holix scans semantic and strategic facts about once a day. Duplicates and contradictions are written to `data/memory/review_queue.json`. The next `review_memory` pass shows that draft. The scan does not delete anything.

To correct what the agent remembers, ask it to review memory. `review_memory` lists keyed facts, episode summaries of past sessions, and whole conversations. It marks duplicates, contradictions, and temporary notes, and the agent adds its own judgment. The question quotes the stored text, the time, and what deletion removes — not only "episode" or "session". Rows you do not select stay. A rewrite of a keyed fact is applied only if you accept it. If you already name the cut, for example "keep only the last 7 days and delete the rest", the agent deletes that set itself and does not ask again. That age cut leaves the current session. Forgetting a session deletes that transcript in SQLite, its search vectors, and the episode summaries of that session. Forgetting one episode deletes that summary and its vector; the transcript stays. Individual messages are not listed. One page shows the newest rows; ask again for the rest. `/forget` still clears only the current session. Forgetting a profile mirror such as `user_display_name` does not edit `USER.md`; a later profile sync can restore that mirror.

### Reflexion and LTM

When **self-refinement** is enabled (default), each evaluate/retry cycle may store:

- **Episodic** — quality score, improvement areas, accept vs retry
- **Strategic** (on retry) — short “when quality is low on X, apply …” tips

See [EXECUTION_MODES.md](EXECUTION_MODES.md#reflexion-self-critique).

### LangGraph `checkpoints.db` size guard

Each graph run may append state to `data/memory/checkpoints.db`. This file is **not** conversation or LTM memory; it only stores LangGraph thread state. Overlapping runs in the same process share one SQLite connection. Sub-agent graphs use in-memory checkpoints so they do not contend with the parent.

When the on-disk bundle (`checkpoints.db` + WAL/SHM) exceeds a limit, Holix **deletes it and recreates an empty DB** on the next graph open. Defaults:

| Setting | Env | Default |
|---------|-----|---------|
| Auto prune | `HOLIX_CHECKPOINT_AUTO_PRUNE` | `true` |
| Max size (MiB) | `HOLIX_CHECKPOINT_MAX_MB` | `200` |

Set `HOLIX_CHECKPOINT_MAX_MB=0` to disable size-based reset. Example in profile `.env`:

```bash
HOLIX_CHECKPOINT_MAX_MB=200
HOLIX_CHECKPOINT_AUTO_PRUNE=true
```

Manual wipe (agent idle): `rm -f ~/.holix/profiles/<name>/data/memory/checkpoints.db*`. Full profile data wipe: `holix clear`.

---

## pgvector {#pgvector}

Default semantic store is **on-disk Chroma**. Two clients on the same Chroma directory crash the process (`chromadb_rust_bindings`); Holix keeps **one PersistentClient per path** (conversation memory, LTM, and in-process sub-agents share it).

For a shared SQL store (Studio / several processes):

```bash
pip install 'Holix[pgvector]'
export HOLIX_VECTOR_BACKEND=pgvector
export HOLIX_VECTOR_DSN='postgresql://user:pass@host/db'   # or STUDIO_DATABASE_URL
```

Table `holix_vectors`, MiniLM 384-d. Sub-agents use the same DSN instead of a temp Chroma dir. Omit `HOLIX_VECTOR_BACKEND` to stay on Chroma.

Production messengers (systemd on the VDS) install PostgreSQL + `postgresql-XX-pgvector` during deploy and set these in the profile `.env`. `CREATE EXTENSION vector` runs as the `postgres` superuser; the Holix role only needs table privileges. Conversation SQLite is unchanged; existing on-disk Chroma is not migrated.

---

## Search in chat

```text
/memory deployment nginx config
/memory-clear
```

Slash reference: [SLASH_COMMANDS.md](SLASH_COMMANDS.md).

---

## CLI

```bash
holix memory search "how we configured LiteLLM"
```

No separate “clear all memory” CLI — use `holix clear` to wipe profile `data/` (destructive; see [CLI.md](CLI.md#holix-clear)).

---

## Compression

When the context window fills, use `/compress` in TUI/Telegram/chat-command to summarize older turns in the DB.

Plan/Hybrid modes may also trigger summarization during long runs — [EXECUTION_MODES.md](EXECUTION_MODES.md).

---

## Per-interface behavior

| Interface | Conversation id |
|-----------|-------------------|
| TUI | Session id (switch with `/switch`) |
| Telegram / MAX | Per chat + profile binding |
| `holix run -c` | Your `--conversation-id` |
| Cron (log) | `cron-<job-id>` (hidden in Telegram / MAX session lists) |
| Cron → Telegram / MAX | Active chat session |
| Cron → Studio | New session `studio_cron-…` |
| API gateway | Client-supplied or server-generated session |

---

## Encryption

With `holix profile crypto enable`, memory SQLite and Chroma stores are encrypted at rest. Gateway needs `HOLIX_UNLOCK_KEY` to read them — [PROFILE_ENCRYPTION.md](PROFILE_ENCRYPTION.md).

---

## Troubleshooting

| Symptom | Action |
|---------|--------|
| `/memory` returns nothing | Run a few tasks first; check correct profile (`holix status`) |
| Search quality poor | Ensure embedding model/provider is configured; check `holix doctor` |
| Locked memory on gateway | Set `HOLIX_UNLOCK_KEY`; `holix profile crypto status` |

---

## See also

- [ARCHITECTURE.md](ARCHITECTURE.md) — `core/memory/`
- [PROFILES.md](PROFILES.md) — isolation per profile
- [CLI.md](CLI.md#holix-memory)
