"""Freeze the LARP AI NEXUS backend sidecar for the current Tauri target."""
from __future__ import annotations

import argparse
import os
import platform
import ssl
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(target: str, mode: str = "onefile", dist_dir: str | None = None) -> Path:
    supported = {
        ("Windows", "amd64"): "x86_64-pc-windows-msvc",
        ("Linux", "x86_64"): "x86_64-unknown-linux-gnu",
    }
    current = supported.get((platform.system(), platform.machine().lower()))
    if current != target:
        raise SystemExit(f"Build the {target} sidecar on a matching target host.")
    if mode not in {"onefile", "onedir"}:
        raise SystemExit(f"Unsupported PyInstaller mode: {mode}")

    binaries = (
        Path(dist_dir)
        if dist_dir
        else ROOT / "apps" / "desktop" / "src-tauri" / "binaries"
    )
    binaries.mkdir(parents=True, exist_ok=True)

    ssl_data = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
    extra_data = (
        ["--add-data", f"{ssl_data}{os.pathsep}."] if ssl_data.is_file() else []
    )
    mode_flag = "--onefile" if mode == "onefile" else "--onedir"
    name = f"larp-nexus-backend-{target}"

    with tempfile.TemporaryDirectory(prefix="nexus-sidecar-") as folder:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                mode_flag,
                "--noconfirm",
                "--name",
                name,
                "--paths",
                str(ROOT),
                "--distpath",
                str(binaries),
                "--workpath",
                folder,
                "--specpath",
                folder,
                "--collect-data",
                "certifi",
                "--collect-all",
                "pytest",
                "--collect-all",
                "tkinter",
                "--collect-submodules",
                "_pytest",
                "--collect-submodules",
                "pluggy",
                "--collect-submodules",
                "iniconfig",
                "--collect-submodules",
                "packaging",
                "--collect-submodules",
                "keyring.backends",
                "--collect-submodules",
                "uvicorn",
                "--collect-submodules",
                "fastapi",
                "--collect-submodules",
                "starlette",
                "--collect-submodules",
                "pydantic",
                "--collect-submodules",
                "httpx",
                "--collect-submodules",
                "psutil",
                "--collect-submodules",
                "yaml",
                "--collect-submodules",
                "backend",
                "--hidden-import",
                "tkinter",
                "--hidden-import",
                "tkinter.ttk",
                "--hidden-import",
                "tkinter.messagebox",
                "--hidden-import",
                "py_compile",
                "--hidden-import",
                "unittest",
                "--hidden-import",
                "runpy",
                "--hidden-import",
                "sqlite3",
                *extra_data,
                str(ROOT / "backend" / "serve.py"),
            ],
            cwd=ROOT,
            check=True,
        )

    suffix = ".exe" if "windows" in target else ""
    if mode == "onefile":
        return binaries / f"{name}{suffix}"
    return binaries / name / f"{name}{suffix}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target")
    parser.add_argument("--mode", choices=["onefile", "onedir"], default="onefile")
    parser.add_argument("--dist-dir", default=None)
    args = parser.parse_args()
    artifact = build(args.target, mode=args.mode, dist_dir=args.dist_dir)
    print(artifact)
