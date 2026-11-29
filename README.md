# Comms Bridge

Give a remote connector access to a folder on your machine. List, read, edit, and remove files through a private link, and optionally run one project check you choose.

- **Scoped file access.** Share a dedicated folder or select one with `--root`.
- **No inbound port to publish.** Sender opens the outbound connection. Receiver listens only on loopback, with a fresh authentication key for each hosted run.
- **Predictable edits.** Send the previously read text as `expected_text` to reject stale edits. On Windows, file replacement preserves access permissions.

```text
Remote connector <-> Private link <-> Sender <-> Receiver <-> Shared folder
```

## Live demo

In the browser, ChatGPT lists a disposable `demo-note.txt`, deletes it through Local Comms, then lists the folder again to verify it is gone.

![ChatGPT lists the demo file, deletes it through Local Comms, and verifies its absence](docs/images/browser-delete.jpg)

On the Windows machine, Sender queued and polled three commands during the demo. Receiver accepted three requests, and the file was gone on disk afterward. The screenshot shows Sender's local metrics panel after the run.

![Sender's local metrics panel shows a ready tunnel and an empty queue after the demo](docs/images/sender-metrics.jpg)

## Quick start

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Sender](https://github.com/openai/tunnel-client/releases/tag/v0.0.21). Put Sender on your path as `sender` or set `SENDER_EXECUTABLE` to the executable path. On Windows, the launcher also checks `%LOCALAPPDATA%\Comms Bridge\Sender\Sender.exe`.
2. [Create a private link and runtime key](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels). Add both to a local `.env` file beside `run.sh`:

   ```dotenv
   api_key=your-runtime-key
   link_key=your-link-id
   ```

3. From the repository folder, start the bridge:

   ```bash
   bash run.sh
   ```

   ```powershell
   & "C:\Program Files\Git\bin\bash.exe" run.sh
   ```

4. In your connector's setup, choose the private tunnel connection and select the link you created. Try `path_info` to verify the shared folder, then `ls` to list its files.

## Configuration

- `api_key` authenticates Sender to the service, and `link_key` selects the private tunnel. Keep `.env` local.
- `--root <folder>` selects the shared folder. The default is a per-user data folder. File tools exclude the bridge's own credential file.
- `--port <number>` sets Receiver's loopback port. The default is 8765. Use 0 to let the OS select a free port.
- `--local` runs Receiver on loopback without Sender or its authentication, for local testing.
- `--all-paths` grants access to local paths permitted by the process account. Use a scoped root and a dedicated non-admin account for unattended runs.

### Optional project check

Place `--check` last, followed by a trusted executable and fixed arguments. Commands run from the launch directory. The connector receives the exit code and up to 16 KiB of combined output, with one check at a time and a 30-second timeout.

```bash
bash run.sh --root . --check python -I -m py_compile src/server.py
```

Refresh your connector to discover `run_check`. Checks run with the bridge account's permissions and may execute project code. This option requires scoped file access.

## Docker

Build the Linux image, create a host folder called `shared`, and mount only the files you want to expose:

```bash
docker build -t comms-bridge:0.0.1 .
docker run --rm --init --env-file .env --mount "type=bind,source=$PWD/shared,target=/workspace" comms-bridge:0.0.1
```

The same commands work in PowerShell. The image runs as a non-root user. On Linux, grant UID and GID 10001 access to the shared folder or set `BRIDGE_UID` and `BRIDGE_GID` at build time. Use a read-only mount for browsing only. The image installs locked dependencies at build time and uses them offline at runtime. Sender still needs outbound network access for hosted use.

## Verify

```bash
uv run --no-env-file --with mcp==2.3.0 --with uvicorn==0.54.0 --with starlette==1.10.0 python -m unittest discover -s src/tests -v
```

## Project and dependencies

`src/` contains the Comms Bridge server, its dependency lock, and its tests. The bridge code and launcher are maintained here. The project uses the MCP Python SDK, Starlette, and Uvicorn as dependencies, and runs [Sender](https://github.com/openai/tunnel-client) as a separate upstream executable. Sender is distributed by its maintainers under the [Apache 2.0 license](https://github.com/openai/tunnel-client/blob/v0.0.21/LICENSE).
