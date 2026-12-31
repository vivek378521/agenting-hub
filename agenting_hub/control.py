"""Local diagnostics and reviewed MCP configuration batches."""

import json, os, re, shutil, uuid
from pathlib import Path
from urllib.parse import urlsplit
from .engine import read, write, obj, digest


def estimate(text):
    return (len(text) + 3) // 4


def portable(e, i, n):
    s = e.server(i, n)
    if s.pop("enabled", True) is not True or s.keys() - (
        {"command", "args", "env"} if "command" in s else {"url", "headers"}
    ):
        raise ValueError("Disabled or agent-specific settings require manual review")
    a, _, _, d = e.targets[i]
    raw = d[a.key][n]
    if raw.get("type", "stdio" if "command" in s else "http") != (
        "stdio" if "command" in s else "http"
    ) or ("headers" in raw and "http_headers" in raw):
        raise ValueError("Ambiguous transport")
    return s


def recipe(s, n):
    args = s.get("args", [])
    return (
        s.get("command") == "npx"
        and not s.keys() - {"command", "args"}
        and len(args) == 2
        and args[0] == "-y"
        and re.fullmatch(r"@[\w.-]+/[\w.-]+(?:@\d+\.\d+\.\d+)?", args[1])
        and re.fullmatch(r"[\w.-]+", n)
    )


def inspect(e, targets):
    findings = []
    groups = {}
    fingerprints = {}
    for j, r in enumerate(e.inventory):
        i, n, k = r["id"], r["name"], r["kind"]

        def issue(msg, j=j):
            findings.append(dict(index=j, message=msg))

        if k == "Skill":
            r["tokens"] = estimate(n + " " + r["desc"])
            if r.get("standalone"):
                groups.setdefault((k, n.casefold()), []).append(j)
        if k == "Plugin":
            v = str(e.listings.get(n, {}).get("version", ""))
            if all(
                re.fullmatch(r"\d+(\.\d+){2}", x) for x in (v, r["version"])
            ) and tuple(map(int, v.split("."))) > tuple(
                map(int, r["version"].split("."))
            ):
                issue("Update available in local marketplace · " + v)
        if k != "MCP" or r.get("owner"):
            continue
        try:
            s = e.server(i, n)
            fingerprint = digest(json.dumps(s, sort_keys=True).encode())
            fingerprints[j] = fingerprint
            groups.setdefault((k, n), []).append(j)
            if fingerprint in getattr(e, "schemas", {}):
                r["tokens"] = e.schemas[fingerprint]
            risks = []
            if "command" in s:
                cmd = s["command"]
                risks.append("Runs " + cmd)
                if not shutil.which(cmd):
                    issue("Command unavailable on Hub’s PATH. Check executable.")
                for arg in s.get("args", []):
                    if arg.startswith("/"):
                        risks.append("Path argument · " + arg)
                        if not Path(arg).exists():
                            issue("Absolute argument path missing. Check arguments.")
            else:
                u = urlsplit(s["url"])
                risks.append("Connects to " + u.hostname)
                if u.scheme == "http":
                    issue("Unencrypted HTTP. Check endpoint.")
                if u.query:
                    risks.append("URL has query parameters")
            if s.get("env") or s.get("headers"):
                risks.append(
                    "Inline environment or header values · possible plaintext credentials"
                )
            for key in set(re.findall(r"\$\{([A-Za-z_]\w*)\}", json.dumps(s))) | set(
                s.get("env_vars", []) if isinstance(s.get("env_vars"), list) else []
            ):
                if key not in os.environ:
                    issue("Missing in Hub environment · " + key)
            r["access"] = risks
            try:
                portable(e, i, n)
                r["portable"] = True
                r["shareable"] = bool(recipe(s, n))
            except ValueError:
                pass
        except Exception:
            issue("Unsupported or malformed MCP configuration. Inspect source file.")
    for (kind, name), indices in groups.items():
        if len(indices) < 2:
            continue
        if kind == "Skill":
            findings.append(
                dict(
                    index=indices[0],
                    message=f"Same skill name in {len(indices)} locations. Compare before removing.",
                    related=indices,
                )
            )
        elif len({fingerprints[j] for j in indices}) > 1:
            findings.append(
                dict(
                    index=indices[0],
                    message="MCP settings differ across destinations. Check scope before syncing.",
                    related=indices,
                )
            )
    instruction_issues = []
    rules = {}
    for t in targets:
        a, root = e.locations[t["id"]]
        path = (
            root
            / {"codex": "AGENTS.md", "claude": "CLAUDE.md", "cursor": ".cursorrules"}[
                a.cli
            ]
        )
        if t["scope"] == "Global":
            path = root / a.folder / path.name
        try:
            if path.is_file() and not path.is_symlink():
                text = path.read_text()
                t["instructions"] = estimate(text)
                for verb, rule in re.findall(
                    r"(?im)^\s*[-*]?\s*(always|never) +([^\n]+)", text
                ):
                    key = (a.cli, rule.lower().strip(" ."))
                    if key in rules and rules[key][0] != verb.lower():
                        instruction_issues.append(
                            f"Possible always/never conflict · {rules[key][1]} and {path}"
                        )
                    if t["scope"] == "Global":
                        rules[key] = (verb.lower(), path)
                t["instructionPath"] = str(path)
        except (OSError, UnicodeError):
            pass
    return findings, instruction_issues


