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
                result = self._dispatch(op, data)
                if (
                    hasattr(self, "_window")
                    and isinstance(result, dict)
                    and "findings" in result
                ):
                    from PyObjCTools.AppHelper import callAfter
                    from .control import menu_status

                    callAfter(
                        menu_status, len(result["findings"]) + len(result["issues"])
                    )
                return {"result": result}
            except Exception as err:
                msg = (
                    str(err)
                    if type(err) == ValueError
                    else "Operation failed. Check permissions, file format and server settings."
                )
                return {"error": msg}

    def _dispatch(self, op, x):
        e = self._e
        from . import control

        if op == "save_recipe":
            import webview

            text = self._dispatch("export", x)
            path = self._window.create_file_dialog(
                webview.FileDialog.SAVE,
                save_filename="agenting.json",
                file_types=("JSON (*.json)",),
            )
            if not path:
                return False
            target = Path(path if isinstance(path, str) else path[0])
            if target.suffix != ".json":
                raise ValueError("Choose a .json filename")
            write(target, text.encode())
            return True
        if op == "import":
            return control.import_setup(e, x)
        if op == "export":
            servers = {}
            for i, n in x:
                s = control.portable(e, i, n)
                args = s.get("args", [])
                if not control.recipe(s, n):
                    raise ValueError(
                        "Only plain npx -y @scope/package recipes can be shared"
                    )
                if n in servers and servers[n] != args[1]:
                    raise ValueError("Conflicting package names")
                servers[n] = args[1]
            if not servers:
                raise ValueError("Select servers to share")
            return json.dumps(dict(version=1, servers=servers), indent=2)
        if op == "profile":
            return control.profile(e, x)
        if op == "sync":
            return control.sync(e, x)
        if op == "history":
            return control.history(e, x)
        if op == "diff":
            import difflib

            if not e.pending or x["token"] != e.pending[0]:
                raise ValueError("Preview expired")
            old, new = e.pending[1][Path(x["path"])]
            if max(len(old or b""), len(new or b"")) > 512000:
                raise ValueError("File too large to display")
            return "\n".join(
                difflib.unified_diff(
                    (old or b"").decode().splitlines(),
                    (new or b"").decode().splitlines(),
                    lineterm="",
                )
            )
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
                info = json.loads(result.stdout)
                if not hasattr(e, "schemas"):
                    e.schemas = {}
                e.schemas[control.digest(json.dumps(s, sort_keys=True).encode())] = (
                    control.estimate(json.dumps(info))
                )
                return [item["name"] for item in info]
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
        .replace(
            "/*SCRIPT*/",
            (base / "ui.js").read_text() + "\n" + (base / "control.js").read_text(),
        )
    )
    api = API(Engine(Path.home(), state))
    api._window = webview.create_window(
        "Agenting Hub",
        html=html,
        js_api=api,
        width=1120,
        height=760,
        min_size=(880, 580),
    )
    webview.start()
