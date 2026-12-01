"""Windows execution sandbox: Win32 Restricted Token + Job Object containment, path jail, and env scrubbing."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import uuid

PROTECTED_DIR_MARKERS = (
    "claude-obsidian",
    "larp-ai-os",
    "larp ai os",
    "larp ai corporation",
    "\\windows",
    "\\program files",
    "\\appdata\\roaming\\obsidian",
)


class PolicyDeniedError(Exception):
    """Raised when an operation violates sandbox path, isolation, or security policy."""


@dataclass(frozen=True)
class SandboxResult:
    """Outcome of a sandboxed Python or subprocess execution."""

    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    isolation_mode: str


def is_reparse_point(path: Path) -> bool:
    """Return True if path is a symlink, Windows junction, or NTFS reparse point."""
    try:
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        return bool(attrs & reparse_flag) or path.is_symlink()
    except OSError:
        return False


def sandbox_python_command(*args: str) -> list[str]:
    """Resolve Python CLI invocation cleanly for both dev venv and frozen PyInstaller sidecar."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--nexus-sandbox-py", *[str(a) for a in args]]
    return [sys.executable, *[str(a) for a in args]]


def _git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEI"))}
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GCM_INTERACTIVE": "never",
            "GIT_OPTIONAL_LOCKS": "0",
            "LC_ALL": "C",
        }
    )
    return env