def vault(key, action, data=None):
    import Security as S

    query = {
        S.kSecClass: S.kSecClassGenericPassword,
        S.kSecAttrService: "Agenting Hub profiles",
        S.kSecAttrAccount: key,
    }
    if action == "save":
        query[S.kSecValueData] = json.dumps(data).encode()
        status, _ = S.SecItemAdd(query, None)
    elif action == "delete":
        status = S.SecItemDelete(query)
    else:
        query[S.kSecReturnData] = True
        status, value = S.SecItemCopyMatching(query, None)
        if status == 0:
            return json.loads(bytes(value))
    if status:
        raise ValueError("Profile unavailable. Check login Keychain access.")


def profiles(e):
    return json.loads(read(e.state / "profiles.json") or b"[]")


def profile(e, x):
    entries = profiles(e)
    if x["action"] == "save":
        name = x["name"].strip()
        if not name or any(p["name"] == name for p in entries):
            raise ValueError("Choose a unique profile name")
        snapshot = {}
        measured = []
        for i, names in x["selection"].items():
            a, p, _, d = e.targets[i]
            if str(p) in snapshot:
                raise ValueError("Duplicate destination")
            measured.extend(
                r.get("tokens")
                for r in e.inventory
                if r["id"] == i
                and r["kind"] == "MCP"
                and not r.get("owner")
                and r["name"] in names
                and r["status"] != "Disabled"
            )
            snapshot[str(p)] = {n: d[a.key][n] for n in names}
        if not snapshot:
            raise ValueError("Select at least one destination")
        key = uuid.uuid4().hex
        vault(key, "save", snapshot)
        entries.append(
            dict(
                name=name,
                key=key,
                paths=list(snapshot),
                tokens=sum(v or 0 for v in measured),
                unknown=measured.count(None),
                count=sum(map(len, snapshot.values())),
            )
        )
    else:
        entry = next(p for p in entries if p["key"] == x["key"])
        if x["action"] == "activate":
            snapshot = vault(entry["key"], "load")
            ids = {str(p): i for i, (_, p, _, _) in e.targets.items()}
            if not snapshot.keys() <= ids.keys():
                raise ValueError("Restore the original destinations in Settings first")
            return batch(
                e,
                {ids[p]: v for p, v in snapshot.items()},
                "Activate " + entry["name"],
                True,
            )
        if x["action"] != "delete":
            raise ValueError("Unknown profile operation")
        vault(entry["key"], "delete")
        entries.remove(entry)
    write(e.state / "profiles.json", json.dumps(entries).encode())
    return entries


