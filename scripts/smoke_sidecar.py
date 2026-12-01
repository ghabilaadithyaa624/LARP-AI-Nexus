"""Verify that a frozen Nexus sidecar starts, authenticates, and shuts down cleanly."""
from __future__ import annotations

import argparse
import json
import os
import queue
import secrets
import subprocess
import tempfile
import threading
from pathlib import Path

import httpx


def smoke(binary: Path) -> None:
    token = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory(prefix="nexus-smoke-") as data_dir:
        process = subprocess.Popen(
            [str(binary.resolve())],
            stdout=subprocess.PIPE,
            stdin=subprocess.PIPE,
            text=True,
            env=os.environ
            | {
                "NEXUS_API_TOKEN": token,
                "NEXUS_DATA_DIR": data_dir,
                "NEXUS_PORT": "0",
                "NEXUS_PARENT_PID": str(os.getpid()),
                "NEXUS_SHUTDOWN_ON_EOF": "1",
                "NEXUS_ALLOW_MULTI_INSTANCE": "1",
            },
        )
        messages: queue.Queue[str] = queue.Queue()

        def read() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                if line.startswith("NEXUS_READY "):
                    messages.put(line)
                    return
            messages.put("")

        threading.Thread(target=read, daemon=True).start()
        try:
            ready = messages.get(timeout=45)
            assert ready, "Frozen sidecar exited before announcing NEXUS_READY."
            port = json.loads(ready.removeprefix("NEXUS_READY "))["port"]
            base = f"http://127.0.0.1:{port}"
            headers = {"Authorization": f"Bearer {token}"}
            with httpx.Client(trust_env=False, timeout=10.0) as http:
                assert http.get(f"{base}/api/health").status_code == 401
                health = http.get(f"{base}/api/health", headers=headers)
                assert health.status_code == 200
                body = health.json()
                assert body["status"] == "ready"
                assert body["database"] == "ready"
                overview = http.get(f"{base}/api/nexus/overview", headers=headers)
                assert overview.status_code == 200
            print("Frozen Nexus sidecar started, authenticated, and served overview.")
        finally:
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            try:
                assert process.wait(timeout=8) == 0, "Frozen sidecar failed to shut down cleanly."
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise AssertionError("Frozen sidecar did not shut down after stdin closed.") from None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    smoke(parser.parse_args().binary)
