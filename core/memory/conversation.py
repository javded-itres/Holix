"""Conversation message storage (SQLite + ChromaDB for semantic search)."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

import aiosqlite

from core.di.runtime_config import HolixRuntimeConfig
from core.memory.vector_backend import open_vector_backend, uses_on_disk_chroma
from core.paths import prepare_sqlite_db_file, prepare_vector_db_dir
from core.sqlite_util import connect_aiosqlite

logger = logging.getLogger(__name__)

# Roles embedded in Chroma for semantic search (tools stay in SQLite only).
_SEARCHABLE_ROLES = frozenset({"user", "assistant", "system"})
_MIN_INDEX_CHARS = 10
_SEARCH_OVERFETCH_FACTOR = 5
_SEARCH_OVERFETCH_MAX = 60
_GRAPH_ONLY_USER_PREFIXES = ("[Action honesty", "[Todo reminder]", "[Self-diagnose]")


def is_stored_honesty_nudge(role: str | None, content: Any) -> bool:
    """True for graph-only harness injects that must not poison session history."""
    if (role or "") != "user":
        return False
    text = content if isinstance(content, str) else str(content or "")
    return text.strip().startswith(_GRAPH_ONLY_USER_PREFIXES)


def _should_index_for_search(role: str) -> bool:
    return role in _SEARCHABLE_ROLES


def _filter_searchable_hits(
    memories: list[dict[str, Any]],
    *,
    top_k: int,
) -> list[dict[str, Any]]:
    """Drop tool-role vector hits (legacy index entries and noise)."""
    filtered: list[dict[str, Any]] = []
    for mem in memories:
        role = str((mem.get("metadata") or {}).get("role") or "")
        if role == "tool":
            continue
        filtered.append(mem)
        if len(filtered) >= top_k:
            break
    return filtered


class ConversationStore:
    """SQLite + vector storage for chat messages.

    Contract: ``get_conversation`` returns messages in chronological order (oldest first).
    ``search`` returns results ordered by relevance (cosine distance).
    """

    def __init__(self, config: HolixRuntimeConfig | None = None):
        cfg = config or HolixRuntimeConfig.from_settings()
        self.config = cfg
        self.db_path = prepare_sqlite_db_file(cfg.memory_db_path)
        if uses_on_disk_chroma(cfg):
            self.vector_db_path = prepare_vector_db_dir(cfg.vector_db_path)
        else:
            self.vector_db_path = cfg.vector_db_path
        self._backend = open_vector_backend(cfg)
        self.chroma_client = getattr(self._backend, "chroma_client", None)
        collection_name = cfg.memory_chroma_collection or "memory"
        self.collection = self._backend.get_collection(collection_name)

    async def initialize_db(self) -> None:
        async with connect_aiosqlite(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    metadata TEXT
                )
            """)
            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_conversation_id
                ON conversations(conversation_id)
            """)
            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_timestamp
                ON conversations(timestamp)
            """)
            await db.commit()

    async def save_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> int:
        # Hard cap tool payloads at the storage boundary (classic loop, graph, etc.)
        if is_stored_honesty_nudge(role, content):
            return 0

        if role == "tool" and isinstance(content, str):
            from core.memory.tool_content import truncate_tool_content_for_memory

            content = truncate_tool_content_for_memory(content)

        async with connect_aiosqlite(self.db_path) as db:
            cursor = await db.execute(
                """INSERT INTO conversations (conversation_id, role, content, metadata)
                   VALUES (?, ?, ?, ?)""",
                (conversation_id, role, content, json.dumps(metadata or {})),
            )
            message_id = cursor.lastrowid
            await db.commit()

        if content and len(content) > _MIN_INDEX_CHARS and _should_index_for_search(role):
            try:
                meta = {
                    "conversation_id": conversation_id,
                    "role": role,
                    "timestamp": datetime.now().isoformat(),
                    "message_id": str(message_id),
                }
                if metadata and isinstance(metadata, dict):
                    meta["type"] = metadata.get("type", "")
                    if metadata.get("tool_name"):
                        meta["tool_name"] = str(metadata["tool_name"])

                self.collection.add(
                    documents=[content],
                    metadatas=[meta],
                    ids=[f"{conversation_id}_{message_id}"],
                )
            except Exception as e:
                logger.warning("Failed to add to vector DB: %s", e)

        return message_id

    async def latest_user_message_id(self, conversation_id: str) -> int | None:
        """Newest stored user row in this conversation, if one exists."""
        async with connect_aiosqlite(self.db_path) as db:
            cursor = await db.execute(
                """SELECT id FROM conversations
                   WHERE conversation_id = ? AND role = 'user'
                   ORDER BY id DESC LIMIT 1""",
                (conversation_id,),
            )
            row = await cursor.fetchone()
        if not row or row[0] is None:
            return None
        return int(row[0])

    async def get_conversation(
        self,
        conversation_id: str,
        limit: int | None = 30,
    ) -> list[dict[str, Any]]:
        # ``limit is None`` is the whole session, first row to last.
        # A positive limit is the recent tail. Over-fetch so dropping
        # graph-only honesty injects still fills that tail.
        whole_session = limit is None
        if whole_session:
            query = """SELECT id, role, content, timestamp, metadata
                       FROM conversations
                       WHERE conversation_id = ?
                       ORDER BY id ASC"""
            params: tuple[Any, ...] = (conversation_id,)
        else:
            fetch_limit = min(max(int(limit), int(limit) * 2), 8_000)
            query = """SELECT id, role, content, timestamp, metadata
                       FROM (
                           SELECT id, role, content, timestamp, metadata
                           FROM conversations
                           WHERE conversation_id = ?
                           ORDER BY id DESC
                           LIMIT ?
                       ) AS recent
                       ORDER BY recent.id ASC"""
            params = (conversation_id, fetch_limit)
        async with connect_aiosqlite(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(query, params)
            rows = await cursor.fetchall()

            messages = []
            for row in rows:
                if is_stored_honesty_nudge(row["role"], row["content"]):
                    continue
                msg: dict[str, Any] = {
                    "role": row["role"],
                    "content": row["content"],
                    "_row_id": row["id"],
                    "_row_ts": row["timestamp"],
                }
                if row["metadata"]:
                    try:
                        parsed = json.loads(row["metadata"])
                        if parsed:
                            msg["metadata"] = parsed
                    except json.JSONDecodeError:
                        pass
                messages.append(msg)

            if not whole_session and limit is not None and len(messages) > limit:
                messages = messages[-limit:]

            # Cap legacy oversized tool rows so reloads do not blow the context window.
            from core.memory.tool_content import sanitize_messages_tool_content

            return sanitize_messages_tool_content(messages)

    async def search(
        self,
        query: str,
        top_k: int = 8,
        conversation_id: str | None = None,
    ) -> list[dict[str, Any]]:
        try:
            where_filter = {"conversation_id": conversation_id} if conversation_id else None
            fetch_k = min(
                max(top_k, top_k * _SEARCH_OVERFETCH_FACTOR),
                _SEARCH_OVERFETCH_MAX,
            )
            results = self.collection.query(
                query_texts=[query],
                n_results=fetch_k,
                where=where_filter,
            )

            memories = []
            if results["documents"] and results["documents"][0]:
                for i, doc in enumerate(results["documents"][0]):
                    metadata = results["metadatas"][0][i] if results["metadatas"] else {}
                    memories.append(
                        {
                            "content": doc,
                            "metadata": metadata,
                            "distance": results["distances"][0][i]
                            if results.get("distances")
                            else None,
                        }
                    )
            return _filter_searchable_hits(memories, top_k=top_k)
        except Exception as e:
            logger.warning("Error during semantic search: %s", e)
            return []

    async def replace_conversation_messages(
        self,
        conversation_id: str,
        new_messages: list[dict[str, Any]],
        *,
        from_row_id: int | None = None,
    ) -> int:
        """Replace stored rows with ``new_messages``.

        ``from_row_id`` keeps every row before that id. A turn that loaded only
        a tail must not delete the prefix it never read.
        """
        removed_ids: list[int] = []
        has_prefix = False
        inserted: list[tuple[int, str, str, dict[str, Any] | None]] = []
        async with connect_aiosqlite(self.db_path) as db:
            if from_row_id is None:
                await db.execute(
                    "DELETE FROM conversations WHERE conversation_id = ?",
                    (conversation_id,),
                )
            else:
                cursor = await db.execute(
                    "SELECT 1 FROM conversations WHERE conversation_id = ? AND id < ? LIMIT 1",
                    (conversation_id, int(from_row_id)),
                )
                has_prefix = await cursor.fetchone() is not None
                cursor = await db.execute(
                    "SELECT id FROM conversations WHERE conversation_id = ? AND id >= ?",
                    (conversation_id, int(from_row_id)),
                )
                removed_ids = [int(row[0]) for row in await cursor.fetchall()]
                await db.execute(
                    "DELETE FROM conversations WHERE conversation_id = ? AND id >= ?",
                    (conversation_id, int(from_row_id)),
                )
            from core.memory.tool_content import truncate_tool_content_for_memory

            for msg in new_messages:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if is_stored_honesty_nudge(role, content):
                    continue
                if role == "tool" and isinstance(content, str):
                    content = truncate_tool_content_for_memory(content)
                metadata = msg.get("metadata")
                if isinstance(metadata, dict):
                    metadata = {
                        key: value
                        for key, value in metadata.items()
                        if key not in {"_row_id", "_row_ts"}
                    }
                metadata_json = json.dumps(metadata) if metadata else None
                cursor = await db.execute(
                    """INSERT INTO conversations (conversation_id, role, content, metadata)
                       VALUES (?, ?, ?, ?)""",
                    (conversation_id, role, content, metadata_json),
                )
                inserted.append((int(cursor.lastrowid or 0), role, content, metadata))
            await db.commit()

        try:
            try:
                if from_row_id is None or not has_prefix:
                    self.collection.delete(where={"conversation_id": conversation_id})
                elif removed_ids:
                    self.collection.delete(
                        ids=[f"{conversation_id}_{row_id}" for row_id in removed_ids]
                    )
            except Exception:
                pass

            # A full rewrite can reuse 0..n. A suffix rewrite must use the new
            # sqlite ids so prefix vectors (cid_<row id>) are not overwritten.
            for index, (row_id, role, content, metadata) in enumerate(inserted):
                vector_id = row_id if from_row_id is not None and has_prefix else index
                if content and len(content) > _MIN_INDEX_CHARS and _should_index_for_search(role):
                    try:
                        m = {
                            "conversation_id": conversation_id,
                            "role": role,
                            "timestamp": datetime.now().isoformat(),
                            "message_id": str(vector_id),
                        }
                        if isinstance(metadata, dict):
                            m["type"] = metadata.get("type", "")
                            if metadata.get("tool_name"):
                                m["tool_name"] = str(metadata["tool_name"])
                        self.collection.add(
                            documents=[content],
                            metadatas=[m],
                            ids=[f"{conversation_id}_{vector_id}"],
                        )
                    except Exception:
                        pass
        except Exception:
            pass

        return len(new_messages)

    async def delete_conversation(self, conversation_id: str) -> bool:
        try:
            async with connect_aiosqlite(self.db_path) as db:
                await db.execute(
                    "DELETE FROM conversations WHERE conversation_id = ?",
                    (conversation_id,),
                )
                await db.commit()
            try:
                self.collection.delete(where={"conversation_id": conversation_id})
            except Exception:
                pass
            return True
        except Exception:
            return False

    async def list_recent_conversations(self, limit: int = 10) -> list[dict]:
        try:
            async with connect_aiosqlite(self.db_path) as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    """
                    SELECT
                        conversation_id,
                        MAX(timestamp) as last_timestamp,
                        COUNT(*) as message_count,
                        (SELECT role FROM conversations c2
                         WHERE c2.conversation_id = c.conversation_id
                         ORDER BY timestamp DESC LIMIT 1) as last_role
                    FROM conversations c
                    GROUP BY conversation_id
                    ORDER BY last_timestamp DESC
                    LIMIT ?
                    """,
                    (limit,),
                )
                rows = await cursor.fetchall()
                return [
                    {
                        "conversation_id": row["conversation_id"],
                        "last_timestamp": row["last_timestamp"],
                        "message_count": row["message_count"],
                        "last_role": row["last_role"] or "unknown",
                    }
                    for row in rows
                ]
        except Exception as e:
            logger.warning("Error listing conversations: %s", e)
            return []

    async def list_conversations_for_review(self, limit: int = 200) -> list[dict[str, Any]]:
        """Sessions the user can forget as a whole, newest first.

        Each row is one conversation: message count plus a short user or
        assistant preview. Forgetting it removes every message and the
        search vectors for that id.
        """
        cap = max(1, min(int(limit), 200))
        try:
            async with connect_aiosqlite(self.db_path) as db:
                db.row_factory = aiosqlite.Row
                cursor = await db.execute(
                    """
                    SELECT
                        conversation_id,
                        MAX(timestamp) AS last_timestamp,
                        COUNT(*) AS message_count
                    FROM conversations
                    GROUP BY conversation_id
                    ORDER BY last_timestamp DESC
                    LIMIT ?
                    """,
                    (cap,),
                )
                rows = await cursor.fetchall()
                listed: list[dict[str, Any]] = []
                for row in rows:
                    conversation_id = str(row["conversation_id"] or "")
                    preview_cursor = await db.execute(
                        """
                        SELECT content FROM conversations
                        WHERE conversation_id = ?
                          AND role IN ('user', 'assistant')
                          AND content != ''
                        ORDER BY timestamp DESC, id DESC
                        LIMIT 1
                        """,
                        (conversation_id,),
                    )
                    preview_row = await preview_cursor.fetchone()
                    preview = ""
                    if preview_row is not None:
                        preview = str(preview_row["content"] or "")
                    listed.append(
                        {
                            "conversation_id": conversation_id,
                            "last_timestamp": row["last_timestamp"],
                            "message_count": int(row["message_count"] or 0),
                            "preview": preview,
                        }
                    )
                return listed
        except Exception as e:
            logger.warning("Error listing conversations for review: %s", e)
            return []
