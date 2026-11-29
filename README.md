<p align="center">
  <img src="assets/bridge-cover-animated.svg" width="100%" alt="Comms Bridge. A local terminal sends the result of a project check to ChatGPT in your browser.">
</p>

<p align="center">
  <strong>Connect ChatGPT to a folder on your machine.</strong><br>
  Choose which file operations it can perform and which project check it can run.<br>
  See the output and exit code in the same conversation.
</p>

<p align="center">
  <a href="#quick-start"><strong>Get started</strong></a> ·
  <a href="#live-demo">See the demo</a> ·
  <a href="#tool-permissions">Tool permissions</a>
</p>

<p align="center"><sub>Windows · Ubuntu · Docker &nbsp; / &nbsp; Local tool allowlist &nbsp; / &nbsp; Outbound HTTPS</sub></p>

[![CI](https://github.com/emranB/comms-bridge/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/emranB/comms-bridge/actions/workflows/ci.yml) **Windows and Ubuntu tests · Docker build and startup checks** · [Releases](https://github.com/emranB/comms-bridge/releases)

---

## Live demo

In a single ChatGPT conversation, the bridge listed the shared folder, created `temp.py`, and added one line of Python. The configured check printed `Hello world` and exited with code `0`. ChatGPT then deleted `temp.py` and verified that the folder listing matched the original.

<p align="center">
  <img src="assets/python-chat.jpg" width="860" alt="The complete Python demo in ChatGPT">
  <br><em>The complete Python demo in ChatGPT</em>
</p>

<details>
<summary>Windows console output from the same run</summary>

![Captured CMD output showing bridge startup and Receiver requests](assets/python-cmd.png)

The image renders the original console lines in order. The console logs HTTP status, and the check returns Python output to ChatGPT.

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

The Receiver exposes only tools marked `"enabled": true` in [`config.json`](config.json). The local allowlist still applies if ChatGPT has cached an older tool list.

- **See filenames only.** Enable only `ls`. ChatGPT can list directory entries in the shared folder. The bridge exposes no file-reading or editing tools in this configuration.
- **Run a project check only.** Enable only `run_check` and supply the executable and fixed arguments with `--check` at startup. ChatGPT can trigger that check and see its exit code and output. The check itself runs with the bridge account’s permissions, so use code you trust and only return output you’re comfortable sharing.

The supplied config enables all built-in tools. Remove `rm` or set it to `false` to disable deletion. Use `{"tools": []}` to disable all tools.

For unattended use, run under a dedicated non-admin account and share only the folder it needs. Tool permissions control what the connector can call. The OS account or container controls what the bridge and project checks can access. Keep credentials and trusted check code outside writable shared folders.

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

## License

Comms Bridge is available under the [MIT License](LICENSE). It uses the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) and runs the upstream OpenAI tunnel client as its Sender, under the client's [Apache 2.0 license](https://github.com/openai/tunnel-client/blob/v0.0.21/LICENSE).
