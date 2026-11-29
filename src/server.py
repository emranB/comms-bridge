import asyncio
import hmac
import socket
from contextlib import asynccontextmanager

import uvicorn
from mcp.server import MCPServer
from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send


HOST = "127.0.0.1"
SERVER_PATH = "/server"
RECEIVER_HEADER = "X-Receiver-Authorization"


def make_app(
    mcp: MCPServer, receiver_key: str | None,
) -> ASGIApp:
    app = mcp.streamable_http_app(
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


@asynccontextmanager
async def running_receiver(app: ASGIApp, port: int):
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, timeout_graceful_shutdown=5))
    try:
        listener = socket.create_server((HOST, port))
    except OSError as error:
        raise OSError(f"Could not bind the Receiver to {HOST}:{port}: {error}") from error

    with listener:
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Receiver did not start.")
                await asyncio.sleep(0.05)

            port = listener.getsockname()[1]
            url = f"http://{HOST}:{port}{SERVER_PATH}"
            print(f"Comms Bridge Receiver server: {url}", flush=True)
            yield server, task, url
        finally:
            server.should_exit = True
            await task
