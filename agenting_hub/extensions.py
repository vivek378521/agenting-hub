"""Harness-specific discovery and operations. Never execute commands from metadata."""

import json, os, re, shutil, subprocess, shlex
from pathlib import Path
from .engine import read, write, unique, digest


def metadata(p):
    data = json.loads(read(p) or b"{}", object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("Invalid extension metadata")
    return data


def marketplaces(home):
    listings = {}
    for p in (home / ".claude/plugins/marketplaces").glob(
        "*/.claude-plugin/marketplace.json"
    ):
        try:
            market = metadata(p)
            for plugin in market["plugins"]:
                name = plugin["name"] + "@" + market["name"]
                listings[name] = plugin
        except (OSError, KeyError, ValueError, TypeError):
            continue
    return listings


def components(folder, listing):
    meta = {**listing, **metadata(folder / ".claude-plugin/plugin.json")}
    servers = meta.get("lspServers") or metadata(folder / ".lsp.json")
    if isinstance(servers, dict):
        for n, s in servers.items():
            yield "LSP", n, str(s.get("command", "")) if isinstance(s, dict) else ""
    elif servers:
        yield "LSP", folder.name, "Custom language server manifest"
    for kind, pattern in [
        ("Skill", "skills/*/SKILL.md"),
        ("Command", "commands/*.md"),
        ("Agent", "agents/*.md"),
    ]:
        for f in folder.glob(pattern):
            yield kind, f.parent.name if kind == "Skill" else f.stem, ""
    hooks = meta.get("hooks") or metadata(folder / "hooks/hooks.json")
    if isinstance(hooks, dict):
        for event in hooks.get("hooks", hooks):
            yield "Hook", event, ""
    elif hooks:
        yield "Hook", "Plugin hooks", ""
    mcp = meta.get("mcpServers") or metadata(folder / ".mcp.json")
    if isinstance(mcp, dict):
        for server in mcp.get("mcpServers", mcp):
            yield "MCP", server, "Bundled server"


def discover(engine, a, root, project, add):
    base = root / a.folder
    for kind, pattern in [("Command", "commands/*.md"), ("Agent", "agents/*.md")]:
        for p in base.glob(pattern):
            add(kind, p.stem, p, standalone=True)
    if a.cli == "cursor":
        for p in (base / "rules").glob("*.mdc"):
            add("Rule", p.stem, p, standalone=True)
    if a.cli == "claude":
        settings = metadata(base / "settings.json")
        local = metadata(base / "settings.local.json") if project else {}
        for cfg, filename in [
            (settings, "settings.json"),
            (local, "settings.local.json"),
        ]:
            for event, rules in cfg.get("hooks", {}).items():
                add(
                    "Hook",
                    event,
                    base / filename,
                    f"{len(rules)} rule groups",
                    standalone=True,
                )
        registry = engine.home / ".claude/plugins/installed_plugins.json"
        for n, items in metadata(registry).get("plugins", {}).items():
            for entry in items:
                scope = entry.get("scope", "user")
                if project:
                    if scope not in ("project", "local") or entry.get(
                        "projectPath"
                    ) != str(root):
                        continue
                elif scope in ("project", "local"):
                    continue
                folder = Path(entry.get("installPath", ""))
                controls = local if scope == "local" else settings
                status = {True: "Enabled", False: "Disabled"}.get(
                    controls.get("enabledPlugins", {}).get(n), "Configured"
                )
                info = engine.listings.get(n, {})
                attrs = dict(owner=n, pluginScope=scope, status=status)
                add(
                    "Plugin",
                    n,
                    registry,
                    info.get("description", ""),
                    entry.get("version", ""),
                    **attrs,
                )
                if folder.is_absolute() and folder.is_dir():
                    for kind, name, detail in components(folder, info):
                        add(
                            kind,
                            name,
                            folder,
                            " · ".join(filter(None, [n, detail])),
                            **attrs,
                        )
    if a.cli in ("cursor", "codex"):
        for event, rules in metadata(base / "hooks.json").get("hooks", {}).items():
            add(
                "Hook",
                event,
                base / "hooks.json",
                f"{len(rules)} rules",
                standalone=True,
            )


def safe_path(path):
    if (
        not path.is_absolute()
        or ".." in path.parts
        or any(
            p.is_symlink()
            for p in path.parents
            if p not in (Path("/var"), Path("/tmp"))
        )
        or path.is_symlink()
    ):
        raise ValueError(
            "Use an absolute path without symbolic links or parent references"
        )


def skill_files(folder):
    safe_path(folder)
    if not (folder / "SKILL.md").is_file():
        raise ValueError("Choose a skill directory containing SKILL.md")
    files = {}
    size = 0
    for p in folder.rglob("*"):
        if p.is_symlink() or not (p.is_file() or p.is_dir()) or p.name == ".git":
            raise ValueError(
                "Linked files, repositories and special files require manual review"
            )
        if p.is_file():
            size += p.stat().st_size
            if size > 32 * 1024 * 1024 or len(files) >= 1000:
                raise ValueError("Skill exceeds 32 MB or 1000 files")
            files[p.relative_to(folder)] = p.read_bytes()
    if not files[Path("SKILL.md")].decode().strip():
        raise ValueError("SKILL.md is empty")
    return files


def skills(e, x, row):
    action = x["action"]
    folder = Path(row["path"]).parent if row else Path(x["source"]).expanduser()
    if folder.name == "SKILL.md":
        folder = folder.parent
    files = skill_files(folder)
    changes = {}
    modes = {}
    roots = []
    if action == "remove":
        roots.append(folder)
        changes = {folder / k: (v, None) for k, v in files.items()}
    else:
        if not x["ids"] or not re.fullmatch(r"[\w][\w.-]*", folder.name):
            raise ValueError(
                "Select destinations and use a simple skill directory name"
            )
        for i in x["ids"]:
            a, root = e.locations[i]
            dest = (
                root
                / (".agents" if a.cli == "codex" else a.folder)
                / "skills"
                / folder.name
            )
            safe_path(dest)
            if dest == folder or dest in folder.parents or folder in dest.parents:
                raise ValueError("Source and destination overlap")
            roots.append(dest)
            existing = (
                skill_files(dest)
                if dest.exists()
                and any(p.is_file() or p.is_symlink() for p in dest.rglob("*"))
                else {}
            )
            if existing and not x.get("replace"):
                raise ValueError(
                    "Skill already installed. Select Replace to update the entire skill."
                )
            for k in files.keys() | existing.keys():
                changes[dest / k] = (existing.get(k), files.get(k))
                if k in files:
                    modes[dest / k] = (folder / k).stat().st_mode & 0o700
    return e.preview(
        changes, action + " skill · " + folder.name, modes=modes, roots=roots
    )


def hook_change(e, p, name, x):
    safe_path(p)
    before = read(p)
    d = json.loads(before or b"{}", object_pairs_hook=unique)
    if not before and p.parent.name == ".cursor":
        d["version"] = 1
    rules = d.setdefault("hooks", {})
    action = x["action"]
    if action == "create":
        if name in rules or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
            raise ValueError("Choose a new harness event name")
    else:
        original = json.dumps(rules[name], indent=2)
        if action == "view":
            return original
        if action == "edit" and original != x["original"]:
            raise ValueError("Hook changed while editing. Refresh and retry.")
    if action == "remove":
        del rules[name]
    else:
        try:
            groups = json.loads(x["text"], object_pairs_hook=unique)
        except json.JSONDecodeError:
            raise ValueError("Expected a JSON array of hook rules")
        if (
            not isinstance(groups, list)
            or not groups
            or not all(isinstance(g, dict) for g in groups)
        ):
            raise ValueError("Provide one or more hook rule objects")
        rules[name] = groups
    after = (json.dumps(d, indent=2, allow_nan=False) + "\n").encode()
    return e.preview({p: (before, after)}, action + " hook event · " + name)


def plan(e, x):
    action = x["action"]
    row = e.inventory[x["index"]] if "index" in x else None
    if action == "create" and row is None:
        a, root = e.locations[x["id"]]
        kind = x["kind"]
        name = x["name"]
        if kind == "Hook":
            return hook_change(
                e,
                root
                / a.folder
                / ("settings.json" if a.cli == "claude" else "hooks.json"),
                name,
                x,
            )
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name) or not x["text"].strip():
            raise ValueError(
                "Provide content and a lowercase name using letters, digits or hyphens"
            )
        if kind == "Skill":
            p = (
                root
                / (".agents" if a.cli == "codex" else a.folder)
                / "skills"
                / name
                / "SKILL.md"
            )
        elif kind in ("Command", "Agent") and a.cli in ("claude", "cursor"):
            p = root / a.folder / (kind.lower() + "s") / (name + ".md")
        elif kind == "Rule" and a.cli == "cursor":
            p = root / a.folder / "rules" / (name + ".mdc")
        else:
            raise ValueError("Unsupported file type for this destination")
        safe_path(p)
        if p.exists():
            raise ValueError("Already installed. Use Edit instead.")
        return e.preview(
            {p: (None, x["text"].encode())}, "Create " + kind + " · " + name
        )
    if action == "skill" and row is None:
        return skills(e, x, None)
    if row:
        a, root = e.locations[row["id"]]
        kind = row["kind"]
        p = Path(row["path"])
        if row.get("standalone"):
            safe_path(p)
            if kind == "Skill" and action in ("remove", "copy"):
                return skills(e, x, row)
            before = read(p)
            if kind == "Hook":
                return hook_change(e, p, row["name"], x)
            if kind in ("Command", "Skill", "Agent", "Rule"):
                if action == "view":
                    return before.decode()
                if action == "edit" and x["original"] != before.decode():
                    raise ValueError("File changed while editing. Refresh and retry.")
                if action == "edit" and x["text"].strip():
                    return e.preview(
                        {p: (before, x["text"].encode())}, "Edit " + row["name"]
                    )
                if action == "remove" and kind != "Skill":
                    return e.preview({p: (before, None)}, "Remove " + row["name"])
            raise ValueError("Unsupported file operation")
        if (
            a.cli == "codex"
            and action in ("enable", "disable")
            and kind in ("MCP", "Plugin")
        ):
            _, path, raw, d = e.targets[row["id"]]
            doc = a.parse(raw)
            doc[a.key if kind == "MCP" else "plugins"][row["name"]]["enabled"] = (
                action == "enable"
            )
            return e.preview({path: (raw, a.dump(doc))}, action + " " + row["name"])
        name = row.get("owner")
        scope = row.get("pluginScope", "user")
    else:
        a, root = e.locations[x["id"]]
        name = x["name"]
        scope = "user" if root == e.home else "project"
        if action != "install":
            raise ValueError("Select an installed plugin")
    if not name or not re.fullmatch(r"[\w][\w.-]*@[\w][\w.-]*", name):
        raise ValueError("Use plugin@marketplace")
    if scope not in ("user", "local", "project"):
        raise ValueError("Managed plugins are read-only")
    binary = shutil.which(a.cli)
    if not binary or not Path(binary).is_absolute():
        raise ValueError("Harness CLI unavailable on PATH")
    if a.cli == "claude":
        if os.getenv("CLAUDE_CONFIG_DIR"):
            raise ValueError("Custom Claude plugin directories are not supported")
        verb = {
            "remove": "uninstall",
            "update": "update",
            "enable": "enable",
            "disable": "disable",
            "install": "install",
        }[action]
        cmd = [binary, "plugin", verb, name, "--scope", scope]
        if action == "remove":
            cmd += ["--keep-data"]
        paths = [
            root / ".claude/settings.json",
            root / ".claude/settings.local.json",
            e.home / ".claude/plugins/installed_plugins.json",
            e.home / ".claude/settings.json",
        ]
    elif a.cli == "codex" and root == e.home:
        if e.prefs.get("codex"):
            raise ValueError("Native commands require the default Codex configuration")
        cmd = [binary, "plugin", {"install": "add", "remove": "remove"}[action], name]
        paths = [e.targets[x.get("id") if not row else row["id"]][1]]
    else:
        raise ValueError("No supported native plugin command for this destination")
    for p in paths:
        safe_path(p)
    snapshot = {p: read(p) for p in paths}
    result = e.preview({}, action + " plugin · " + name, native=(cmd, root, snapshot))
    result.update(
        command=shlex.join(cmd), files=[str(p) for p in snapshot], cwd=str(root)
    )
    return result


def execute_native(folder, native):
    cmd, root, snapshot = native
    for j, (p, raw) in enumerate(snapshot.items()):
        if read(p) != raw:
            raise ValueError("Plugin settings changed. Refresh and retry.")
        if raw is not None:
            write(folder / str(j), raw)
    write(folder / "paths.json", json.dumps(list(map(str, snapshot))).encode())
    try:
        result = subprocess.run(
            cmd,
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
        )
        if result.returncode:
            raise ValueError(
                "Harness command failed. Refresh to inspect plugin status."
            )
    except subprocess.TimeoutExpired:
        raise ValueError("Harness timed out. Refresh to inspect plugin status.")
    finally:
        manifest = [
            (str(p), digest(read(p)), raw is not None) for p, raw in snapshot.items()
        ]
        write(folder / "manifest.json", json.dumps(manifest).encode())
