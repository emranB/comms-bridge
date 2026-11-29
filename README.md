# Comms Bridge

**Use ChatGPT with a folder on your machine.** List, read, and edit files over a private tunnel, or run a project check you configure. Comms Bridge controls which tools are available locally and uses an outbound connection, so there is no inbound port to publish.

## Quick start

1. **Install.** From the repo folder, run `install.bat` in Windows CMD or `./install.sh` on Ubuntu. The installer verifies pinned downloads and installs the locked dependencies.
2. **Create a tunnel.** Follow the [OpenAI Secure MCP Tunnel guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) to link a tunnel to your ChatGPT workspace and create a runtime API key with **Tunnels Read + Use**. Save the key and tunnel ID in a local `.env` beside the launchers.

   ```dotenv
   api_key=your-runtime-api-key
   link_key=your-tunnel-id
   ```

3. **Start the bridge.** Create a dedicated `shared` folder, then run `run.bat --root shared` in CMD or `./run.sh --root shared` on Ubuntu. Leave it running.
4. **Connect ChatGPT.** In [ChatGPT Plugins](https://chatgpt.com/plugins), add a custom MCP server. Choose **Tunnel**, select your tunnel, choose **No authentication** for the connector, and install it. Select the plugin in a chat and ask it to list the shared folder. [Connect from ChatGPT](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels#connect-from-chatgpt)

## Live demo

ChatGPT created and edited `temp.py`, ran it and got **Hello world** with exit code **0**, then deleted the file and verified the original listing.

![ChatGPT conversation showing the complete live Python demo](docs/images/python-chat.jpg)

<details>
<summary>Windows console output from the same run</summary>

![Captured CMD output showing bridge startup and Receiver requests](docs/images/python-cmd.png)

The image renders the original console lines in order. The console logs HTTP status, and the check returns Python output to ChatGPT.

</details>

## Choose what ChatGPT can do

Set the tool allowlist in [config.json](config.json). The Receiver registers only entries with `"enabled": true`, including when a connector has cached an older tool list. Omit `rm` or set it to `false` to disable deletion. Use `{"tools": []}` to disable everything. The shipped config enables all built-ins. For read-only browsing, keep only `ls`, `path_info`, and `read_file`.

<details>
<summary>Add a tool or run a project check</summary>

Add a function inside `register_tools` in [src/tools.py](src/tools.py), before the undefined-tool check.

```python
    @tool()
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

The bridge uses the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and runs the upstream [OpenAI tunnel client](https://github.com/openai/tunnel-client) as its Sender.