def kill_process_tree(proc: subprocess.Popen[str]) -> None:
    """Forcefully terminate a child process and its descendant tree."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            proc.kill()
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=3)
    except (OSError, subprocess.SubprocessError):
        pass


def _run_git(git_exe: str, args: list[str], cwd: Path, timeout: float = 8.0) -> tuple[bool, str]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen(
            [git_exe, *args],
            cwd=cwd,
            env=_git_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            creationflags=flags,
        )
    except OSError as exc:
        return False, str(exc)
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode == 0, (out + "\n" + err).strip()
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        return False, f"git {' '.join(args)} timed out after {timeout}s"


def _assert_not_protected_dir(path: Path) -> None:
    lowered = str(path.resolve()).casefold()
    for marker in PROTECTED_DIR_MARKERS:
        if marker in lowered:
            raise PolicyDeniedError(f"Workspace path {path} overlaps protected directory marker '{marker}'.")


def ensure_isolated_workspace(
    data_dir: Path,
    slug: str,
    custom_path: str | None = None,
    *,
    initialize_git: bool = True,
) -> Path:
    """Create or validate an isolated workspace directory inside Nexus ``data_dir / 'workspaces'``."""
    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", (slug or "").strip().lower()).strip("-")
    if not safe_slug:
        safe_slug = f"ws-{uuid.uuid4().hex[:8]}"

    if custom_path:
        candidate = Path(custom_path).expanduser().resolve()
    else:
        candidate = (Path(data_dir).expanduser().resolve() / "workspaces" / safe_slug).resolve()

    _assert_not_protected_dir(candidate)
    candidate.mkdir(parents=True, exist_ok=True)
    if is_reparse_point(candidate):
        raise PolicyDeniedError(f"Workspace root cannot be a symlink or reparse point: {candidate}")

    gitignore = candidate / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(
            "__pycache__/\n.pytest_cache/\n*.pyc\n.nexus_tmp/\n.nexus_backups/\n*.sqlite3\n*.db\n",
            encoding="utf-8",
        )
    if initialize_git and not (candidate / ".git").exists():
        git_exe = shutil.which("git")
        if git_exe:
            ok, _ = _run_git(git_exe, ["init", "-b", "main"], cwd=candidate, timeout=8.0)
            if ok:
                _run_git(git_exe, ["config", "user.name", "LARP Nexus"], cwd=candidate, timeout=5.0)
                _run_git(git_exe, ["config", "user.email", "nexus@local.invalid"], cwd=candidate, timeout=5.0)
                _run_git(git_exe, ["add", ".gitignore"], cwd=candidate, timeout=5.0)
                _run_git(git_exe, ["commit", "-m", "Initialize isolated Nexus workspace"], cwd=candidate, timeout=8.0)
    return candidate


def resolve_jailed_path(workspace_root: Path, rel_path: str) -> Path:
    """Resolve ``rel_path`` strictly inside ``workspace_root``, denying traversal, drive/UNC, .git/.env, and symlinks."""
    raw = (rel_path or "").strip()
    if not raw or "\x00" in raw:
        raise PolicyDeniedError(f"Empty or null-byte path denied: {rel_path!r}")
    if raw.startswith(("\\\\", "//", "/", "\\")):
        raise PolicyDeniedError(f"Absolute or UNC path denied: {rel_path}")
    clean = raw.replace("\\", "/")
    if ":" in clean:
        raise PolicyDeniedError(f"Drive-qualified path denied: {rel_path}")

    parts = [part for part in PurePosixPath(clean).parts if part not in ("", ".")]
    if not parts:
        raise PolicyDeniedError(f"Invalid empty relative path: {rel_path}")
    for part in parts:
        cf = part.casefold()
        if part == ".." or cf == ".git" or cf == ".env" or cf.startswith(".env."):
            raise PolicyDeniedError(f"Forbidden path segment '{part}' denied: {rel_path}")

    root = Path(workspace_root).resolve()
    _assert_not_protected_dir(root)
    if root.exists() and is_reparse_point(root):
        raise PolicyDeniedError(f"Workspace root is a symlink/junction: {root}")

    target = (root / PurePosixPath(*parts)).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise PolicyDeniedError(f"Path traversal outside workspace denied: {rel_path}") from None

    cursor = target
    while cursor != root:
        if cursor.exists() and is_reparse_point(cursor):
            raise PolicyDeniedError(f"Symlink/reparse point inside workspace path denied: {cursor}")
        if cursor.parent == cursor:
            break
        cursor = cursor.parent
    return target


def scrubbed_env(workspace_root: Path) -> dict[str, str]:
    """Build a minimal environment stripping API keys, cloud tokens, and host credentials."""
    keep_keys = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "PROCESSOR_ARCHITECTURE")
    env = {k: os.environ[k] for k in keep_keys if k in os.environ}
    root = Path(workspace_root).resolve()
    tmp_dir = root / ".nexus_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    env["TEMP"] = str(tmp_dir)
    env["TMP"] = str(tmp_dir)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(root)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["LC_ALL"] = "C"
    return env


def _build_env_block(env: dict[str, str]) -> bytes:
    pairs = sorted((str(k), str(v)) for k, v in env.items())
    joined = "\0".join(f"{k}={v}" for k, v in pairs) + "\0\0"
    return joined.encode("utf-16-le")


def _run_win32_restricted_job(
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    timeout_seconds: float,
    max_memory_mb: int = 768,
    max_processes: int = 16,
) -> SandboxResult | None:
    """Launch ``argv`` under Win32 ``CreateRestrictedToken`` + ``KILL_ON_JOB_CLOSE`` Job Object."""
    if os.name != "nt":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)

    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.AssignProcessToJobObject.restype = wintypes.BOOL
    k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateJobObject.restype = wintypes.BOOL
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.ResumeThread.argtypes = [wintypes.HANDLE]
    k32.ResumeThread.restype = wintypes.DWORD
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.CreateRestrictedToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    adv.CreateRestrictedToken.restype = wintypes.BOOL

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            (n, ctypes.c_uint64)
            for n in (
                "ReadOperationCount",
                "WriteOperationCount",
                "OtherOperationCount",
                "ReadTransferCount",
                "WriteTransferCount",
                "OtherTransferCount",
            )
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class JOBOBJECT_BASIC_UI_RESTRICTIONS(ctypes.Structure):
        _fields_ = [("UIRestrictionsClass", wintypes.DWORD)]

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    adv.CreateProcessAsUserW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.POINTER(STARTUPINFOW),
        ctypes.POINTER(PROCESS_INFORMATION),
    ]
    adv.CreateProcessAsUserW.restype = wintypes.BOOL

    TOKEN_QUERY = 0x0008
    TOKEN_DUPLICATE = 0x0002
    TOKEN_ASSIGN_PRIMARY = 0x0001
    DISABLE_MAX_PRIVILEGE = 0x1

    proc_tok = wintypes.HANDLE()
    if not adv.OpenProcessToken(
        k32.GetCurrentProcess(),
        TOKEN_QUERY | TOKEN_DUPLICATE | TOKEN_ASSIGN_PRIMARY,
        ctypes.byref(proc_tok),
    ):
        return None

    rest_tok = wintypes.HANDLE()
    job = wintypes.HANDLE()
    out_r = out_w = err_r = err_w = devnull_fd = -1
    proc_handle = None
    thread_handle = None
    try:
        if not adv.CreateRestrictedToken(
            proc_tok, DISABLE_MAX_PRIVILEGE, 0, None, 0, None, 0, None, ctypes.byref(rest_tok)
        ):
            return None

        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None

        ext = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        ext.BasicLimitInformation.LimitFlags = (
            0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | 0x00000008  # JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | 0x00000200  # JOB_OBJECT_LIMIT_JOB_MEMORY
        )
        ext.BasicLimitInformation.ActiveProcessLimit = max_processes
        ext.JobMemoryLimit = int(max_memory_mb) * 1024 * 1024
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(ext), ctypes.sizeof(ext)):
            return None

        ui = JOBOBJECT_BASIC_UI_RESTRICTIONS()
        ui.UIRestrictionsClass = 0x0002 | 0x0004 | 0x0020 | 0x0040 | 0x0080
        k32.SetInformationJobObject(job, 4, ctypes.byref(ui), ctypes.sizeof(ui))

        out_r, out_w = os.pipe()
        err_r, err_w = os.pipe()
        devnull_fd = os.open(os.devnull, os.O_RDONLY)
        import msvcrt

        h_out_w = msvcrt.get_osfhandle(out_w)
        h_err_w = msvcrt.get_osfhandle(err_w)
        h_in = msvcrt.get_osfhandle(devnull_fd)
        os.set_inheritable(out_w, True)
        os.set_inheritable(err_w, True)
        os.set_inheritable(devnull_fd, True)

        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(STARTUPINFOW)
        si.dwFlags = 0x00000100 | 0x00000001  # STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        si.hStdInput = wintypes.HANDLE(h_in)
        si.hStdOutput = wintypes.HANDLE(h_out_w)
        si.hStdError = wintypes.HANDLE(h_err_w)

        pi = PROCESS_INFORMATION()
        cmdline = subprocess.list2cmdline(argv)
        cmd_buf = ctypes.create_unicode_buffer(cmdline)
        env_block = ctypes.create_string_buffer(_build_env_block(env))
        creation_flags = 0x08000000 | 0x00000004 | 0x00000400  # NO_WINDOW | SUSPENDED | UNICODE_ENV

        start = time.monotonic()
        ok = adv.CreateProcessAsUserW(
            rest_tok,
            None,
            cmd_buf,
            None,
            None,
            True,
            creation_flags,
            env_block,
            str(cwd),
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        os.close(out_w)
        os.close(err_w)
        os.close(devnull_fd)
        out_w = err_w = devnull_fd = -1

        if not ok:
            return None

        proc_handle = pi.hProcess
        thread_handle = pi.hThread
        if not k32.AssignProcessToJobObject(job, proc_handle):
            k32.TerminateProcess(proc_handle, 1)
            return None
        k32.ResumeThread(thread_handle)

        out_chunks: list[bytes] = []
        err_chunks: list[bytes] = []

        def _drain(fd: int, sink: list[bytes]) -> None:
            try:
                with os.fdopen(fd, "rb", closefd=True) as fh:
                    while True:
                        chunk = fh.read(8192)
                        if not chunk:
                            break
                        sink.append(chunk)
            except OSError:
                pass

        t_out = threading.Thread(target=_drain, args=(out_r, out_chunks), daemon=True)
        t_err = threading.Thread(target=_drain, args=(err_r, err_chunks), daemon=True)
        out_r = err_r = -1
        t_out.start()
        t_err.start()

        wait_ms = max(50, int(timeout_seconds * 1000))
        wait_res = k32.WaitForSingleObject(proc_handle, wait_ms)
        timed_out = wait_res == 0x00000102  # WAIT_TIMEOUT
        if timed_out:
            k32.TerminateJobObject(job, 1)
            k32.WaitForSingleObject(proc_handle, 2000)

        t_out.join(timeout=2.0)
        t_err.join(timeout=2.0)
        dur = int((time.monotonic() - start) * 1000)

        exit_code_dword = wintypes.DWORD(0xFFFFFFFF)
        k32.GetExitCodeProcess(proc_handle, ctypes.byref(exit_code_dword))
        exit_code = -1 if timed_out else int(ctypes.c_int32(exit_code_dword.value).value)

        return SandboxResult(
            exit_code=exit_code,
            stdout=b"".join(out_chunks).decode("utf-8", errors="replace"),
            stderr=b"".join(err_chunks).decode("utf-8", errors="replace"),
            timed_out=timed_out,
            duration_ms=dur,
            isolation_mode="win32_restricted_token+job_object",
        )
    except OSError:
        return None
    finally:
        for fd in (out_r, out_w, err_r, err_w, devnull_fd):
            if fd != -1:
                try:
                    os.close(fd)
                except OSError:
                    pass
        if thread_handle:
            k32.CloseHandle(thread_handle)
        if proc_handle:
            k32.CloseHandle(proc_handle)
        if job:
            k32.CloseHandle(job)
        if rest_tok:
            k32.CloseHandle(rest_tok)
        if proc_tok:
            k32.CloseHandle(proc_tok)


def run_sandboxed_python(
    workspace_root: Path,
    argv: list[str] | tuple[str, ...],
    timeout: float = 20.0,
    mem_mb: int = 768,
    *,
    use_restricted_token: bool = True,
) -> SandboxResult:
    """Execute Python arguments inside an isolated workspace under Win32 restricted token + Job Object."""
    root = Path(workspace_root).resolve()
    _assert_not_protected_dir(root)
    if not root.exists() or not root.is_dir():
        raise PolicyDeniedError(f"Sandbox workspace directory does not exist: {root}")
    if is_reparse_point(root):
        raise PolicyDeniedError(f"Sandbox workspace root cannot be a symlink/reparse point: {root}")

    arg_list = [str(a) for a in argv]
    if not arg_list:
        raise ValueError("argv must contain at least one Python argument")

    first_name = Path(arg_list[0]).name.casefold()
    if first_name.startswith("python") or Path(arg_list[0]).resolve() == Path(sys.executable).resolve():
        cmd = sandbox_python_command(*arg_list[1:])
    elif arg_list[0] == "--nexus-sandbox-py":
        cmd = sandbox_python_command(*arg_list[1:])
    else:
        cmd = sandbox_python_command(*arg_list)

    env = scrubbed_env(root)
    if os.name == "nt" and use_restricted_token:
        restricted = _run_win32_restricted_job(
            cmd,
            cwd=root,
            env=env,
            timeout_seconds=timeout,
            max_memory_mb=mem_mb,
        )
        if restricted is not None:
            return restricted

    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
        subprocess, "CREATE_NEW_PROCESS_GROUP", 0
    )
    start = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=root,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
        creationflags=creation_flags,
    )
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        exit_code = int(proc.returncode or 0)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_process_tree(proc)
        stdout, stderr = "", f"Command timed out after {timeout}s and process tree was terminated."
        exit_code = -1
    dur = int((time.monotonic() - start) * 1000)
    return SandboxResult(
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        timed_out=timed_out,
        duration_ms=dur,
        isolation_mode="subprocess_group_scrubbed_env",
    )
