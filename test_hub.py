import json, tempfile, unittest, sys, os
from pathlib import Path
from unittest.mock import patch
from agenting_hub import API, Engine, write


class Hub(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.e = Engine(self.home, self.home / "state")
        self.env = patch.dict(os.environ, {"CODEX_HOME": str(self.home / ".codex")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.codex = self.home / ".codex/config.toml"
        write(self.codex, b'# keep\nmodel = "example"\n')
        self.e.scan()

    def install(self):
        p = self.e.plan(
            list("012"),
            "demo",
            {"url": "https://example.org", "headers": {"X": "value"}},
            "install",
        )
        self.e.apply(p["token"])

    def test_last_codex_server(self):
        base = self.codex.read_bytes()
        for header in (b"", b"[mcp_servers]\n"):
            with self.subTest(header=header):
                original = (
                    base + header + b'[mcp_servers.demo]\nurl="https://example.org"\n'
                )
                write(self.codex, original)
                self.e.scan()
                preview = self.e.plan(["0"], "demo", {}, "remove")
                self.assertEqual(self.codex.read_bytes(), original)
                self.e.apply(preview["token"])
                self.assertEqual(self.codex.read_bytes(), base + header)

    def test_cycle(self):
        original = self.codex.read_bytes()
        self.install()
        scan = self.e.scan()
        self.assertEqual(len(scan["rows"]), 3)
        self.assertIn(original, self.codex.read_bytes())
        self.assertEqual(self.e.server("0", "demo"), self.e.server("1", "demo"))
        self.e.apply(self.e.restore(scan["backups"][0])["token"])
        self.assertEqual(self.codex.read_bytes(), original)
        self.assertFalse((self.home / ".claude.json").exists())

    def test_failure(self):
        def fail(path, data):
            if path.name == ".claude.json":
                raise OSError
            write(path, data)

        before = self.codex.read_bytes()
        with patch("agenting_hub.engine.write", fail), self.assertRaises(OSError):
            self.install()
        self.assertEqual(before, self.codex.read_bytes())

    def test_conflict(self):
        write(self.codex, b"changed=true")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.codex.read_bytes(), b"changed=true")

    def test_local(self):
        script = 'from mcp.server.fastmcp import FastMCP\nm=FastMCP("test")\n@m.tool()\ndef ping()->str: return "ok"\nm.run()'
        p = self.e.plan(
            ["1"],
            "local",
            {"command": sys.executable, "args": ["-c", script]},
            "install",
        )
        self.e.apply(p["token"])
        self.e.scan()
        self.assertEqual(
            API(self.e).call("test", dict(id="1", name="local")), {"result": ["ping"]}
        )

    def test_skill_lifecycle(self):
        from agenting_hub.extensions import plan

        src = self.home / "demo"
        write(src / "SKILL.md", b"# Demo")
        write(src / "scripts/demo.sh", b"echo demo")
        (src / "scripts/demo.sh").chmod(0o700)
        op = plan(self.e, dict(action="skill", source=str(src), ids=["0", "1", "2"]))
        self.assertFalse((self.home / ".agents/skills/demo").exists())
        self.e.apply(op["token"])
        rows = self.e.scan()["rows"]
        self.assertEqual(len(rows), 3)
        dest = self.home / ".claude/skills/demo"
        self.assertTrue(os.access(dest / "scripts/demo.sh", os.X_OK))
        op = plan(self.e, dict(action="remove", index=1))
        self.e.apply(op["token"])
        self.assertFalse(dest.exists())
        self.assertTrue((src / "SKILL.md").exists())
        self.e.apply(self.e.restore(self.e.scan()["backups"][0])["token"])
        self.assertEqual((dest / "SKILL.md").read_bytes(), b"# Demo")
        self.assertTrue(os.access(dest / "scripts/demo.sh", os.X_OK))

    def test_skill_links(self):
        from agenting_hub.extensions import plan

        src = self.home / "demo"
        write(src / "SKILL.md", b"# Demo")
        (src / "secret").symlink_to(self.codex)
        with self.assertRaises(ValueError):
            plan(self.e, dict(action="skill", source=str(src), ids=["0"]))

    def test_plugin(self):
        from agenting_hub.extensions import plan

        base = self.home / ".claude/plugins"
        folder = base / "cache/demo"
        write(folder / "skills/example/SKILL.md", b"# Example")
        write(
            base / "installed_plugins.json",
            json.dumps(
                {
                    "plugins": {
                        "example@local": [{"scope": "user", "installPath": str(folder)}]
                    }
                }
            ).encode(),
        )
        write(
            base / "marketplaces/local/.claude-plugin/marketplace.json",
            json.dumps(
                {
                    "name": "local",
                    "plugins": [
                        {
                            "name": "example",
                            "lspServers": {"swift": {"command": "fake"}},
                        }
                    ],
                }
            ).encode(),
        )
        settings = self.home / ".claude/settings.json"
        write(settings, b'{"enabledPlugins":{"example@local":true}}')
        rows = self.e.scan()["rows"]
        self.assertEqual({r["kind"] for r in rows}, {"Plugin", "Skill", "LSP"})
        self.assertTrue(
            all(
                r["owner"] == "example@local" and r["status"] == "Enabled" for r in rows
            )
        )
        with (
            patch("shutil.which", return_value="/fake/claude"),
            patch("subprocess.run") as run,
        ):
            run.return_value.returncode = 0
            op = plan(self.e, dict(action="remove", index=0))
            run.assert_not_called()
            self.e.apply(op["token"])
            self.assertEqual(
                run.call_args.args[0],
                [
                    "/fake/claude",
                    "plugin",
                    "uninstall",
                    "example@local",
                    "--scope",
                    "user",
                    "--keep-data",
                ],
            )
            self.assertEqual(len(self.e.scan()["backups"]), 1)

    def test_hook(self):
        from agenting_hub.extensions import plan

        settings = self.home / ".claude/settings.json"
        write(settings, b'{"model":"keep","hooks":{"Stop":[],"Start":[]}}')
        self.e.scan()
        self.e.apply(plan(self.e, dict(index=0, action="remove"))["token"])
        self.assertEqual(
            json.loads(settings.read_bytes()), {"model": "keep", "hooks": {"Start": []}}
        )

    def test_edit_conflict(self):
        from agenting_hub.extensions import plan

        self.e.apply(
            plan(
                self.e,
                dict(id="2", kind="Rule", action="create", name="demo", text="# demo"),
            )["token"]
        )
        self.e.scan()
        with self.assertRaises(ValueError):
            plan(self.e, dict(index=0, action="edit", original="stale", text="new"))

    def events(self, days, name, skill=None):
        from datetime import datetime, timezone, timedelta

        event = {
            "timestamp": (
                datetime.now(timezone.utc) - timedelta(days=days)
            ).isoformat(),
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "name": name, "input": {"skill": skill}}
                ]
            },
        }
        write(
            self.home / ".claude/projects/session" / f"{days}-{name}.jsonl",
            json.dumps(event).encode() + b"\n",
        )

    def batch(self):
        from agenting_hub import usage
        import time

        config = self.home / ".claude.json"
        write(
            config,
            json.dumps(
                {
                    "model": "keep",
                    "mcpServers": {
                        k: {"command": "demo"}
                        for k in ["one", "two", "active", "unknown"]
                    },
                }
            ).encode(),
        )
        skill = self.home / ".claude/skills/demo/SKILL.md"
        write(skill, b"# Demo")
        t = time.time() - 90 * 86400
        os.utime(skill, (t, t))
        self.events(80, "Skill", "demo")
        for n in ["one", "two", "active"]:
            self.events(60, "mcp__" + n + "__ping")
        self.events(1, "mcp__active__ping")
        self.e.scan()
        result = usage.scan(self.e, 30)
        eligible = [r["index"] for r in result["items"] if not r["reason"]]
        self.assertEqual(
            {self.e.inventory[i]["name"] for i in eligible}, {"one", "two", "demo"}
        )
        return (
            config,
            skill,
            usage.plan(self.e, dict(token=result["token"], indices=eligible)),
        )

    def test_batch_restore(self):
        config, skill, preview = self.batch()
        original = config.read_bytes()
        self.assertTrue(skill.exists())
        self.assertEqual(len(preview["files"]), 2)
        self.e.apply(preview["token"])
        self.assertFalse(skill.exists())
        self.assertEqual(
            set(json.loads(config.read_bytes())["mcpServers"]), {"active", "unknown"}
        )
        backups = self.e.scan()["backups"]
        self.assertEqual(len(backups), 1)
        self.e.apply(self.e.restore(backups[0])["token"])
        self.assertEqual(config.read_bytes(), original)
        self.assertTrue(skill.exists())

    def test_batch_rechecks_activity(self):
        config, skill, preview = self.batch()
        original = config.read_bytes()
        self.events(0, "mcp__two__query")
        with self.assertRaises(ValueError):
            self.e.apply(preview["token"])
        self.assertTrue(skill.exists())
        self.assertEqual(config.read_bytes(), original)

    def test_protected_activity(self):
        from agenting_hub import usage

        self.batch()
        for days in (0, -2, 3651, 1.5, False):
            with self.assertRaises(ValueError):
                usage.scan(self.e, days)
        result = usage.scan(self.e, 90)
        self.assertTrue(all(i["reason"] for i in result["items"]))
        with self.assertRaises(ValueError):
            usage.plan(self.e, dict(token=result["token"], indices=[0]))

    def test_mixed_history(self):
        from agenting_hub import usage

        self.install()
        self.e.scan()
        record = {
            "timestamp": "2020-01-02T00:00:00Z",
            "type": "response_item",
            "payload": {
                "type": "function_call",
                "name": "mcp__demo__ping",
                "arguments": "{}",
            },
        }
        write(self.home / ".codex/sessions/sample.jsonl", json.dumps(record).encode())
        record = {
            "role": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "name": "CallMcpTool",
                        "input": {"server": "demo"},
                    }
                ]
            },
        }
        write(self.home / ".cursor/projects/sample.jsonl", json.dumps(record).encode())
        result = usage.scan(self.e, 30)
        self.assertEqual(
            [i["reason"] for i in result["items"]],
            ["", "No recorded use", "Unverified activity"],
        )

    def test_sync_review(self):
        api = API(self.e)
        self.e.apply(
            self.e.plan(
                ["1"],
                "demo",
                {"url": "https://example.org", "headers": {"X": "private-value"}},
                "install",
            )["token"]
        )
        self.e.scan()
        plan = api._dispatch("sync", {"items": [["1", "demo", ["0", "2"]]]})
        self.assertNotIn("private-value", plan["warning"])
        self.assertIn(
            "http_headers",
            api._dispatch("diff", dict(token=plan["token"], path=plan["files"][0])),
        )
        self.e.apply(plan["token"])
        data = self.e.scan()
        self.assertEqual(self.e.server("0", "demo"), self.e.server("1", "demo"))
        self.assertEqual(self.e.server("2", "demo"), self.e.server("1", "demo"))
        self.assertIn("# keep", self.codex.read_text())
        write(self.codex, b"changed=true")
        self.assertIn(
            "changed since snapshot",
            api._dispatch("history", data["backups"])[0]["files"][0],
        )
        with self.assertRaises(ValueError):
            self.e.restore(data["backups"][0])

    def test_sync_disabled(self):
        self.install()
        write(
            self.codex,
            self.codex.read_bytes().replace(
                b"[mcp_servers.demo]", b"[mcp_servers.demo]\nenabled=false"
            ),
        )
        self.e.scan()
        with self.assertRaises(ValueError):
            API(self.e)._dispatch("sync", {"items": [["1", "demo", ["0"]]]})

    def test_recipes(self):
        api = API(self.e)
        data = {"version": 1, "servers": {"memory": "@example/memory@1.2.3"}}
        req = dict(text=json.dumps(data), ids=["0", "1"])
        p = api._dispatch("import", req)
        self.assertNotIn("memory", self.codex.read_text())
        self.e.apply(p["token"])
        self.e.scan()
        self.assertEqual(json.loads(api._dispatch("export", [["0", "memory"]])), data)
        with self.assertRaises(ValueError):
            api._dispatch("import", req)
        for package in ["--help", "https://example.org", {"env": {"secret": "data"}}]:
            data["servers"]["memory"] = package
            with self.assertRaises(ValueError):
                api._dispatch("import", dict(text=json.dumps(data), ids=["2"]))

    def test_diagnostics(self):
        self.e.apply(
            self.e.plan(
                ["1"],
                "demo",
                {"command": "missing-command-xyz", "env": {"key": "private-value"}},
                "install",
            )["token"]
        )
        data = self.e.scan()
        self.assertIn("unavailable", data["findings"][0]["message"])
        self.assertNotIn("private-value", json.dumps(data))
        with self.assertRaises(ValueError):
            API(self.e)._dispatch("export", [["1", "demo"]])

    def test_profile_roundtrip(self):
        api = API(self.e)
        store = {}

        def vault(key, action, data=None):
            if action == "save":
                store[key] = json.loads(json.dumps(data))
            elif action == "delete":
                del store[key]
            else:
                return store[key]

        with patch("agenting_hub.control.vault", vault):
            self.install()
            self.e.scan()

            def save(name, names):
                return api._dispatch(
                    "profile",
                    dict(action="save", name=name, selection={"0": names, "1": names}),
                )[-1]["key"]

            full = save("Full", ["demo"])
            lean = save("Lean", [])
            self.assertNotIn(
                "example.org", (self.e.state / "profiles.json").read_text()
            )
            for key, count in [(lean, 1), (full, 3)]:
                p = api._dispatch("profile", dict(action="activate", key=key))
                self.e.apply(p["token"])
                self.assertEqual(len(self.e.scan()["rows"]), count)
                self.assertIn("model", self.codex.read_text())
            self.assertEqual(self.e.server("0", "demo")["headers"]["X"], "value")
            api._dispatch("profile", dict(action="delete", key=lean))
            self.assertNotIn(lean, store)
