"""Process-wide Chroma PersistentClient singleton."""

from __future__ import annotations

from pathlib import Path

from core.di.runtime_config import HolixRuntimeConfig
from core.memory.chroma_client import (
    chroma_client_key,
    get_persistent_client,
    reset_persistent_clients,
)
from core.memory.facade import MemoryFacade


class _FakeClient:
    def __init__(self, path=None, settings=None, **_kwargs):
        self.path = path
        self.settings = settings

    def get_collection(self, name, embedding_function=None, **_kwargs):
        return {"name": name, "embedding_function": embedding_function}

    def create_collection(self, **_kwargs):
        raise AssertionError("must reuse existing collection")


def test_repair_drops_only_the_collection_that_crashes(tmp_path, monkeypatch) -> None:
    from core.memory.chroma_client import repair_poisoned_collections

    (tmp_path / "chroma.sqlite3").write_bytes(b"x")
    calls: list[tuple[str, str]] = []

    def _invoke(_directory: Path, action: str, name: str = "") -> tuple[int, str]:
        calls.append((action, name))
        if action == "list":
            return 0, "memory\nltm_semantic\n"
        if action == "open" and name == "memory":
            return -11, ""
        if action == "open":
            return 0, ""
        if action == "delete":
            return 0, ""
        return 1, ""

    monkeypatch.setattr("core.memory.chroma_client._repair_invoke", _invoke)
    monkeypatch.setattr("core.memory.chroma_client._foreign_holder_pids", lambda _directory: [])
    assert repair_poisoned_collections(tmp_path) == ["memory"]
    assert ("delete", "memory") in calls
    assert ("delete", "ltm_semantic") not in calls


def test_busy_directory_does_not_open_native_client(tmp_path, monkeypatch) -> None:
    created: list[str] = []

    def _factory(*, path, settings=None, **kwargs):
        created.append(path)
        return _FakeClient(path=path, settings=settings)

    monkeypatch.setattr("chromadb.PersistentClient", _factory)
    monkeypatch.setattr(
        "core.memory.chroma_client._foreign_holder_pids",
        lambda _directory: [4242],
    )
    reset_persistent_clients()
    from core.memory.chroma_client import ChromaDirectoryBusy

    try:
        get_persistent_client(tmp_path / "vec")
    except ChromaDirectoryBusy:
        pass
    else:
        raise AssertionError("expected ChromaDirectoryBusy")
    assert created == []
    reset_persistent_clients()


def test_open_vector_backend_falls_back_when_chroma_is_busy(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        "core.memory.chroma_client._foreign_holder_pids",
        lambda _directory: [4242],
    )
    reset_persistent_clients()
    from core.memory.memory_vector import InMemoryVectorBackend
    from core.memory.vector_backend import hash_embedder, open_vector_backend

    cfg = HolixRuntimeConfig.from_settings().with_overrides(
        vector_backend="chroma",
        vector_db_path=str(tmp_path / "vector_db"),
    )
    backend = open_vector_backend(cfg, embedder=hash_embedder(8))
    assert isinstance(backend, InMemoryVectorBackend)
    backend.get_collection("memory").add(
        documents=["stay up"],
        metadatas=[{"role": "user"}],
        ids=["m1"],
    )
    assert backend.get_collection("memory").count() == 1
    reset_persistent_clients()


def test_get_persistent_client_reuses_same_path(tmp_path, monkeypatch) -> None:
    created: list[str] = []

    def _factory(*, path, settings=None, **kwargs):
        created.append(path)
        return _FakeClient(path=path, settings=settings)

    monkeypatch.setattr("chromadb.PersistentClient", _factory)
    reset_persistent_clients()
    a = get_persistent_client(tmp_path / "vec")
    b = get_persistent_client(tmp_path / "vec")
    c = get_persistent_client(tmp_path / "other")
    assert a is b
    assert a is not c
    assert created == [
        chroma_client_key(tmp_path / "vec"),
        chroma_client_key(tmp_path / "other"),
    ]
    reset_persistent_clients()


def test_memory_facade_shares_vector_client(tmp_path, monkeypatch) -> None:
    created: list[str] = []

    def _factory(*, path, settings=None, **kwargs):
        created.append(path)
        return _FakeClient(path=path, settings=settings)

    monkeypatch.setattr("chromadb.PersistentClient", _factory)
    reset_persistent_clients()
    cfg = HolixRuntimeConfig.from_settings().with_overrides(
        memory_db_path=str(tmp_path / "mem.db"),
        vector_db_path=str(tmp_path / "vector_db"),
        ltm_db_path=str(tmp_path / "ltm.db"),
        memory_chroma_collection="test_memory",
        enable_long_term_memory=True,
    )
    facade = MemoryFacade(cfg)
    assert facade.conversations.chroma_client is facade._ltm._vector_store._chroma_client
    vec_key = chroma_client_key(tmp_path / "vector_db")
    assert created.count(vec_key) == 1
    reset_persistent_clients()


def test_second_facade_reuses_client(tmp_path, monkeypatch) -> None:
    created: list[str] = []

    def _factory(*, path, settings=None, **kwargs):
        created.append(path)
        return _FakeClient(path=path, settings=settings)

    monkeypatch.setattr("chromadb.PersistentClient", _factory)
    reset_persistent_clients()
    cfg = HolixRuntimeConfig.from_settings().with_overrides(
        memory_db_path=str(tmp_path / "mem.db"),
        vector_db_path=str(tmp_path / "vector_db"),
        ltm_db_path=str(tmp_path / "ltm.db"),
        memory_chroma_collection="test_memory",
        enable_long_term_memory=True,
    )
    first = MemoryFacade(cfg)
    second = MemoryFacade(cfg)
    assert first.conversations.chroma_client is second.conversations.chroma_client
    vec_key = chroma_client_key(Path(tmp_path / "vector_db"))
    assert created.count(vec_key) == 1
    reset_persistent_clients()
