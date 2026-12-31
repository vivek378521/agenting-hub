# Agenting Hub

One place to manage your AI agent ecosystem. Local macOS alpha for Codex, Claude Code and Cursor.

## Install on macOS

Requires Python 3.11+ and pipx.

```sh
pipx install agenting-hub
agenting-hub
```

For Finder and Spotlight, run `agenting-hub --install-app` once. It creates a launcher under ~/Applications that depends on the pipx environment. Move that launcher to Trash when uninstalling with `pipx uninstall agenting-hub`. If the command isn't on PATH, run `pipx ensurepath` and reopen Terminal.

## Try it safely

Create an empty directory and add its absolute path under Settings. Add a local MCP server, select only project destinations, review the target paths and apply. Check Extensions and restore the latest backup from Settings. Only test trusted commands. Tests actually launch software or send HTTP requests. Packages launched through npx can download and execute code. The bundled examples require Node.js. Replace the filesystem example's path before use.

Global files are ~/.codex/config.toml (respects CODEX_HOME), ~/.claude.json and ~/.cursor/mcp.json. Project files are .codex/config.toml, .mcp.json and .cursor/mcp.json. Project trust and harness-specific approvals still apply. Settings overrides affect MCP files only. Detection uses paths and binaries as hints. Skills and plugin metadata are best effort. Nested Claude project entries, managed policies, JSONC, OAuth flows and legacy SSE are outside this alpha.

## Data and recovery

No account or telemetry. Settings and full plaintext backups live in ~/Library/Application Support/Agenting Hub. Configurations and backups can contain secrets. Keep this directory private. Changes use per-file atomic replacement and best-effort rollback across files. Close other config editors first. Restore checks the current file digest. For interrupted writes or external edits, inspect the timestamped manifest and corresponding numbered originals manually. JSON formatting may change.

## Development

For a local install, use `pipx install .` from this checkout. Run `uv sync`, `uv run python -m unittest -v` and `uv run agenting-hub`. Build with `uv build --wheel`. The UI uses pywebview and local HTML. engine.py contains the adapter registry, discovery and transaction logic. probe.py runs the MCP SDK in a subprocess.

## Extension management in 0.2

Use **Extensions** to filter by type, harness and status. **Add extension** offers MCP configuration, local skill imports, native plugin installation and a Markdown or JSON editor for new files. The local Claude marketplace catalogue in **Discover** depends on existing marketplace checkouts.

- **Standalone skills** can be edited, copied, replaced and removed. Folder operations include scripts and supporting files. Select the skill folder itself or its SKILL.md. Keep credentials and unrelated files out of that folder. Linked files, repositories, and skills above 32 MB or 1,000 files are rejected. Review every target, especially shared .agents/skills locations.
- **Claude Code plugins** use the installed claude CLI for install, update, enable, disable and uninstall. Uninstall requests preservation of plugin data. Configure project directories in Settings to see matching project or local plugin registrations. Managed plugins are read-only.
- **Plugin components** include language servers, skills, agents, hooks, commands and MCP entries reported by supported Claude manifests and conventional directories. Manage plugin opens their owner. Disabling or removing that owner affects all its components. Hub does not uninstall separate language server binaries.
- **Codex** supports adding and removing global marketplace plugins via the codex CLI, plus configuration toggles for plugins and MCP servers. **Cursor** native plugin management is read-only.
- **Commands, agents and Cursor rules** use local Markdown files. **Hooks** use JSON arrays grouped by event. Use the harness's exact event name and rule format. Hub checks JSON structure but cannot verify every harness schema or whether a given event is supported. Hooks can run code automatically.

Native command previews show the CLI arguments, working directory and configuration snapshot paths. The CLI can download third-party software or modify additional files. Snapshots cover the listed settings and registry files only. Restoring them cannot reinstall plugin files, reverse downloads or roll back CLI side effects. Restart the relevant harness after changing plugins. Only approve trusted packages and projects.

## Activity cleanup (0.3)

Open **Cleanup**, choose 1–3650 days and select **Scan activity**. Hub reads local JSONL session files under Codex sessions and archived_sessions, Claude projects and Cursor projects. It looks for timestamped tool calls, including named MCP tools, explicit skill calls and direct reads of SKILL.md. The scan runs on demand. Hub does not send or persist conversation content or the activity index.

The latest recognized call is a lower bound on activity. Deleted history, indirect tool execution, custom names and unsupported transcript formats can hide more recent use. The time window uses complete 24-hour periods. Missing dates, no recorded calls, ambiguous names, detected read failures and recently modified skills protect entries from batch removal. Plugin components are excluded. Hub does not infer inactivity from file age alone.

Review the checked entries, clear anything you want to keep and confirm removal. Hub rechecks activity before applying the batch. Selected standalone skill folders include supporting files and scripts. MCP removal affects only configuration entries. Use **Settings → Backups** to restore the batch together.

## Local control center in 0.4

Press **⌘ K** to search extensions, navigate or prepare a change. Try “Why is Codex heavy?”, “What changed?” or “Sync Codex to Cursor”. The palette matches local keywords. Sync shortcuts preselect global destinations for review. No model or cloud service receives your configuration.

- **Health** reports static findings at refresh. The macOS menu bar count reflects that scan. Checks include command resolution on the Hub PATH, absolute argument paths, environment placeholders, same-name skills, differing MCP definitions, exact opposing always/never instructions across detected global and project files, and locally listed three-part plugin versions. A finding may be intentional. Run connection tests individually only for trusted servers.
- **Profiles** store selected MCP lists in macOS Keychain. Profile names, paths and summary counts stay in the local application state. Switching replaces the complete MCP list at each included path, including servers added since capture. Save a full profile before creating a smaller one. Selecting a destination in Extensions suggests matching profiles. Delete unwanted profiles before uninstalling.
- **Sync** copies compatible standalone MCP definitions, including credentials. Matching destination entries are replaced. Disabled or agent-specific configurations require manual handling. Check the destination, especially before writing to a repository. Use Extensions to copy standalone skills separately.
- **Context** estimates four characters per token from detected instructions, indexed skill summaries and tool definitions from successful tests in the current session. Unknown schemas are excluded. These estimates describe potential size. Actual context use depends on loading behavior, tokenizer and model. Profiles retain estimates at capture.
- **Security** shows configuration hints, including hook sources, commands, possible inline credentials, path arguments and network hosts. These are not runtime permission boundaries. Active configurations and backups may still contain plaintext secrets.
- **History** labels new snapshots and checks the latest known file state for drift. Compare and restore uses the existing digest guard. Revealing a diff can expose credentials. External edits are detected on inspection and do not create snapshots. Restore cannot reverse native CLI side effects.
- **Share** exports selected standalone MCP recipes using only a server name and a scoped package from a plain `npx -y @scope/package` command. Optional exact versions survive the round trip. Review names for privacy. Import accepts version 1 JSON such as `{"version":1,"servers":{"memory":"@modelcontextprotocol/server-memory"}}`. Unpinned packages can change. Verify trust before applying.
