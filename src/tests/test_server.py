import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import Client
from starlette.testclient import TestClient

from src import server


class ReceiverTests(unittest.TestCase):
    def test_hosted_receiver_requires_key(self):
        with tempfile.TemporaryDirectory() as folder:
            app = server.make_app(Path(folder).resolve(), False, None, "fixture-key")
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
            server.replace_file(file, b"after")
            after = subprocess.check_output(["icacls", str(file)])
            self.assertEqual(after, before)
            self.assertEqual(file.read_bytes(), b"after")
            self.assertEqual(list(Path(folder).iterdir()), [file])


class ToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_file_workflow_and_stale_edit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            async with Client(server.make_server(root, all_paths=True)) as client:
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
                config = str(server.PROJECT_DIR / ".env.fixture")
                self.assertTrue((await client.call_tool("path_info", {"path": config})).is_error)
                await call("rm", path=path)
                await call("rm", path="folder")
                self.assertFalse(Path(path).exists())

    async def test_check_limits_and_credential_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            check = (sys.executable, "-c", "import os,sys; assert not os.getenv('api_key'); print('x'*20000); sys.exit(3)")
            with patch.dict(os.environ, {"api_key": "synthetic-fixture-value"}):
                async with Client(server.make_server(root, check=check)) as client:
                    result = await client.call_tool("run_check", {})
                    self.assertFalse(result.is_error, result.content)
                    data = result.structured_content
                    self.assertEqual(data["exit_code"], 3)
                    self.assertTrue(data["output_truncated"])
                    self.assertEqual(len(data["output"]), server.MAX_CHECK_OUTPUT)

            marker = root / "worker-survived"
            child = f"import time; from pathlib import Path; time.sleep(0.8); Path({str(marker)!r}).touch()"
            parent = f"import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(10)"
            with patch.object(server, "CHECK_TIMEOUT", 0.3):
                async with Client(server.make_server(root, check=(sys.executable, "-c", parent))) as client:
                    result = await client.call_tool("run_check", {})
                    self.assertFalse(result.is_error, result.content)
                    self.assertTrue(result.structured_content["timed_out"])
            await asyncio.sleep(1)
            self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
