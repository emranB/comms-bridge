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
import os
import secrets
import shutil
import subprocess
from pathlib import Path
from typing import Mapping

from mcp.server import MCPServer

if __package__:
    from . import server, tools
    from .config import RECEIVER_KEY_ENV, ToolConfig, load_config
else:
    import server
    import tools
    from config import RECEIVER_KEY_ENV, ToolConfig, load_config


DATA_DIR = Path(os.getenv("LOCALAPPDATA") or os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
BRIDGE_HOME = Path(os.getenv("COMMS_BRIDGE_HOME") or DATA_DIR / "Comms Bridge").resolve()
DEFAULT_ROOT = BRIDGE_HOME / "sandbox"


def build_service(
    root: Path, all_paths: bool = False, check: tuple[str, ...] | None = None,
    *, config: Mapping[str, ToolConfig],
) -> MCPServer:
    mcp = MCPServer(
        "Comms Bridge Receiver",
        instructions=(
            "Relative paths start at the shared folder. "
            + ("Absolute paths on local drives are enabled." if all_paths else "Absolute paths must be inside the shared folder.")
        ),
    )

    tools.register_tools(mcp, root, all_paths, check, config)
    return mcp


async def serve(
    root: Path, port: int, tunnel_config: tuple[str, str] | None, all_paths: bool,
    check: tuple[str, ...] | None, config: Mapping[str, ToolConfig],
) -> None:
    receiver_key = secrets.token_urlsafe(32) if tunnel_config is not None else None
    app = server.make_app(build_service(root, all_paths, check, config=config), receiver_key)
    async with server.running_receiver(app, port) as (receiver, task, url):
        if tunnel_config is None:
            await task
            return
        await run_sender(tunnel_config, receiver_key, url, receiver)


async def run_sender(
    tunnel_config: tuple[str, str], receiver_key: str, url: str, receiver,
) -> None:
    client, tunnel_id = tunnel_config
    print("Starting Comms Bridge Sender", flush=True)
    key_header = f"{server.RECEIVER_HEADER}: env:{RECEIVER_KEY_ENV}"
    command = [
        client, "run",
        "--control-plane.tunnel-id", tunnel_id,
        "--control-plane.api-key", "env:api_key",
        "--mcp.server-url", url,
        "--mcp.extra-headers", key_header,
        "--mcp.discovery-extra-headers", key_header,
        "--health.listen-addr", f"{server.HOST}:0",
        "--log.format", os.getenv("LOG_FORMAT") or "struct-text",
        "--log.level", os.getenv("LOG_LEVEL") or "warn",
        "--log.http-raw-unsafe=false",
    ]
    with subprocess.Popen(
        command, stdin=subprocess.DEVNULL, env={**os.environ, RECEIVER_KEY_ENV: receiver_key},
    ) as tunnel:
        try:
            while not receiver.should_exit and tunnel.poll() is None:
                await asyncio.sleep(0.25)
            if not receiver.should_exit:
                raise RuntimeError(f"Sender exited with status {tunnel.returncode}.")
        finally:
            if tunnel.poll() is None:
                tunnel.terminate()
                try:
                    tunnel.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    tunnel.kill()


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
    tunnel_config = None
    if not args.local:
        tunnel_id = os.getenv("link_key")
        if not tunnel_id or not os.getenv("api_key"):
            parser.error("Set link_key and api_key, or use --local.")
        client = os.getenv("SENDER_EXECUTABLE") or os.getenv("TUNNEL_CLIENT") or shutil.which("sender")
        if client is None:
            installed = BRIDGE_HOME / "bin" / ("sender.exe" if os.name == "nt" else "sender")
            if installed.is_file():
                client = str(installed)
        if client is None and os.getenv("LOCALAPPDATA"):
            installed = Path(os.environ["LOCALAPPDATA"]) / "Comms Bridge" / "Sender" / "Sender.exe"
            if installed.is_file():
                client = str(installed)
        if client is None:
            parser.error("Install Sender first or set SENDER_EXECUTABLE to its path.")
        tunnel_config = (client, tunnel_id)

    try:
        config = load_config()
        if args.root is None:
            DEFAULT_ROOT.mkdir(parents=True, exist_ok=True)
        root = (args.root or DEFAULT_ROOT).expanduser().resolve(strict=True)
        if args.root is None and (DEFAULT_ROOT.is_symlink() or root != DEFAULT_ROOT):
            parser.error("The default sandbox must be a regular directory. Use --root to share another folder.")
        if not root.is_dir():
            parser.error("The shared folder must be a directory.")
        asyncio.run(serve(root, args.port, tunnel_config, args.all_paths, tuple(args.check) if args.check is not None else None, config))
    except ValueError as error:
        parser.error(str(error))
    except (OSError, RuntimeError) as error:
        raise SystemExit(str(error)) from None
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
