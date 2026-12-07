<p align="center">
  <img src="assets/bridge-cover-animated.svg" width="100%" alt="Comms Bridge. A local terminal sends the result of a project check to ChatGPT in your browser.">
</p>

<h1 align="center">Your local files, on your terms</h1>

<p align="center">Comms Bridge connects ChatGPT to a folder you choose. You control what it can access, which file operations it can perform, and which project check it can run. The check’s output and exit code appear right in the conversation.</p>

<p align="center"><em>Lightweight, easy to set up, and quick to deploy.</em></p>

<p align="center">
  <a href="#quick-start"><strong>Get started</strong></a> ·
  <a href="#how-it-works">See it in action</a> ·
  <a href="#tool-permissions">Tool permissions</a>
</p>

<p align="center">
  <a href="https://github.com/emranB/comms-bridge/actions/workflows/ci.yml"><img src="https://github.com/emranB/comms-bridge/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI status"></a><br>
  <sub>Windows and Ubuntu tests · Docker build and startup checks · <a href="https://github.com/emranB/comms-bridge/releases">Releases</a></sub>
</p>

---

## How it works

### Try filenames-only access

Use a dedicated test folder with filenames you’re comfortable sharing. In [`config.json`](config.json), enable only `ls`:

```json
{
  "tools": [
    {
      "ls": {
        "enabled": true,
        "params": ["path"]
      }
    }
  ]
}
```

