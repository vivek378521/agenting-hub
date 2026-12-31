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
