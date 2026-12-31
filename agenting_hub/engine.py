import hashlib, json, os, re, shutil, tempfile, time, uuid
from dataclasses import dataclass
from pathlib import Path
import tomlkit, yaml
from urllib.parse import urlsplit


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return dict(pairs)


def obj(value):
    if not isinstance(value, dict):
        raise ValueError("Expected an object")
    return value


def validate(s):
    obj(s)
    local = "command" in s
    if local == ("url" in s):
        raise ValueError("Specify exactly one command or URL")
    if local:
        if not isinstance(s["command"], str) or not s["command"].strip():
            raise ValueError("Command required")
        if not isinstance(s.get("args", []), list) or not all(
            isinstance(x, str) for x in s.get("args", [])
        ):
            raise ValueError("Arguments must be a list of strings")
    else:
        u = urlsplit(s["url"])
        if (
            u.scheme not in ("http", "https")
            or not u.hostname
            or u.username is not None
        ):
            raise ValueError("Enter an HTTP(S) URL without embedded credentials")
    for k in ("env", "headers", "http_headers"):
        if not all(isinstance(v, str) for v in obj(s.get(k, {})).values()):
            raise ValueError("Environment and header values must be strings")
    return s


@dataclass(frozen=True)
class Adapter:
    name: str
    cli: str
    folder: str
    filename: str
    key: str = "mcpServers"
    project_file: str = ""

    def path(self, root, project=False):
        return root / (
            self.project_file if project and self.project_file else self.filename
        )

    def parse(self, data):
        if data is None:
            return tomlkit.document() if self.key == "mcp_servers" else {}
        d = (
            tomlkit.parse(data.decode())
            if self.key == "mcp_servers"
            else json.loads(data, object_pairs_hook=unique)
        )
        obj(obj(d).get(self.key, {}))
        return d

    def dump(self, d):
        raw = (
            tomlkit.dumps(d)
            if self.key == "mcp_servers"
            else json.dumps(d, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        ).encode()
        if self.parse(raw) != d:
            raise ValueError("Configuration did not round-trip")
        return raw

    def remove_server(self, d, name):
        group = d[self.key]
        del group[name]
        # TOML omits an implicit parent when its last subtable disappears.
        if (
            not group
            and isinstance(group, tomlkit.items.Table)
            and group.is_super_table()
        ):
            del d[self.key]

    def encode(self, s):
        validate(s)
        out = dict(s)
        if self.cli == "codex" and "headers" in out:
            out["http_headers"] = out.pop("headers")
        if self.cli == "claude":
            out["type"] = "stdio" if "command" in out else "http"
        return out

    def extensions(self, root, project):
        folder = root / self.folder
        paths = [folder / "skills"]
        if self.cli == "codex":
            paths.append(root / ".agents/skills")
        for base in paths:
            for p in base.glob("*/SKILL.md"):
                desc = ""
                try:
                    parts = p.read_text()[:16384].split("---", 2)
                    if len(parts) == 3 and not parts[0].strip():
                        desc = str(
                            obj(yaml.safe_load(parts[1])).get("description", "")
                        )[:220]
                except Exception:
                    pass
                yield "Skill", p.parent.name, p, desc, ""
        for p in (folder / "plugins").glob("*/.*/plugin.json"):
            meta = obj(json.loads(p.read_bytes()))
            yield (
                "Plugin",
                meta.get("name", p.parents[1].name),
                p,
                meta.get("description", ""),
                meta.get("version", ""),
            )


ADAPTERS = [
    Adapter("Codex", "codex", ".codex", ".codex/config.toml", "mcp_servers"),
    Adapter(
        "Claude Code", "claude", ".claude", ".claude.json", project_file=".mcp.json"
    ),
    Adapter("Cursor", "cursor", ".cursor", ".cursor/mcp.json"),
]


def read(path):
    if path.is_symlink():
        raise ValueError("Symlinked configuration")
    return path.read_bytes() if path.exists() else None


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if data is None:
        path.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


class Engine:
    def __init__(self, home, state):
        self.home, self.state = home, state
        self.settings = state / "settings.json"
        self.prefs = json.loads(read(self.settings) or b"{}")
        self.pending = None

    def scan(self):
        from .extensions import discover, marketplaces

        self.usage = self.pending = self.cleanup_guard = None
        self.listings = marketplaces(self.home)
        self.locations = {}
        self.targets = {}
        rows, targets, issues = [], [], []
        for project in [""] + self.prefs.get("projects", []):
            root = Path(project) if project else self.home
            for a in ADAPTERS:
                path = a.path(root, bool(project))
                if not project:
                    override = self.prefs.get(a.cli)
                    if override:
                        path = Path(override).expanduser()
                    elif a.cli == "codex" and os.getenv("CODEX_HOME"):
                        path = Path(os.environ["CODEX_HOME"]) / "config.toml"
                i = str(len(targets))
                cli = shutil.which(a.cli)
                app = Path("/Applications") / (a.name + ".app")
                binary = cli or (str(app) if app.exists() else "")
                t = dict(
                    id=i,
                    name=a.name,
                    scope=project or "Global",
                    path=str(path),
                    binary=binary,
                    found=bool(binary or path.exists() or (root / a.folder).exists()),
                )
                targets.append(t)
                self.locations[i] = (a, root)

                def add(kind, name, p, desc="", version="", status="Unknown", **extra):
                    rows.append(
                        dict(
                            id=i,
                            kind=kind,
                            name=str(name),
                            path=str(p),
                            desc=str(desc),
                            version=str(version),
                            status=status,
                            **extra,
                        )
                    )

                try:
                    raw = read(path)
                    d = a.parse(raw)
                    self.targets[i] = (a, path, raw, d)
                    for n, s in d.get(a.key, {}).items():
                        obj(s)
                        add(
                            "MCP",
                            n,
                            path,
                            "Remote HTTP" if "url" in s else "Local process",
                            status="Disabled"
                            if s.get("enabled") is False
                            else "Configured",
                        )
                    if a.cli == "codex":
                        for n, s in d.get("plugins", {}).items():
                            add(
                                "Plugin",
                                n,
                                path,
                                owner=n,
                                status="Disabled"
                                if s.get("enabled") is False
                                else "Configured",
                            )
                except Exception:
                    issues.append(f"Check configuration for {a.name} • {path}")
                try:
                    for item in a.extensions(root, project):
                        add(*item, standalone=item[0] == "Skill")
                    discover(self, a, root, project, add)
                except Exception:
                    issues.append(
                        f"Check configuration or extension metadata for {a.name} • {path}"
                    )
                t["valid"] = i in self.targets
        self.inventory = rows
        catalogue = [
            dict(
                name=n,
                kind="LSP" if info.get("lspServers") else "Plugin",
                desc=str(info.get("description", ""))[:300],
                source=str(
                    info.get("homepage") or info.get("repository") or n.split("@")[-1]
                ),
            )
            for n, info in self.listings.items()
        ]
        backups = sorted(
            [p.name for p in self.state.glob("*/manifest.json") for p in [p.parent]],
            reverse=True,
        )
        from .control import inspect, profiles

        findings, instruction_issues = inspect(self, targets)
        return dict(
            findings=findings,
            profiles=profiles(self),
            rows=rows,
            catalogue=catalogue,
            targets=targets,
            issues=issues + instruction_issues,
            prefs=self.prefs,
            backups=backups,
        )

    def server(self, i, n):
        a, _, _, d = self.targets[i]
        s = dict(d[a.key][n])
        if s.pop("type", None) not in (None, "http", "stdio"):
            raise ValueError("Unsupported transport")
        if "http_headers" in s:
            s["headers"] = s.pop("http_headers")
        return validate(s)

    def plan(self, ids, name, server, action):
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("Choose distinct destinations")
        if action == "install" and not re.fullmatch(r"[\w.-]+", name):
            raise ValueError("Use letters, digits, dots, hyphens or underscores")
        changes = {}
        for i in ids:
            a, p, raw, _ = self.targets[i]
            if p.resolve() in changes:
                raise ValueError("Duplicate file")
            d = a.parse(raw)
            if a.key not in d:
                d[a.key] = {}
            group = d[a.key]
            if action == "remove":
                a.remove_server(d, name)
            else:
                if action == "install" and name in group:
                    raise ValueError("Server already exists")
                if action == "edit":
                    original = self.server(i, name)
                    if ("url" in original) != ("url" in server):
                        raise ValueError("Changing transport requires reinstalling")
                    for key in ("command", "args", "env", "url", "headers"):
                        original.pop(key, None)
                    server = {**original, **server}
                group[name] = a.encode(server)
            changes[p.resolve()] = (raw, a.dump(d))
        return self.preview(changes, action + " " + name)

    def preview(self, changes, label, modes=None, native=None, roots=None):
        token = uuid.uuid4().hex
        self.label = label
        self.pending = (token, changes, modes or {}, native, roots or [])
        return dict(token=token, label=label, files=[str(p) for p in changes])

    def restore(self, key):
        if not re.fullmatch(r"[0-9-]+", key):
            raise ValueError("Invalid backup")
        folder = self.state / key
        changes = {}
        for j, (path, h, exists) in enumerate(
            json.loads((folder / "manifest.json").read_bytes())
        ):
            p = Path(path)
            raw = read(p)
            if digest(raw) != h:
                raise ValueError(
                    "File changed since this backup. Restore the newest change first."
                )
            changes[p] = (raw, (folder / str(j)).read_bytes() if exists else None)
        roots = [Path(p) for p in json.loads(read(folder / "roots.json") or b"[]")]
        modes = json.loads(read(folder / "modes.json") or b"{}")
        result = self.preview(
            changes,
            "Restore " + key,
            {Path(k): v for k, v in modes.items()},
            roots=roots,
        )
        if (folder / "paths.json").exists():
            result["warning"] = (
                "Only the settings and registry snapshot will be restored. Plugin caches and external files may require reinstallation."
            )
        return result

    def apply(self, token):
        if not self.pending or self.pending[0] != token:
            raise ValueError("Preview expired")
        from .usage import recheck

        recheck(self, token)
        _, changes, modes, native, roots = self.pending
        self.pending = None
        folder = self.state / (
            time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns())
        )
        folder.mkdir(mode=0o700, parents=True)
        write(folder / "label", self.label.encode())
        if native:
            from .extensions import execute_native

            return execute_native(folder, native)
        from .extensions import safe_path

        for p in changes:
            safe_path(p)
        write(folder / "roots.json", json.dumps(list(map(str, roots))).encode())
        old_modes = {
            str(p): p.stat().st_mode & 0o700
            for p, (before, _) in changes.items()
            if before is not None
        }
        write(folder / "modes.json", json.dumps(old_modes).encode())
        manifest = []
        for j, (p, (before, after)) in enumerate(changes.items()):
            if read(p) != before:
                raise ValueError("Configuration changed. Refresh and retry.")
            if before is not None:
                write(folder / str(j), before)
            manifest.append((str(p), digest(after), before is not None))
        write(folder / "manifest.json", json.dumps(manifest).encode())
        done = []
        try:
            for p, (before, after) in changes.items():
                if read(p) != before:
                    raise ValueError("Concurrent modification")
                write(p, after)
                done.append(p)
                if after is not None and (p in modes or str(p) in old_modes):
                    p.chmod(modes.get(p, old_modes.get(str(p))) | 0o600)
        except Exception:
            for p in reversed(done):
                if read(p) == changes[p][1]:
                    write(p, changes[p][0])
                    if str(p) in old_modes:
                        p.chmod(old_modes[str(p)] | 0o600)
            raise
        for root in roots:
            for directory in sorted(
                {
                    parent
                    for path in changes
                    for parent in path.parents
                    if parent == root or root in parent.parents
                },
                key=lambda path: len(path.parts),
                reverse=True,
            ):
                try:
                    directory.rmdir()
                except OSError:
                    pass
