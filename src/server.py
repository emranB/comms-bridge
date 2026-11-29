# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "mcp==2.3.0",
#     "uvicorn==0.54.0",
#     "starlette==1.10.0",
#     "pywin32==312; sys_platform == 'win32'",
# ]
# ///

import argparse
import asyncio
import hmac
import ntpath
import os
import secrets
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager, suppress
from pathlib import Path, PureWindowsPath
from threading import Lock
from typing import BinaryIO, Iterator

import uvicorn
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send


HOST = "127.0.0.1"
SERVER_PATH = "/server"
RECEIVER_HEADER = "X-Receiver-Authorization"
RECEIVER_KEY_ENV = "COMMS_RECEIVER_TOKEN"
PROJECT_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".local" / "share")
DEFAULT_ROOT = DATA_DIR.resolve() / "Comms Bridge" / "sandbox"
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


def make_server(
    root: Path, all_paths: bool = False, check: tuple[str, ...] | None = None,
) -> MCPServer:
    mcp = MCPServer(
        "Comms Bridge Receiver",
        instructions=(
            "Relative paths start at the shared folder. Use path_info to verify the full path. "
            + ("Absolute paths on local drives are enabled." if all_paths else "Absolute paths must be inside the shared folder.")
        ),
    )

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
        if resolved.parent == PROJECT_DIR and (
            resolved.name.casefold() == ".env" or resolved.name.casefold().startswith(".env.")
        ):
            raise ToolError("The bridge's private configuration is outside this tool's scope.")
        return entry

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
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

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def ls(path: str = ".") -> list[str]:
        """List all entry names in a directory. Defaults to the shared folder."""
        return sorted(entry.name for entry in entry_at(path).iterdir())

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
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

    @mcp.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=False, openWorldHint=False))
    def mkdir(path: str) -> str:
        """Create one directory. Its parent must exist."""
        with file_lock:
            entry = entry_at(path)
            entry.mkdir()
        return f"Created directory {entry}"

    @mcp.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=False, openWorldHint=False))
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

    @mcp.tool(annotations=ToolAnnotations(destructiveHint=True, openWorldHint=False))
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

    @mcp.tool(annotations=ToolAnnotations(destructiveHint=True, openWorldHint=False))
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

    if check is not None:
        check_lock = Lock()
        check_dir = Path.cwd()

        @mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
        def run_check() -> dict[str, str | int | bool | None]:
            """Run the check configured at startup and return its exit code and recent output."""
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

    return mcp


def make_app(root: Path, all_paths: bool, check: tuple[str, ...] | None, receiver_key: str | None) -> ASGIApp:
    app = make_server(root, all_paths, check).streamable_http_app(
        streamable_http_path=SERVER_PATH, json_response=True, stateless_http=True,
    )
    if receiver_key is None:
        return app
    expected = receiver_key.encode("ascii")

    async def authenticated(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == SERVER_PATH:
            supplied = Headers(scope=scope).get(RECEIVER_HEADER, "").encode("latin-1")
            if not hmac.compare_digest(supplied, expected):
                await PlainTextResponse("Unauthorized", status_code=401)(scope, receive, send)
                return
        await app(scope, receive, send)

    return authenticated


async def serve(
    root: Path, port: int, tunnel_config: tuple[str, str] | None,
    all_paths: bool, check: tuple[str, ...] | None,
) -> None:
    receiver_key = secrets.token_urlsafe(32) if tunnel_config is not None else None
    app = make_app(root, all_paths, check, receiver_key)
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, timeout_graceful_shutdown=5))
    server_task = asyncio.create_task(server.serve())
    while not server.started:
        if server_task.done():
            await server_task
            raise SystemExit("Receiver did not start.")
        await asyncio.sleep(0.05)

    port = server.servers[0].sockets[0].getsockname()[1]
    url = f"http://{HOST}:{port}{SERVER_PATH}"
    print(f"Comms Bridge Receiver server: {url}", flush=True)
    if tunnel_config is None:
        await server_task
        return

    client, tunnel_id = tunnel_config
    print("Starting Comms Bridge Sender", flush=True)
    key_header = f"{RECEIVER_HEADER}: env:{RECEIVER_KEY_ENV}"
    command = [
        client, "run",
        "--control-plane.tunnel-id", tunnel_id,
        "--control-plane.api-key", "env:api_key",
        "--mcp.server-url", url,
        "--mcp.extra-headers", key_header,
        "--mcp.discovery-extra-headers", key_header,
        "--health.listen-addr", f"{HOST}:0",
        "--log.format", os.getenv("LOG_FORMAT") or "struct-text",
        "--log.level", os.getenv("LOG_LEVEL") or "warn",
        "--log.http-raw-unsafe=false",
    ]
    tunnel = None
    try:
        tunnel = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, env={**os.environ, RECEIVER_KEY_ENV: receiver_key},
        )
        while not server.should_exit and tunnel.poll() is None:
            await asyncio.sleep(0.25)
        if not server.should_exit:
            raise RuntimeError(f"Sender exited with status {tunnel.returncode}.")
    finally:
        server.should_exit = True
        try:
            if tunnel is not None and tunnel.poll() is None:
                tunnel.terminate()
                try:
                    tunnel.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    tunnel.kill()
                    tunnel.wait()
        finally:
            await server_task