def batch(e, updates, label, replace=False):
    changes = {}
    summary = []
    for i, servers in updates.items():
        a, p, raw, old = e.targets[i]
        d = a.parse(raw)
        before = old.get(a.key, {})
        after = (
            servers
            if replace
            else {**before, **{n: a.encode(s) for n, s in servers.items()}}
        )
        if before == after:
            continue
        if p.resolve() in changes:
            raise ValueError("Duplicate configuration file")
        summary.append(str(p))
        for n in sorted(set(before) | set(after)):
            if n not in after:
                summary.append("− Remove " + n)
            elif after[n] != before.get(n):
                s = obj(after[n])
                summary.append(
                    ("~ Replace " if n in before else "+ Add ")
                    + n
                    + "  "
                    + json.dumps(
                        {
                            k: v
                            if k not in ("env", "headers", "http_headers")
                            else list(v)
                            for k, v in s.items()
                        },
                        ensure_ascii=False,
                    )
                )
        if replace:
            d[a.key] = after
        else:
            if a.key not in d:
                d[a.key] = {}
            for n in servers:
                d[a.key][n] = after[n]
        changes[p.resolve()] = (raw, a.dump(d))
    if not changes:
        raise ValueError("No configuration changes needed")
    result = e.preview(changes, label)
    result["warning"] = "\n".join(summary)
    return result


def sync(e, x):
    updates = {}
    for source, n, targets in x["items"]:
        s = portable(e, source, n)
        for i in targets:
            if i == source:
                continue
            a, _, _, d = e.targets[i]
            if n in d.get(a.key, {}):
                portable(e, i, n)
            group = updates.setdefault(i, {})
            if n in group:
                raise ValueError("Choose one source per server")
            group[n] = s
    return batch(e, updates, "Sync MCP servers")


def history(e, keys):
    events = []
    seen = set()
    for key in keys:
        if not re.fullmatch("[0-9-]+", key):
            continue
        folder = e.state / key
        try:
            files = json.loads(read(folder / "manifest.json"))
            paths = []
            for path, h, _ in files:
                status = ""
                if path not in seen:
                    seen.add(path)
                    try:
                        if digest(read(Path(path))) != h:
                            status = " · changed since snapshot"
                    except (ValueError, OSError):
                        status = " · inaccessible"
                paths.append(path + status)
            events.append(
                dict(
                    key=key,
                    label=(
                        read(folder / "label") or b"Configuration snapshot"
                    ).decode(),
                    files=paths,
                    native=(folder / "paths.json").exists(),
                )
            )
        except Exception:
            continue
    return events


def import_setup(e, x):
    from .engine import unique

    try:
        manifest = json.loads(x["text"], object_pairs_hook=unique)
    except json.JSONDecodeError:
        raise ValueError("Expected agenting.json")
    if set(obj(manifest)) != {"version", "servers"} or manifest["version"] != 1:
        raise ValueError("Expected version 1 and servers")
    servers = {}
    for n, recipe in obj(manifest["servers"]).items():
        if (
            not re.fullmatch(r"[\w.-]+", n)
            or not isinstance(recipe, str)
            or not re.fullmatch(r"@[\w.-]+/[\w.-]+(?:@\d+\.\d+\.\d+)?", recipe)
        ):
            raise ValueError(
                "Only named scoped npm packages with optional exact versions are supported"
            )
        servers[n] = {"command": "npx", "args": ["-y", recipe]}
    for i in x["ids"]:
        a, _, _, d = e.targets[i]
        if set(servers) & set(d.get(a.key, {})):
            raise ValueError(
                "Name already installed. Choose another destination or rename it."
            )
    return batch(e, {i: servers for i in x["ids"]}, "Import agenting.json")


def menu_status(count):
    """Called on the Cocoa main thread after a desktop scan."""
    import AppKit

    if not hasattr(menu_status, "item"):
        menu_status.item = AppKit.NSStatusBar.systemStatusBar().statusItemWithLength_(
            AppKit.NSVariableStatusItemLength
        )
    button = menu_status.item.button()
    button.setTitle_("AH " + (str(count) if count else "✓"))
    button.setToolTip_(f"Agenting Hub · {count} findings at last refresh")
