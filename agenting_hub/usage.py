"""Read local tool events on demand. Never retain prompts, arguments or tool output."""

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
import json, os, time, uuid

from .extensions import skill_files
from .engine import read

DAY = 86400


def calls(record):
    payload = record.get("payload", {})
    if isinstance(payload, dict) and payload.get("type") in (
        "function_call",
        "custom_tool_call",
    ):
        name = payload.get("name", "")
        args = payload.get("arguments", {})
        if isinstance(args, str) and name in (
            "Skill",
            "Read",
            "read_file",
            "CallMcpTool",
            "use_skill",
            "read_skill",
        ):
            args = json.loads(args)
        yield name, args if isinstance(args, dict) else {}
    message = record.get("message")
    if (
        not isinstance(message, dict)
        or record.get("role", message.get("role", record.get("type"))) != "assistant"
    ):
        return
    content = message.get("content", [])
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield block.get("name", ""), block.get("input") or {}


def matches(name, args, servers, skills):
    if name.startswith("mcp__"):
        for server in servers:
            if name.startswith("mcp__" + server + "__"):
                yield "MCP", server
    elif name == "CallMcpTool":
        yield "MCP", args.get("server", args.get("serverName"))
    elif name in ("Skill", "use_skill", "read_skill"):
        yield "Skill", args.get("skill", args.get("name"))
    elif name in ("Read", "read_file"):
        path = Path(args.get("file_path") or args.get("path") or "")
        if path.name == "SKILL.md":
            yield "Skill", path.parent.name
    elif name in ("exec_command", "shell", "shell_command", "Bash", "apply_patch"):
        # An indirect reference can protect a skill but cannot establish last use.
        text = str(args)
        if "SKILL.md" in text:
            for skill in skills:
                if "/" + skill + "/SKILL.md" in text:
                    yield "Reference", skill


def history(paths, servers, skills):
    last = {}
    undated = set()
    broken = False
    count = 0
    for base in paths:
        if not base.exists():
            continue

        def fail(error):
            raise error

        try:
            for folder, _, names in os.walk(base, onerror=fail):
                for filename in names:
                    if not filename.endswith(".jsonl"):
                        continue
                    p = Path(folder) / filename
                    if p.is_symlink() or not p.is_file():
                        broken = True
                        continue
                    with p.open("rb") as stream:
                        count += 1
                        for line in stream:
                            if not any(
                                b in line
                                for b in (
                                    b"tool_use",
                                    b"function_call",
                                    b"custom_tool_call",
                                )
                            ):
                                continue
                            try:
                                record = json.loads(line)
                                for name, args in calls(record):
                                    for kind, item in matches(
                                        name, args, servers, skills
                                    ):
                                        key = (
                                            "Skill" if kind == "Reference" else kind,
                                            item,
                                        )
                                        if item not in (
                                            servers if kind == "MCP" else skills
                                        ):
                                            continue
                                        try:
                                            stamp = datetime.fromisoformat(
                                                record["timestamp"]
                                            )
                                            if (
                                                stamp.tzinfo is None
                                                or kind == "Reference"
                                            ):
                                                raise ValueError
                                            last[key] = max(
                                                last.get(key, 0), stamp.timestamp()
                                            )
                                        except (KeyError, TypeError, ValueError):
                                            undated.add(key)
                            except (
                                ValueError,
                                TypeError,
                                AttributeError,
                                OverflowError,
                            ):
                                broken = True
        except OSError:
            broken = True
    return last, undated, broken, count


def report(e, days):
    if type(days) is not int or not 1 <= days <= 3650:
        raise ValueError("Choose a whole number between 1 and 3650 days.")
    now = time.time()
    by_cli = defaultdict(list)
    for i, r in enumerate(e.inventory):
        if r["kind"] in ("Skill", "MCP"):
            by_cli[e.locations[r["id"]][0].cli].append((i, r))
    codex = Path(os.environ.get("CODEX_HOME", e.home / ".codex"))
    paths = {
        "codex": [codex / "sessions", codex / "archived_sessions"],
        "claude": [e.home / ".claude/projects"],
        "cursor": [e.home / ".cursor/projects"],
    }
    results = []
    scanned = 0
    for cli, items in by_cli.items():
        counts = Counter((r["kind"], r["name"]) for _, r in items)
        servers = {name for kind, name in counts if kind == "MCP"}
        skills = {name for kind, name in counts if kind == "Skill"}
        last, undated, broken, n = history(paths[cli], servers, skills)
        scanned += n
        for i, r in items:
            if r.get("owner"):
                continue
            key = r["kind"], r["name"]
            stamp = last.get(key)
            age = int((now - stamp) // DAY) if stamp else None
            reason = ""
            if broken:
                reason = "Incomplete history"
            elif counts[key] != 1:
                reason = "Ambiguous name"
            elif key in undated:
                reason = "Unverified activity"
            elif age is None:
                reason = "No recorded use"
            elif age < days:
                reason = "Recent activity"
            elif r["kind"] == "Skill":
                try:
                    folder = Path(r["path"]).parent
                    files = skill_files(folder)
                    if any(
                        (folder / f).stat().st_mtime > now - days * DAY for f in files
                    ):
                        reason = "Recently changed"
                except (OSError, ValueError):
                    reason = "Manual review"
            results.append(dict(index=i, age=age, reason=reason, last=stamp))
    return dict(days=days, items=results, scanned=scanned)


def scan(e, days):
    result = report(e, days)
    result["token"] = uuid.uuid4().hex
    e.usage = result
    return result


def plan(e, x):
    result = getattr(e, "usage", None)
    if not result or result["token"] != x["token"]:
        raise ValueError("Scan again before reviewing changes.")
    ids = x["indices"]
    allowed = {r["index"] for r in result["items"] if not r["reason"]}
    if (
        not ids
        or any(type(i) != int for i in ids)
        or len(set(ids)) != len(ids)
        or not set(ids) <= allowed
    ):
        raise ValueError("Select only eligible extensions.")
    changes = {}
    roots = []
    groups = defaultdict(list)
    for i in ids:
        row = e.inventory[i]
        if row["kind"] == "Skill":
            folder = Path(row["path"]).parent
            roots.append(folder)
            for rel, data in skill_files(folder).items():
                changes[folder / rel] = (data, None)
        else:
            groups[row["id"]].append(row["name"])
    for target, names in groups.items():
        a, path, raw, _ = e.targets[target]
        if path in changes or read(path) != raw:
            raise ValueError("Conflicting configuration. Refresh and scan again.")
        doc = a.parse(raw)
        for name in names:
            a.remove_server(doc, name)
        changes[path] = (raw, a.dump(doc))
    preview = e.preview(changes, "Remove inactive extensions", roots=roots)
    e.cleanup_guard = (preview["token"], result["days"], set(ids))
    return preview


def recheck(e, token):
    guard = getattr(e, "cleanup_guard", None)
    if not guard or guard[0] != token:
        return
    _, days, ids = guard
    eligible = {r["index"] for r in report(e, days)["items"] if not r["reason"]}
    if not ids <= eligible:
        raise ValueError("Activity changed. Nothing was removed. Run a new scan.")