After [setup](#quick-start), restart Comms Bridge, refresh the connector’s tools, and ask ChatGPT:

> List the files in my shared folder.

ChatGPT receives the entry names. It can also list subfolders by path. If it needs context from a file, you can paste the relevant lines into the conversation yourself.

### See a full workflow

1. **Set up the file.** ChatGPT lists the shared folder, creates `temp.py`, and adds `print("Hello world")`.
2. **Run the check.** Comms Bridge runs the configured check on the local machine and returns `Hello world` with exit code `0`.
3. **Verify the cleanup.** ChatGPT deletes `temp.py` and lists the folder again to confirm it matches the original.

<p align="center">
  <img src="assets/python-chat.jpg" width="860" alt="The complete Python demo in ChatGPT">
  <br><em>The file creation, check result, and cleanup as seen in chat.</em>
</p>

<details>
<summary>View the matching Windows console example</summary>

![Windows console example showing bridge startup and Receiver requests](assets/python-cmd.png)

The Receiver logs HTTP request status in the console. The configured check returns Python output to the conversation.

</details>

## Quick start

### Before you install

- A ChatGPT workspace that lets you add and use custom MCP servers.
- A tunnel linked to that workspace. You need **Tunnels Read + Manage** to create or edit one, and **Tunnels Read + Use** to use it.
- A runtime API key with **Tunnels Read + Use** for the bridge. [OpenAI tunnel requirements](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels#permissions-and-access)

### Setup

1. **Clone the repository and install.**

   ```text
   git clone https://github.com/emranB/comms-bridge.git
   cd comms-bridge
   ```

   In Windows CMD, run `scripts\install.bat`. On Ubuntu, run `./scripts/install.sh`.

   **Smoke test.** Run `run.bat --local --port 0` in CMD or `./run.sh --local --port 0` on Ubuntu. Look for `Comms Bridge Receiver server: http://127.0.0.1:<port>/server`, then press Ctrl+C. This starts the Receiver on loopback with the default shared folder and needs no tunnel credentials.

2. **Create and link a tunnel.** Associate it with your ChatGPT workspace and create a runtime API key with **Tunnels Read + Use**. Copy [`.env.example`](.env.example) to `.env` beside the launchers and replace the placeholders. [OpenAI Secure MCP Tunnel setup](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

   ```dotenv
   api_key=your-runtime-api-key
   link_key=your-tunnel-id
   ```

3. **Choose what to share.** Create a dedicated `shared` folder and review `config.json` before launching. For a read-only first run, keep only `ls`, `path_info`, and `read_file` enabled.
4. **Start the bridge.** Run `run.bat --root shared` in CMD or `./run.sh --root shared` on Ubuntu. Leave it running. The tunnel uses outbound HTTPS, so there is no inbound port to publish.
5. **Connect from ChatGPT.** In [ChatGPT Plugins](https://chatgpt.com/plugins), add a custom MCP server. Choose **Tunnel**, select your tunnel, choose **No authentication** for the connector, and install it. Select the plugin in a chat and ask it to list the shared folder. [Connect from ChatGPT](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels#connect-from-chatgpt)

## Tool permissions

Choose which tools ChatGPT can call in [`config.json`](config.json). Set a tool's `enabled` field to `true` to expose it, or set it to `false` or remove its entry to block it. Use `{"tools": []}` to block all tools. The bridge enforces these settings even if ChatGPT has cached an older tool list.

After changing permissions, restart Comms Bridge and select **Refresh tools** in ChatGPT's plugin settings.

<details>
<summary>Tool reference and arguments</summary>

`params` lists recognized argument names. The tool code defines which arguments are required and their defaults. Removing a name from `params` leaves that argument available.

File tools accept a relative `path` such as `notes/todo.txt`, or an absolute path inside the shared folder. Use `.` for the shared folder itself. With `--all-paths`, absolute paths can also refer to other local folders the bridge account can access. File tools reject `..`, symlinks, and Windows reparse points.

- **`ls` · List directory entries.** Optional `path` defaults to `.`. Disable it to prevent browsing by directory listing. Other enabled tools can still use known paths.
- **`path_info` · Inspect a path.** Optional `path` defaults to `.` and can refer to a missing entry. Reports the absolute path, existence, type, and file size. Disable it to remove this lookup. Other tool responses can still include paths.
- **`read_file` · Read a text file.** Requires the `path` of an existing regular UTF-8 file up to 64 KiB. Disable it to remove direct reads. A project check can still return any contents it prints.
- **`mkdir` · Create a directory.** Requires the `path` of a new directory under an existing parent. Disable it to remove direct directory creation.
- **`create_file` · Create a text file.** Requires a new `path` under an existing directory. Optional `text` defaults to `""` and accepts up to 64 KiB in UTF-8. Disable it to remove direct file creation. `edit_file` can still change existing files.
- **`edit_file` · Replace a text file.** Requires an existing regular UTF-8 file's `path` and replacement `text` up to 64 KiB. Use `""` to clear it. Pass the exact `expected_text`, including line endings, to guard against stale edits. Omit it or pass `null` to skip the comparison. Disable the tool to remove direct edits. With both `rm` and `create_file`, a file can still be deleted and recreated.
- **`rm` · Delete a file or empty directory.** Requires its `path`. The shared folder itself and drive roots are protected. Disable it to remove direct deletion. `edit_file` can still replace or clear file contents.
- **`run_check` · Run a configured project check.** Takes no tool arguments. Use `"params": []` and set the executable and fixed arguments at startup with `--check`. Disable it to block remote execution of that check. An enabled check runs with the bridge account's permissions and can read or modify files on its own.

</details>

<details>
<summary>Example allowlists</summary>

- **Filenames only.** Enable only `ls` to see which entries are present.
- **Read-only browsing.** Enable `ls`, `path_info`, and `read_file` to browse names and read text files.
- **Project check only.** Enable only `run_check` and configure a trusted command at startup. ChatGPT receives its output and exit code. Control what the check prints before sharing its results.

</details>

For unattended use, run under a dedicated non-admin account, share only the folder the connector needs, and keep credentials and trusted check code outside writable shared folders.

<details>
<summary>Add a tool or run a project check</summary>

Add a function inside `register_tools` in [src/tools.py](src/tools.py), before the undefined-tool check.

```python
    @tool(annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
    ))
    def project_status() -> str:
        """Report the project status."""
        return "ready"
```

Add `{"project_status": {"enabled": true, "params": []}}` to the `tools` array. The function signature defines the tool's inputs. To remove the tool permanently, delete its function and config entry. Restart the bridge and use **Refresh tools** in ChatGPT's plugin settings after changes.

Enable `run_check` in the config and pass `--check` last, followed by a trusted executable and fixed arguments. It runs from the launch directory and returns an exit code and up to 16 KiB of output. Keep the check code and its dependencies outside folders the connector can write to.

</details>

<details>
<summary>Docker and launch options</summary>

```bash
docker build -t comms-bridge .
docker run --rm --init --env-file .env --mount "type=bind,source=$PWD/shared,target=/workspace" comms-bridge
```

The container runs as a non-root user. On Linux, grant UID and GID 10001 access to the shared folder or set the `BRIDGE_UID` and `BRIDGE_GID` build arguments. Rebuild after config changes or mount your config read-only at `/opt/comms-bridge/config.json`.

`--root` selects the shared folder, `--local` starts only the loopback receiver, and `--port` changes its port from 8765. `--all-paths` gives file tools the process account's filesystem reach. Keep the root scoped for unattended runs. `COMMS_BRIDGE_HOME` overrides the per-user install and data directory.

</details>

## License

Comms Bridge is available under the [MIT License](LICENSE). It uses the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and runs the upstream OpenAI tunnel client as its Sender, under the client's [Apache 2.0 license](https://github.com/openai/tunnel-client/blob/v0.0.21/LICENSE).
