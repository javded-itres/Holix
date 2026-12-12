"""Open or delete one Chroma directory from a child process.

A broken collection segfaults the native client. The gateway probes each
collection here, in a separate interpreter, and drops only the ones that
crash. The parent never calls ``get_collection`` on those.
"""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    """``list PATH`` | ``open PATH NAME`` | ``delete PATH NAME``."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) not in {2, 3}:
        print(
            "usage: python -m core.memory.chroma_repair list|open|delete PATH [NAME]",
            file=sys.stderr,
        )
        return 2
    action, path = args[0], args[1]
    name = args[2] if len(args) == 3 else ""
    import chromadb
    from chromadb.config import Settings

    client = chromadb.PersistentClient(
        path=path,
        settings=Settings(anonymized_telemetry=False),
    )
    if action == "list":
        names = [collection.name for collection in client.list_collections()]
        sys.stdout.write("\n".join(names))
        return 0
    if not name:
        return 2
    if action == "open":
        client.get_collection(name)
        return 0
    if action == "delete":
        client.delete_collection(name)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