def main() -> None:
    parser = argparse.ArgumentParser(description="Start the Receiver and its Sender tunnel.")
    parser.add_argument("--local", action="store_true", help="Run the local server only.")
    parser.add_argument("--all-paths", action="store_true", help="Allow paths on all local drives accessible to the Receiver.")
    parser.add_argument(
        "--root", type=Path, default=os.getenv("MCP_ROOT"),
        help="Folder to share (default: the per-user shared folder).",
    )
    parser.add_argument(
        "--port", type=int, default=os.getenv("MCP_PORT", "8765"),
        help="Local port (default: 8765, use 0 for any free port).",
    )
    parser.add_argument("--check", nargs=argparse.REMAINDER, help="Fixed check command. Place this option last.")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Local port must be between 0 and 65535.")
    if args.all_paths and args.check is not None:
        parser.error("Use a scoped shared folder with --check. Remove --all-paths and use --root if needed.")
    check = None
    if args.check is not None:
        executable = shutil.which(args.check[0]) if args.check else None
        if not executable or (os.name == "nt" and Path(executable).suffix.lower() != ".exe"):
            parser.error("Pass an executable after --check.")
        check = (str(Path(executable).resolve()), *args.check[1:])

    tunnel_config = None
    if not args.local:
        tunnel_id = os.getenv("link_key")
        if not tunnel_id or not os.getenv("api_key"):
            parser.error("Set link_key and api_key, or use --local.")
        client = os.getenv("SENDER_EXECUTABLE") or os.getenv("TUNNEL_CLIENT") or shutil.which("sender")
        if client is None and os.getenv("LOCALAPPDATA"):
            installed = Path(os.environ["LOCALAPPDATA"]) / "Comms Bridge" / "Sender" / "Sender.exe"
            if installed.is_file():
                client = str(installed)
        if client is None:
            parser.error("Set SENDER_EXECUTABLE to the Sender executable or put sender on PATH.")
        tunnel_config = (client, tunnel_id)

    try:
        if args.root is None:
            DEFAULT_ROOT.mkdir(parents=True, exist_ok=True)
        root = (args.root or DEFAULT_ROOT).expanduser().resolve(strict=True)
        if args.root is None and (DEFAULT_ROOT.is_symlink() or root != DEFAULT_ROOT):
            parser.error("The default sandbox must be a regular directory. Use --root to share another folder.")
        if not root.is_dir():
            parser.error("The shared folder must be a directory.")
        asyncio.run(serve(root, args.port, tunnel_config, args.all_paths, check))
    except (OSError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
