"""Import the modules the standalone binary must contain.

Run from the compiled executable::

    holix --run-module cli.services.compiled_imports
"""

from __future__ import annotations

import importlib
import traceback

# Imported while the agent starts. ChromaDB pulls OpenTelemetry at import time.
# Nuitka's hard import of importlib.metadata looks up the backport package.
_REQUIRED = (
    "importlib_metadata",
    "zipp",
    "chromadb",
    "chromadb.api.rust",
    "chromadb_rust_bindings",
    "chromadb.telemetry.opentelemetry",
    "opentelemetry",
    "opentelemetry.sdk.trace",
    "opentelemetry.exporter.otlp.proto.grpc.trace_exporter",
    "opentelemetry.exporter.otlp.proto.http.trace_exporter",
    "langchain_core.outputs.chat_generation",
    "langgraph",
    "langsmith",
    "core.di.container",
    "core.monitoring.genai_otel",
)


def main(argv: list[str] | None = None) -> int:
    del argv
    failed = False
    for name in _REQUIRED:
        try:
            importlib.import_module(name)
        except Exception as exc:
            failed = True
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
            traceback.print_exc()
        else:
            print(f"ok {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
