import json, subprocess, sys, threading
from pathlib import Path
from .engine import Engine, write, unique


class API:
    def __init__(self, engine):
        self._e = engine
        self._lock = threading.Lock()

    def call(self, op, data):
        with self._lock:
            try:
                return {"result": self._dispatch(op, data)}
            except Exception as err:
                msg = (
                    str(err)
                    if type(err) == ValueError
                    else "Operation failed. Check permissions, file format and server settings."
                )
                return {"error": msg}

    def _dispatch(self, op, x):
        e = self._e
        if op == "scan":
            return e.scan()
        if op in ("usage", "cleanup"):
            from . import usage

            return usage.scan(e, x) if op == "usage" else usage.plan(e, x)
        if op == "settings":
            for k, v in x.items():
                if k == "projects":
                    if any(
                        not Path(p).is_absolute() or not Path(p).is_dir() for p in v
                    ):
                        raise ValueError("Use existing absolute project paths")
                elif v and (
                    not Path(v).expanduser().is_absolute()
                    or not v.endswith(".toml" if k == "codex" else ".json")
                ):
                    raise ValueError("Check configuration file paths")
            write(e.settings, json.dumps(x).encode())
            e.prefs = x
            return e.scan()
        if op == "restore":
            return e.restore(x)
        if op == "apply":
            e.apply(x)
            return e.scan()
        if op == "extension":
            from .extensions import plan

            return plan(e, x)
        if op == "plan":
            try:
                s = json.loads(x["server"], object_pairs_hook=unique)
            except json.JSONDecodeError:
                raise ValueError("Invalid JSON in server fields")
            return e.plan(x["ids"], x["name"], s, x["action"])
        if op in ("edit", "copy", "test"):
            s = e.server(x["id"], x["name"])
            common = (
                {"command", "args", "env"} if "command" in s else {"url", "headers"}
            )
            if op == "edit":
                return {k: v for k, v in s.items() if k in common}
            if s.keys() - common:
                raise ValueError(
                    "Harness-specific fields prevent safe copying or testing"
                )
            if op == "copy":
                return s
            try:
                result = subprocess.run(
                    [sys.executable, "-I", "-m", "agenting_hub.probe"],
                    input=json.dumps(s),
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=22,
                )
                if result.returncode:
                    raise ValueError(
                        "MCP handshake failed. Check command, endpoint and credentials."
                    )
                return json.loads(result.stdout)
            except subprocess.TimeoutExpired:
                raise ValueError("Connection timed out")


def main():
    if sys.argv[1:] == ["--install-app"]:
        import shlex

        path = Path.home() / "Applications/Agenting Hub.app"
        if path.exists():
            raise SystemExit(f"Launcher already exists at {path}")
        path.parent.mkdir(exist_ok=True)
        cmd = shlex.join(
            [sys.executable, "-I", "-c", "from agenting_hub import main; main()"]
        )
        source = "do shell script " + json.dumps(
            'export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"; '
            + cmd
            + " </dev/null >/dev/null 2>&1 &",
            ensure_ascii=False,
        )
        subprocess.run(
            ["/usr/bin/osacompile", "-o", str(path), "-e", source], check=True
        )
        print(path)
        return
    import webview

    base = Path(__file__).parent
    state = Path.home() / "Library/Application Support/Agenting Hub"
    html = (
        (base / "index.html")
        .read_text()
        .replace("/*SCRIPT*/", (base / "ui.js").read_text())
    )
    webview.create_window(
        "Agenting Hub",
        html=html,
        js_api=API(Engine(Path.home(), state)),
        width=1120,
        height=760,
        min_size=(880, 580),
    )
    webview.start()
