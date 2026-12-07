import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from mcp import Client
from starlette.testclient import TestClient

from src import config, server, system, tools


class ReceiverTests(unittest.TestCase):
    def test_hosted_receiver_requires_key(self):
        with tempfile.TemporaryDirectory() as folder:
            service = system.build_service(Path(folder).resolve(), config=config.load_config())
            app = server.make_app(service, "fixture-key")
            with TestClient(app, base_url="http://127.0.0.1:8765") as client:
                headers = {
                    "Accept": "application/json, text/event-stream",
                    "MCP-Protocol-Version": "2025-11-25",
                }
                request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
                self.assertEqual(client.post(server.SERVER_PATH, headers=headers, json=request).status_code, 401)
                headers[server.RECEIVER_HEADER] = "fixture-key"
                response = client.post(server.SERVER_PATH, headers=headers, json=request)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.json()["result"]["tools"]), 7)

    @unittest.skipUnless(os.name == "nt", "Windows permissions regression")
    def test_replacement_keeps_windows_permissions(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "test.txt"
            file.write_bytes(b"before")
            subprocess.run(["icacls", str(file), "/inheritance:d"], check=True, capture_output=True)
            before = subprocess.check_output(["icacls", str(file)])
            tools.replace_file(file, b"after")
            after = subprocess.check_output(["icacls", str(file)])
            self.assertEqual(after, before)
            self.assertEqual(file.read_bytes(), b"after")
            self.assertEqual(list(Path(folder).iterdir()), [file])


class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_loopback_startup_and_port_conflict(self):
        def discover(url: str) -> list:
            request = Request(
                url, data=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}',
                headers={"Accept": "application/json, text/event-stream", "Content-Type": "application/json"},
            )
            with urlopen(request, timeout=5) as response:
                return json.load(response)["result"]["tools"]

        with tempfile.TemporaryDirectory() as folder:
            service = system.build_service(Path(folder).resolve(), config=config.load_config())
            app = server.make_app(service, None)
            with socket.create_server((server.HOST, 0)) as reserved:
                with self.assertRaisesRegex(OSError, "Could not bind the Receiver"):
                    async with server.running_receiver(app, reserved.getsockname()[1]):
                        self.fail("The Receiver started on an occupied port")
            async with server.running_receiver(app, 0) as (_, _, url):
                self.assertEqual(len(await asyncio.to_thread(discover, url)), 7)


class ToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_discovery_declares_all_behavior_hints(self):
        expected = {
            "ls": (True, False, True, False),
            "path_info": (True, False, True, False),
            "read_file": (True, False, True, False),
            "mkdir": (False, False, False, False),
            "create_file": (False, True, False, False),
            "edit_file": (False, True, False, False),
            "rm": (False, True, False, False),
            "run_check": (False, True, False, True),
        }
        fields = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
        with tempfile.TemporaryDirectory() as folder:
            service = system.build_service(
                Path(folder).resolve(), check=(sys.executable, "--version"), config=config.load_config(),
            )
            async with Client(service) as client:
                discovered = (await client.list_tools()).tools
                self.assertEqual({tool.name for tool in discovered}, expected.keys())
                for tool in discovered:
                    hints = tool.annotations.model_dump(by_alias=True, exclude_none=True)
                    self.assertTrue(all(type(hints.get(field)) is bool for field in fields), tool.name)
                    self.assertEqual(tuple(hints[field] for field in fields), expected[tool.name], tool.name)

    async def test_tool_allowlist_is_enforced_on_calls(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = root / "config.json"
            for payload, expected in [
                ('{"tools":[]}', []),
                ('{"tools":[{"ls":{"enabled":true,"params":["path"]}},'
                 '{"create_file":{"enabled":false,"params":["path","text"]}}]}', ["ls"]),
            ]:
                settings.write_text(payload, encoding="utf-8")
                service = system.build_service(root, config=config.load_config(settings))
                async with Client(service) as client:
                    self.assertEqual(sorted(tool.name for tool in (await client.list_tools()).tools), expected)
                    result = await client.call_tool("create_file", {"path": "blocked.txt"})
                    self.assertTrue(result.is_error)
                    self.assertFalse((root / "blocked.txt").exists())

    async def test_config_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            settings = root / "config.json"
            with self.assertRaises(ValueError):
                config.load_config(settings)
            settings.write_text('{"tools":[{"ls":{"enabled":"true","params":[]}}]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "enabled"):
                config.load_config(settings)
            settings.write_text('{"tools":[{"missing":{"enabled":true,"params":[]}}]}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Undefined tools"):
                system.build_service(root, config=config.load_config(settings))

    async def test_file_workflow_and_stale_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            async with Client(system.build_service(root, all_paths=True, config=config.load_config())) as client:
                async def call(name, **arguments):
                    result = await client.call_tool(name, arguments)
                    self.assertFalse(result.is_error, result.content)
                    return result

                await call("mkdir", path="folder")
                path = str(root / "folder" / "test.txt")
                await call("create_file", path=path, text="before")
                await call("edit_file", path=path, text="after", expected_text="before")
                stale = await client.call_tool("edit_file", {"path": path, "text": "stale", "expected_text": "before"})
                self.assertTrue(stale.is_error)
                self.assertEqual((await call("read_file", path=path)).content[0].text, "after")
                self.assertEqual((await call("path_info", path=path)).structured_content["size_bytes"], 5)
                self.assertIn("test.txt", str(await call("ls", path="folder")))
                private_env = str(tools.PROJECT_DIR / ".env.fixture")
                self.assertTrue((await client.call_tool("path_info", {"path": private_env})).is_error)
                self.assertTrue((await client.call_tool("edit_file", {
                    "path": str(config.CONFIG_PATH), "text": "{}",
                })).is_error)
                self.assertTrue((await client.call_tool("read_file", {
                    "path": str(config.PROJECT_DIR / "src" / "tools.py"),
                })).is_error)
                self.assertTrue((await client.call_tool("path_info", {
                    "path": str(config.PROJECT_DIR / ".git" / "config"),
                })).is_error)
                self.assertTrue((await client.call_tool("edit_file", {
                    "path": str(config.PROJECT_DIR / "scripts" / "install.sh"), "text": "",
                })).is_error)
                await call("rm", path=path)
                await call("rm", path="folder")
                self.assertFalse(Path(path).exists())

    async def test_check_limits_and_credential_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            check = (sys.executable, "-c", "import os,sys; assert not os.getenv('api_key'); print('x'*20000); sys.exit(3)")
            with patch.dict(os.environ, {"api_key": "synthetic-fixture-value"}):
                async with Client(system.build_service(root, check=check, config=config.load_config())) as client:
                    result = await client.call_tool("run_check", {})
                    self.assertFalse(result.is_error, result.content)
                    data = result.structured_content
                    self.assertEqual(data["exit_code"], 3)
                    self.assertTrue(data["output_truncated"])
                    self.assertEqual(len(data["output"]), tools.MAX_CHECK_OUTPUT)

            with patch.object(tools, "MAX_CHECK_CAPTURE", 1024):
                check = (sys.executable, "-c", "print('x' * 2048)")
                async with Client(system.build_service(root, check=check, config=config.load_config())) as client:
                    result = await client.call_tool("run_check", {})
                    self.assertTrue(result.structured_content["output_limit_reached"])
                    self.assertIsNone(result.structured_content["exit_code"])

            marker = root / "worker-survived"
            child = f"import time; from pathlib import Path; time.sleep(0.8); Path({str(marker)!r}).touch()"
            parent = f"import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(10)"
            with patch.object(tools, "CHECK_TIMEOUT", 0.3):
                async with Client(system.build_service(root, check=(sys.executable, "-c", parent), config=config.load_config())) as client:
                    result = await client.call_tool("run_check", {})
                    self.assertFalse(result.is_error, result.content)
                    self.assertTrue(result.structured_content["timed_out"])
            await asyncio.sleep(1)
            self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
