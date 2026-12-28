"""
Semantic Memory Store for Holix Long-term Memory.

Stores facts, concepts, and learned knowledge as key-value entries
with rich metadata. This is the "knowledge base" layer — structured
information the agent has discovered or been told.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any

import aiosqlite

from core.memory.vector import VectorMemoryStore
from core.sqlite_util import connect_aiosqlite

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class SemanticMemoryStore:
    """Manages semantic memory — facts and knowledge entries.

    Each fact has a unique key (for exact lookup) and is indexed
    in ChromaDB for semantic search. Facts can be updated (upsert)
    when new information supersedes old.
    """

    def __init__(self, db_path: str, vector_store: VectorMemoryStore):
        self._db_path = db_path
        self._vector_store = vector_store
        self._schema_ready = False

    async def ensure_schema(self) -> None:
        """Add validity and provenance columns, plus a history table.

        The live fact keeps ``UNIQUE(key, memory_type)``. A replaced value is
        copied into ``ltm_fact_history`` with ``valid_until`` set, so the old
        text stays available for a point-in-time lookup.
        """
        if self._schema_ready:
            return
        async with connect_aiosqlite(self._db_path) as db:
            cursor = await db.execute("PRAGMA table_info(ltm_entries)")
            names = {row[1] for row in await cursor.fetchall()}
            for column in ("valid_from", "valid_until", "conversation_id", "message_ref"):
                if column not in names:
                    await db.execute(f"ALTER TABLE ltm_entries ADD COLUMN {column} TEXT")
            await db.execute("""
                CREATE TABLE IF NOT EXISTS ltm_fact_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    memory_type TEXT NOT NULL,
                    key TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT,
                    conversation_id TEXT,
                    message_ref TEXT,
                    valid_from TEXT,
                    valid_until TEXT,
                    metadata TEXT,
                    closed_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.execute("""
                CREATE INDEX IF NOT EXISTS idx_ltm_fact_history_key
                ON ltm_fact_history(memory_type, key)
            """)
            await db.commit()
        self._schema_ready = True

    async def store_fact(
        self,
        key: str,
        content: str,
        source: str = "",
        metadata: dict[str, Any] | None = None,
        conversation_id: str = "",
        message_ref: str = "",
    ) -> int:
        """Store or update a semantic fact.

        Uses upsert semantics: if a fact with this key already exists,
        it is updated with the new content and metadata.

        Args:
            key: Unique identifier for the fact (e.g., "project_uses_fastapi").
            content: The fact content / value.
            source: Where this fact came from (conversation_id, 'user', etc.).
            metadata: Optional additional metadata.

        Returns:
            Row ID in ltm_entries table.
        """
        await self.ensure_schema()
        meta = dict(metadata or {})
        now = _now()
        conv = (conversation_id or str(meta.get("conversation_id") or "")).strip()
        ref = (message_ref or str(meta.get("message_ref") or "")).strip()
        meta["source"] = source
        meta["timestamp"] = now
        if conv:
            meta["conversation_id"] = conv
        if ref:
            meta["message_ref"] = ref
        meta["valid_from"] = now

        async with connect_aiosqlite(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT id, content, source, metadata, created_at, valid_from,
                          conversation_id, message_ref
                   FROM ltm_entries
                   WHERE memory_type = 'semantic' AND key = ?""",
                (key,),
            )
            existing = await cursor.fetchone()

            if existing and str(existing["content"] or "").strip() != content.strip():
                previous_meta: dict[str, Any] = {}
                if existing["metadata"]:
                    try:
                        previous_meta = json.loads(existing["metadata"])
                    except json.JSONDecodeError:
                        previous_meta = {}
                opened = str(existing["valid_from"] or "") or str(existing["created_at"] or "")
                await db.execute(
                    """INSERT INTO ltm_fact_history (
                           memory_type, key, content, source, conversation_id, message_ref,
                           valid_from, valid_until, metadata
                       ) VALUES ('semantic', ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        key,
                        existing["content"],
                        existing["source"] or "",
                        str(
                            existing["conversation_id"]
                            or previous_meta.get("conversation_id")
                            or ""
                        ),
                        str(existing["message_ref"] or previous_meta.get("message_ref") or ""),
                        opened,
                        now,
                        json.dumps(previous_meta),
                    ),
                )
                meta["valid_from"] = now
            elif existing:
                opened = str(existing["valid_from"] or "") or now
                meta["valid_from"] = opened
                if not conv:
                    conv = str(existing["conversation_id"] or "")
                if not ref:
                    ref = str(existing["message_ref"] or "")
                if conv:
                    meta["conversation_id"] = conv
                if ref:
                    meta["message_ref"] = ref

            if existing:
                await db.execute(
                    """UPDATE ltm_entries
                       SET content = ?, source = ?, metadata = ?, updated_at = CURRENT_TIMESTAMP,
                           valid_from = ?, valid_until = NULL,
                           conversation_id = ?, message_ref = ?
                       WHERE id = ?""",
                    (
                        content,
                        source,
                        json.dumps(meta),
                        meta["valid_from"],
                        conv,
                        ref,
                        existing["id"],
                    ),
                )
                entry_id = existing["id"]
            else:
                cursor = await db.execute(
                    """INSERT INTO ltm_entries (
                           memory_type, key, content, source, category, metadata,
                           valid_from, conversation_id, message_ref
                       ) VALUES ('semantic', ?, ?, ?, 'fact', ?, ?, ?, ?)""",
                    (key, content, source, json.dumps(meta), now, conv, ref),
                )
                entry_id = cursor.lastrowid

            await db.commit()

        # Upsert in vector store
        self._vector_store.upsert(
            collection_name="ltm_semantic",
            documents=[f"{key}: {content}"],  # Include key in document for better search
            ids=[f"semantic_{key}"],
            metadatas=[{"key": key, **meta}],
        )

        return entry_id

    async def search(
        self,
        query: str,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Semantic search across stored facts.

        Args:
            query: Search query.
            top_k: Number of results.

        Returns:
            List of matching facts with key, content, metadata, distance.
        """
        results = self._vector_store.query("ltm_semantic", [query], n_results=top_k)

        facts = []
        if results["documents"] and results["documents"][0]:
            for i, doc in enumerate(results["documents"][0]):
                meta = results["metadatas"][0][i] if results["metadatas"] else {}
                distance = results["distances"][0][i] if results.get("distances") else None
                facts.append(
                    {
                        "key": meta.get("key", ""),
                        "content": doc,
                        "metadata": meta,
                        "distance": distance,
                    }
                )

        return facts

    async def get_fact(self, key: str) -> dict[str, Any] | None:
        """Get a specific fact by its key.

        Args:
            key: Unique fact identifier.

        Returns:
            Fact dict with key, content, metadata, or None if not found.
        """
        await self.ensure_schema()
        async with connect_aiosqlite(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT id, key, content, source, metadata, created_at, updated_at,
                          valid_from, valid_until, conversation_id, message_ref
                   FROM ltm_entries
                   WHERE memory_type = 'semantic' AND key = ?""",
                (key,),
            )
            row = await cursor.fetchone()

            if not row:
                return None

            meta = {}
            if row["metadata"]:
                try:
                    meta = json.loads(row["metadata"])
                except json.JSONDecodeError:
                    pass

            return _fact_row(row, meta)

    async def get_all_facts(self) -> list[dict[str, Any]]:
        """Get all stored facts (for prompt injection).

        Returns:
            List of all fact dicts.
        """
        await self.ensure_schema()
        facts = []
        async with connect_aiosqlite(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT key, content, source, metadata, updated_at,
                          valid_from, valid_until, conversation_id, message_ref
                   FROM ltm_entries
                   WHERE memory_type = 'semantic'
                     AND (valid_until IS NULL OR valid_until = '')
                   ORDER BY updated_at DESC""",
            )
            rows = await cursor.fetchall()
            for row in rows:
                meta = {}
                if row["metadata"]:
                    try:
                        meta = json.loads(row["metadata"])
                    except json.JSONDecodeError:
                        pass
                facts.append(_fact_row(row, meta))

        return facts

    async def list_history(self, key: str) -> list[dict[str, Any]]:
        """Closed values of one fact, newest close first."""
        await self.ensure_schema()
        async with connect_aiosqlite(self._db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """SELECT key, content, source, conversation_id, message_ref,
                          valid_from, valid_until, metadata
                   FROM ltm_fact_history
                   WHERE memory_type = 'semantic' AND key = ?
                   ORDER BY valid_until DESC, id DESC""",
                (key,),
            )
            rows = await cursor.fetchall()
        history = []
        for row in rows:
            meta: dict[str, Any] = {}
            if row["metadata"]:
                try:
                    meta = json.loads(row["metadata"])
                except json.JSONDecodeError:
                    meta = {}
            history.append(_fact_row(row, meta))
        return history

    async def fact_as_of(self, key: str, at: str) -> dict[str, Any] | None:
        """Fact value that was valid at an ISO timestamp."""
        moment = (at or "").strip()
        if not moment:
            return None
        current = await self.get_fact(key)
        versions = list(await self.list_history(key))
        if current is not None:
            versions.append(current)
        covering = [row for row in versions if _covers(row, moment)]
        if not covering:
            return None
        covering.sort(key=lambda row: str(row.get("valid_from") or ""))
        return covering[-1]

    async def delete_fact(self, key: str) -> bool:
        """Delete a fact by its key.

        Args:
            key: Unique fact identifier.

        Returns:
            True if the fact was deleted.
        """
        await self.ensure_schema()
        async with connect_aiosqlite(self._db_path) as db:
            cursor = await db.execute(
                "DELETE FROM ltm_entries WHERE memory_type = 'semantic' AND key = ?",
                (key,),
            )
            await db.execute(
                "DELETE FROM ltm_fact_history WHERE memory_type = 'semantic' AND key = ?",
                (key,),
            )
            await db.commit()
            deleted = cursor.rowcount > 0

        if deleted:
            self._vector_store.delete(
                collection_name="ltm_semantic",
                ids=[f"semantic_{key}"],
            )

        return deleted


def _fact_row(row: Any, meta: dict[str, Any]) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"] if "id" in keys else None,
        "key": row["key"],
        "content": row["content"],
        "source": row["source"],
        "metadata": meta,
        "created_at": row["created_at"] if "created_at" in keys else "",
        "updated_at": row["updated_at"] if "updated_at" in keys else "",
        "valid_from": str(row["valid_from"] or meta.get("valid_from") or ""),
        "valid_until": str(row["valid_until"] or ""),
        "conversation_id": str(row["conversation_id"] or meta.get("conversation_id") or ""),
        "message_ref": str(row["message_ref"] or meta.get("message_ref") or ""),
    }


def _covers(row: dict[str, Any], at: str) -> bool:
    start = str(row.get("valid_from") or "")
    end = str(row.get("valid_until") or "")
    if start and at < start:
        return False
    if end and at >= end:
        return False
    return True
