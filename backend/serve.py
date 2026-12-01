"""Sidecar entrypoint and frozen sandbox Python dispatcher for LARP AI NEXUS."""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from typing import Any


def _coerce_system_exit(exc: SystemExit) -> int:
    if isinstance(exc.code, int):
        return exc.code
    return 0 if exc.code is None else 1


def resolve_frozen_sandbox_argv(
    argv: list[str], environ: dict[str, str] | None = None
) -> list[str] | None:
    """Return embedded-python argv when invoked with --nexus-sandbox-py or active sandbox child."""
    if len(argv) >= 2 and argv[1] == "--nexus-sandbox-py":
        return list(argv[2:])
    env_map = environ if environ is not None else os.environ
    if env_map.get("NEXUS_SANDBOX_PYTHON_ACTIVE") == "1" and len(argv) >= 2:
        first = str(argv[1])
        if first in {"-c", "-m"} or first.endswith(".py"):
            return list(argv[1:])
    return None


def _run_embedded_python(argv: list[str]) -> int:
    """Execute bundled Python modules or workspace scripts inside sandboxed mode."""
    prev_sandbox_env = os.environ.get("NEXUS_SANDBOX_PYTHON_ACTIVE")
    os.environ["NEXUS_SANDBOX_PYTHON_ACTIVE"] = "1"
    try:
        cwd = os.getcwd()
        if cwd not in sys.path:
            sys.path.insert(0, cwd)
        if not argv:
            return 2
        if argv[0] == "-c" and len(argv) >= 2:
            sys.argv = ["-c", *argv[2:]]
            try:
                exec(compile(argv[1], "<string>", "exec"), {"__name__": "__main__"})
            except SystemExit as exc:
                return _coerce_system_exit(exc)
            return 0
        if argv[0] == "-m" and len(argv) >= 2:
            mod = argv[1]
            rest = argv[2:]
            if mod == "pytest":
                import pytest

                return int(pytest.main(rest))
            if mod == "py_compile":
                import py_compile

                sys.argv = ["py_compile", *rest]
                try:
                    return int(py_compile.main() or 0)
                except SystemExit as exc:
                    return _coerce_system_exit(exc)
            if mod == "unittest":
                import unittest

                sys.argv = ["unittest", *rest]
                res = unittest.main(module=None, argv=sys.argv, exit=False)
                return 0 if res.result.wasSuccessful() else 1
            import runpy

            sys.argv = [mod, *rest]
            try:
                runpy.run_module(mod, run_name="__main__", alter_sys=True)
            except SystemExit as exc:
                return _coerce_system_exit(exc)
            return 0
        import runpy

        sys.argv = list(argv)
        try:
            runpy.run_path(argv[0], run_name="__main__")
        except SystemExit as exc:
            return _coerce_system_exit(exc)
        return 0
    finally:
        if prev_sandbox_env is None:
            os.environ.pop("NEXUS_SANDBOX_PYTHON_ACTIVE", None)
        else:
            os.environ["NEXUS_SANDBOX_PYTHON_ACTIVE"] = prev_sandbox_env


if __name__ == "__main__":
    _sandbox_argv = resolve_frozen_sandbox_argv(sys.argv)
    if _sandbox_argv is not None:
        raise SystemExit(_run_embedded_python(_sandbox_argv))

import psutil
import uvicorn

from backend.core.config import NexusConfig


class SidecarServer(uvicorn.Server):
    """Uvicorn server emitting the Tauri sidecar readiness handshake."""

    async def startup(self, sockets: list[Any] | None = None) -> None:
        await super().startup(sockets)
        if self.started and sockets:
            print(
                "NEXUS_READY " + json.dumps({"port": sockets[0].getsockname()[1]}),
                flush=True,
            )


def monitor_parent(server: uvicorn.Server, pid: int) -> None:
    try:
        parent = psutil.Process(pid)
        while parent.is_running():
            time.sleep(0.8)
    except psutil.NoSuchProcess:
        pass
    server.should_exit = True


def monitor_stdin(server: uvicorn.Server) -> None:
    if sys.stdin is None:
        return
    try:
        sys.stdin.buffer.read()
    except OSError:
        pass
    server.should_exit = True


def main() -> None:
    try:
        from backend.api.app import create_app

        config = NexusConfig.from_environment()
        app = create_app(config)
        port = int(os.environ.get("NEXUS_PORT", "0"))
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", port))
            listener.listen(128)
            server = SidecarServer(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    loop="asyncio",
                    http="h11",
                    ws="websockets-sansio",
                    ws_max_size=8192,
                    access_log=False,
                    log_level="warning",
                    timeout_graceful_shutdown=3,
                    proxy_headers=False,
                    server_header=False,
                )
            )
            parent_pid = int(os.environ.get("NEXUS_PARENT_PID", "0"))
            if parent_pid > 0:
                threading.Thread(
                    target=monitor_parent, args=(server, parent_pid), daemon=True
                ).start()
            if os.environ.get("NEXUS_SHUTDOWN_ON_EOF") == "1":
                threading.Thread(
                    target=monitor_stdin, args=(server,), daemon=True
                ).start()
            server.run(sockets=[listener])
            if not server.started:
                raise RuntimeError("Startup failed")
    except (ValueError, OSError, RuntimeError):
        print(
            "LARP AI NEXUS startup failed. Check NEXUS_DATA_DIR permissions and NEXUS_API_TOKEN configuration.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
