"""Start an isolated loopback-only Nexus backend and the Vite development shell."""
from __future__ import annotations

import json
import os
import queue
import secrets
import shutil
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEV_ORIGIN = "http://127.0.0.1:1421"


def read_ready(process: subprocess.Popen[str], messages: queue.Queue[dict[str, int] | None]) -> None:
    assert process.stdout is not None
    for line in process.stdout:
        if line.startswith("NEXUS_READY "):
            messages.put(json.loads(line.removeprefix("NEXUS_READY ")))
            return
    messages.put(None)


def main() -> int:
    node = shutil.which("node")
    vite = ROOT / "apps" / "desktop" / "node_modules" / "vite" / "bin" / "vite.js"
    if node is None or not vite.exists():
        raise SystemExit("Install Node.js and run npm --prefix apps/desktop ci.")

    token = secrets.token_urlsafe(32)
    env = os.environ | {
        "NEXUS_API_TOKEN": token,
        "NEXUS_DEV_ORIGIN": DEV_ORIGIN,
        "NEXUS_PORT": "0",
        "NEXUS_PARENT_PID": str(os.getpid()),
        "NEXUS_SHUTDOWN_ON_EOF": "1",
    }
    backend = subprocess.Popen(
        [sys.executable, "-m", "backend.serve"],
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stdin=subprocess.PIPE,
        text=True,
    )
    front: subprocess.Popen[bytes] | None = None
    try:
        messages: queue.Queue[dict[str, int] | None] = queue.Queue()
        threading.Thread(target=read_ready, args=(backend, messages), daemon=True).start()
        try:
            ready = messages.get(timeout=30)
        except queue.Empty:
            raise SystemExit("The local Nexus backend did not start in time.") from None
        if ready is None:
            raise SystemExit("The local Nexus backend exited during startup.")

        front = subprocess.Popen(
            [node, str(vite)],
            cwd=ROOT / "apps" / "desktop",
            env=os.environ
            | {
                "VITE_NEXUS_API_URL": f"http://127.0.0.1:{ready['port']}",
                "VITE_NEXUS_DEV_TOKEN": token,
            },
        )
        while front.poll() is None and backend.poll() is None:
            try:
                return front.wait(timeout=1)
            except subprocess.TimeoutExpired:
                continue
        return front.returncode if front.returncode is not None else 1
    except KeyboardInterrupt:
        return 0
    finally:
        if backend.stdin is not None:
            try:
                backend.stdin.close()
            except OSError:
                pass
        for process in (front, backend):
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    sys.exit(main())
