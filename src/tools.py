import inspect
import ntpath
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path, PureWindowsPath
from threading import Lock
from typing import BinaryIO, Iterator, Mapping

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

if __package__:
    from .config import CONFIG_PATH, PROJECT_DIR, RECEIVER_KEY_ENV, ToolConfig
else:
    from config import CONFIG_PATH, PROJECT_DIR, RECEIVER_KEY_ENV, ToolConfig


MAX_TEXT_BYTES = 64 * 1024
MAX_CHECK_OUTPUT = 16 * 1024
MAX_CHECK_CAPTURE = 2 * 1024 * 1024
CHECK_TIMEOUT = 30


@contextmanager
def check_process(
    command: tuple[str, ...], cwd: Path, env: dict[str, str], output: BinaryIO,
) -> Iterator[subprocess.Popen[bytes]]:
    with subprocess.Popen(
        command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        stdout=output, stderr=subprocess.STDOUT, start_new_session=os.name != "nt",
    ) as process:
        job = None
        try:
            if os.name == "nt" and process.poll() is None:
                import pywintypes
                import win32api
                import win32con
                import win32job

                job = win32job.CreateJobObject(None, "")
                limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
                limits["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
                try:
                    access = win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE
                    handle = win32api.OpenProcess(access, False, process.pid)
                    try:
                        win32job.AssignProcessToJobObject(job, handle)
                    finally:
                        handle.Close()
                except pywintypes.error as error:
                    if process.poll() is None:
                        raise ToolError("Could not manage the check process tree.") from error
            yield process
        finally:
            if job is not None:
                job.Close()
            if os.name != "nt":
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
            if process.poll() is None:
                process.kill()


def replace_file(entry: Path, data: bytes) -> None:
    staging = Path(tempfile.mkdtemp(dir=entry.parent))
    replacement = staging / "replacement"
    backup = staging / "original"
    try:
        with replacement.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
            replace.argtypes = [wintypes.LPCWSTR] * 3 + [wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID]
            replace.restype = wintypes.BOOL
            if not replace(str(entry), str(replacement), str(backup), 0, None, None):
                error = ctypes.WinError(ctypes.get_last_error())
                if backup.exists():
                    try:
                        backup.rename(entry)
                    except OSError:
                        raise ToolError(f"Edit failed. The original is saved at {backup}.") from error
                raise error
            backup.unlink(missing_ok=True)
        else:
            shutil.copymode(entry, replacement)
            replacement.replace(entry)
    finally:
        replacement.unlink(missing_ok=True)
        if not backup.exists():
            staging.rmdir()


def register_tools(
    mcp: MCPServer, root: Path, all_paths: bool, check: tuple[str, ...] | None,
    config: Mapping[str, ToolConfig],
) -> None:
    available = set()

    def tool(*, ready=True, **options):
        def register(function):
            name = function.__name__
            if name in available:
                raise ValueError(f"Duplicate tool definition: {name}.")
            available.add(name)
            settings = config.get(name)
            if settings is not None:
                unknown = set(settings.params) - inspect.signature(function).parameters.keys()
                if unknown:
                    raise ValueError(f"{name}: unknown parameter names in config.json: {', '.join(sorted(unknown))}.")
                if settings.enabled is True and ready:
                    mcp.tool(**options)(function)
            return function

        return register

    file_lock = Lock()

    def entry_at(path: str) -> Path:
        if not path or "\x00" in path:
            raise ValueError("Enter a valid file or directory path.")
        requested = Path(path)
        if ".." in requested.parts or (requested.anchor and not requested.is_absolute()):
            raise ValueError("Use a complete absolute path or a relative path without '..'.")
        if requested.is_absolute():
            if requested.anchor.startswith("\\\\"):
                raise ValueError("Use a path on a local drive.")
            if all_paths:
                entry = Path(requested.anchor)
                parts = requested.parts[1:]
            else:
                if not requested.is_relative_to(root):
                    raise ToolError("This path is outside the shared folder. Use --all-paths to enable it.")
                entry = root
                parts = requested.relative_to(root).parts
        else:
            entry = root
            parts = requested.parts

        for part in parts:
            if ":" in part:
                raise ValueError("Use a regular file or directory name.")
            if os.name == "nt":
                reserved = (
                    ntpath.isreserved(part) if hasattr(ntpath, "isreserved")
                    else PureWindowsPath(part).is_reserved()
                )
                if reserved or part.endswith((".", " ")):
                    raise ValueError("Use a regular Windows file or directory name.")
            entry /= part
            try:
                info = entry.lstat()
            except (FileNotFoundError, NotADirectoryError):
                continue
            attributes = getattr(info, "st_file_attributes", 0)
            if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ToolError("Symbolic links and reparse points are outside this tool's scope.")
        resolved = entry.resolve()
        if not all_paths and not resolved.is_relative_to(root):
            raise ToolError("This path is outside the shared folder.")
        if (resolved == CONFIG_PATH or resolved.is_relative_to(PROJECT_DIR / "src")
                or resolved.is_relative_to(PROJECT_DIR / "scripts")
                or resolved.is_relative_to(PROJECT_DIR / ".git")
                or resolved.parent == PROJECT_DIR and resolved.name.lower() in {"run.bat", "run.sh"}):
            raise ToolError("The bridge source, configuration, and Git metadata are outside this tool's scope.")
        if resolved.parent == PROJECT_DIR and (
            resolved.name.casefold() == ".env" or resolved.name.casefold().startswith(".env.")
        ):
            raise ToolError("The bridge's private configuration is outside this tool's scope.")
        return entry

    @tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def path_info(path: str = ".") -> dict[str, str | bool | int | None]:
        """Report the shared folder, full local path, existence, type, and file size in bytes.

        Omit path to locate the shared folder. Pass a relative or enabled absolute path to locate a file.
        """
        entry = entry_at(path)
        kind = None
        size_bytes = None
        try:
            info = entry.lstat()
        except (FileNotFoundError, NotADirectoryError):
            pass
        else:
            if stat.S_ISREG(info.st_mode):
                kind = "file"
                size_bytes = info.st_size
            elif stat.S_ISDIR(info.st_mode):
                kind = "directory"
            else:
                kind = "other"

        return {
            "shared_folder": str(root),
            "relative_path": entry.relative_to(root).as_posix() if entry.is_relative_to(root) else None,
            "absolute_path": str(entry),
            "exists": kind is not None,
            "kind": kind,
            "size_bytes": size_bytes,
        }

    @tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def ls(path: str = ".") -> list[str]:
        """List all entry names in a directory. Defaults to the shared folder."""
        return sorted(entry.name for entry in entry_at(path).iterdir())

    @tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def read_file(path: str) -> str:
        """Read a regular UTF-8 text file up to 64 KiB."""
        entry = entry_at(path)
        info = entry.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Choose a regular file with one hard link.")
        with entry.open("rb") as file:
            data = file.read(MAX_TEXT_BYTES + 1)
        if len(data) > MAX_TEXT_BYTES:
            raise ValueError("File exceeds 64 KiB.")
        return data.decode("utf-8")

    @tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False,
    ))
    def mkdir(path: str) -> str:
        """Create one directory. Its parent must exist."""
        with file_lock:
            entry = entry_at(path)
            entry.mkdir()
        return f"Created directory {entry}"

    # A failed write removes the newly created partial file.
    @tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False,
    ))
    def create_file(path: str, text: str = "") -> str:
        """Create a UTF-8 text file up to 64 KiB. Existing files are preserved."""
        data = text.encode("utf-8")
        if len(data) > MAX_TEXT_BYTES:
            raise ToolError("Text exceeds 64 KiB.")
        with file_lock:
            entry = entry_at(path)
            file = entry.open("xb")
            try:
                with file:
                    file.write(data)
            except OSError:
                entry.unlink(missing_ok=True)
                raise
        return f"Created file {entry}"

    @tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False,
    ))
    def edit_file(path: str, text: str, expected_text: str | None = None) -> str:
        """Replace an existing UTF-8 file. Supply the previous text to guard against stale edits."""
        data = text.encode("utf-8")
        if len(data) > MAX_TEXT_BYTES:
            raise ToolError("Text exceeds 64 KiB.")
        with file_lock:
            entry = entry_at(path)
            info = entry.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ToolError("Choose an existing regular file with one hard link.")
            with entry.open("rb") as file:
                original = file.read(MAX_TEXT_BYTES + 1)
            if len(original) > MAX_TEXT_BYTES:
                raise ToolError("Existing file exceeds 64 KiB.")
            if expected_text is not None and original != expected_text.encode("utf-8"):
                raise ToolError("The file changed. Read it again before editing.")
            original.decode("utf-8")
            replace_file(entry, data)
        return f"Edited file {entry}"

    @tool(annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False,
    ))
    def rm(path: str) -> str:
        """Delete one regular file or empty directory."""
        with file_lock:
            entry = entry_at(path)
            if entry == root or entry == entry.parent:
                raise ToolError("A shared folder or drive root cannot be deleted.")
            mode = entry.lstat().st_mode
            if stat.S_ISDIR(mode):
                entry.rmdir()
            elif stat.S_ISREG(mode):
                entry.unlink()
            else:
                raise ToolError("Choose a regular file or an empty directory.")
        return f"Deleted {entry}"

    check_settings = config.get("run_check")
    if check is not None and check_settings is not None and check_settings.enabled is True:
        if all_paths:
            raise ValueError("Use a scoped shared folder with --check. Remove --all-paths and use --root if needed.")
        executable = shutil.which(check[0]) if check else None
        if not executable or (os.name == "nt" and Path(executable).suffix.lower() != ".exe"):
            raise ValueError("Pass an executable after --check.")
        check = (str(Path(executable).resolve()), *check[1:])
    else:
        check = None

    check_lock = Lock()
    check_dir = Path.cwd()

    @tool(ready=check is not None, annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True,
    ))
    def run_check() -> dict[str, str | int | bool | None]:
        """Run the check configured at startup and return its exit code and recent output."""
        assert check is not None
        if not check_lock.acquire(blocking=False):
            raise ToolError("The project check is already running.")
        try:
            secret_names = {"api_key", "link_key", RECEIVER_KEY_ENV.lower()}
            env = {
                key: value for key, value in os.environ.items()
                if key.lower() not in secret_names | {"uv_env_file"}
            }
            private_values = [
                value.encode() for key, value in os.environ.items() if key.lower() in secret_names and value
            ]
            with tempfile.TemporaryFile() as output:
                timed_out = False
                output_limit_reached = False
                with check_process(check, check_dir, env, output) as process:
                    deadline = time.monotonic() + CHECK_TIMEOUT
                    while process.poll() is None:
                        timed_out = time.monotonic() >= deadline
                        output_limit_reached = os.fstat(output.fileno()).st_size >= MAX_CHECK_CAPTURE
                        if timed_out or output_limit_reached:
                            process.kill()
                            break
                        time.sleep(0.05)
                    exit_code = process.wait()
                size = os.fstat(output.fileno()).st_size
                # A short-lived check can finish writing between two polls.
                output_limit_reached = output_limit_reached or size >= MAX_CHECK_CAPTURE
                window = MAX_CHECK_OUTPUT + max(map(len, private_values), default=0)
                output.seek(max(0, size - window))
                tail = output.read(window)
            for secret in private_values:
                tail = tail.replace(secret, b"[redacted]")
            return {
                "exit_code": None if timed_out or output_limit_reached else exit_code,
                "timed_out": timed_out,
                "output_limit_reached": output_limit_reached,
                "output_truncated": size > MAX_CHECK_OUTPUT,
                "output": tail[-MAX_CHECK_OUTPUT:].decode(errors="replace"),
            }
        finally:
            check_lock.release()

    # Add locally maintained tools here using @tool. Register them in config.json.

    unknown = config.keys() - available
    if unknown:
        raise ValueError(f"Undefined tools in config.json: {', '.join(sorted(unknown))}.")
