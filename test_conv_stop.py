"""Unit and end-to-end tests for conv-stop (Claude Code + Antigravity)."""

import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent
SCRIPT = REPO_DIR / "conv-stop"


def load_module():
    loader = importlib.machinery.SourceFileLoader("conv_stop_mod", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def make_fake_bin(directory, name, body):
    path = Path(directory) / name
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class ConvStopTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.store = self.root / "store.json"
        self.claude_settings = self.root / "claude" / "settings.json"
        self.agy_hooks = self.root / "gemini" / "config" / "hooks.json"
        self.fake_bin = self.root / "bin"
        self.fake_bin.mkdir()
        self.mod = load_module()

    def tearDown(self):
        self.tmp.cleanup()

    def base_env(self, extra_path=None, include_system_bin=False, extra=None):
        env = {
            "HOME": str(self.home),
            "CONV_STOP_FILE": str(self.store),
            "CONV_STOP_SETTINGS": str(self.claude_settings),
            "CONV_STOP_AGY_HOOKS": str(self.agy_hooks),
        }
        parts = []
        if extra_path:
            parts.append(str(extra_path))
        if include_system_bin:
            parts.append("/usr/bin:/bin")
        env["PATH"] = ":".join(parts)
        if extra:
            env.update(extra)
        return env

    def run_cli(self, *args, stdin_data=None, env=None):
        if env is None:
            env = self.base_env()
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            input=stdin_data,
            capture_output=True,
            text=True,
            env=env,
        )

    # ---------- transcript parsing ----------

    def test_conversation_tail_claude_format(self):
        transcript = self.root / "claude.jsonl"
        lines = [
            {"type": "mode", "mode": "normal"},
            {"type": "user", "message": {"role": "user", "content": "<command-name>/clear</command-name>"}},
            {"type": "user", "isMeta": True, "message": {"role": "user", "content": "meta prompt"}},
            {"type": "user", "message": {"role": "user", "content": "Fix the fixture parser"}},
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "thinking", "thinking": "hmm"},
                        {"type": "text", "text": "Looking at the fixture parser now."},
                    ],
                },
            },
            "not valid json",
        ]
        transcript.write_text(
            "\n".join(line if isinstance(line, str) else json.dumps(line) for line in lines) + "\n"
        )
        tail = self.mod.conversation_tail(str(transcript))
        self.assertEqual(
            tail,
            [
                ("user", "Fix the fixture parser"),
                ("assistant", "Looking at the fixture parser now."),
            ],
        )

    def test_conversation_tail_antigravity_format(self):
        transcript = self.root / "agy.jsonl"
        lines = [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "status": "DONE",
                "content": (
                    "<USER_REQUEST>\n"
                    "Add agy support to conv-stop\n"
                    "with tests.\n"
                    "</USER_REQUEST>\n"
                    "<ADDITIONAL_METADATA>\n"
                    "The current local time is: 2026-11-22T13:12:15+01:00.\n"
                    "</ADDITIONAL_METADATA>"
                ),
            },
            {
                "step_index": 1,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "thinking": "checking files",
                "tool_calls": [{"name": "read_file", "args": {}}],
            },
            {
                "step_index": 2,
                "source": "MODEL",
                "type": "GENERIC",
                "content": "tool output text should be ignored",
            },
            {
                "step_index": 3,
                "source": "SYSTEM",
                "type": "SYSTEM_MESSAGE",
                "content": "<SYSTEM_MESSAGE>reminder</SYSTEM_MESSAGE>",
            },
            {
                "step_index": 4,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "content": "Added Antigravity support and tests.",
                "thinking": "done",
            },
        ]
        transcript.write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        tail = self.mod.conversation_tail(str(transcript))
        self.assertEqual(
            tail,
            [
                ("user", "Add agy support to conv-stop\nwith tests."),
                ("assistant", "Added Antigravity support and tests."),
            ],
        )

    def test_extract_agy_user_text_plain_and_xml(self):
        self.assertEqual(
            self.mod.extract_agy_user_text("<USER_REQUEST>\n<div>hello</div>\n</USER_REQUEST>"),
            "<div>hello</div>",
        )
        self.assertEqual(self.mod.extract_agy_user_text("plain question"), "plain question")
        self.assertEqual(self.mod.extract_agy_user_text("<SYSTEM_ONLY>skip</SYSTEM_ONLY>"), "")

    # ---------- record hooks ----------

    def test_record_claude_session_end(self):
        proj = self.root / "proj-claude"
        proj.mkdir()
        transcript = self.root / "c.jsonl"
        transcript.write_text(
            json.dumps({"type": "user", "message": {"role": "user", "content": "Refactor the risk check module today"}})
            + "\n"
        )
        payload = {
            "session_id": "claude-uuid-1",
            "transcript_path": str(transcript),
            "cwd": str(proj),
        }
        res = self.run_cli("record", stdin_data=json.dumps(payload))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "")  # Claude SessionEnd expects no stdout

        data = json.loads(self.store.read_text())
        conv = data["conversations"]["claude-uuid-1"]
        self.assertEqual(conv["id"], 1)
        self.assertEqual(conv["cli"], "claude")
        self.assertEqual(conv["folder"], str(proj))
        self.assertEqual(conv["command"], f"cd {proj} && claude --resume claude-uuid-1")
        self.assertEqual(conv["summary"], "Refactor the risk check module today")

    def test_record_antigravity_stop_outputs_allow_and_saves_cli(self):
        proj = self.root / "proj-agy"
        proj.mkdir()
        transcript = self.root / "a.jsonl"
        transcript.write_text(
            json.dumps({
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>\nAdd Antigravity support to conv-stop right now please\n</USER_REQUEST>",
            })
            + "\n"
            + json.dumps({
                "type": "PLANNER_RESPONSE",
                "content": "Sure, updating conv-stop now.",
            })
            + "\n"
        )
        payload = {
            "conversationId": "agy-uuid-1",
            "transcriptPath": str(transcript),
            "workspacePaths": [str(proj)],
            "cwd": str(proj),
            "hookEventName": "Stop",
            "terminationReason": "NO_TOOL_CALL",
            "lastUserInput": "Add Antigravity support to conv-stop right now please",
        }
        res = self.run_cli("record", "--cli", "agy", stdin_data=json.dumps(payload))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"decision": "allow"})

        data = json.loads(self.store.read_text())
        conv = data["conversations"]["agy-uuid-1"]
        self.assertEqual(conv["id"], 1)
        self.assertEqual(conv["cli"], "agy")
        self.assertEqual(conv["folder"], str(proj))
        self.assertEqual(conv["command"], f"cd {proj} && agy --conversation agy-uuid-1")
        self.assertEqual(conv["summary"], "Add Antigravity support to conv-stop right now…")

    def test_record_antigravity_auto_detects_without_flag_and_falls_back_to_last_user_input(self):
        proj = self.root / "proj-fallback"
        proj.mkdir()
        payload = {
            "conversationId": "agy-uuid-2",
            "transcriptPath": str(self.root / "missing.jsonl"),
            "workspacePaths": [str(proj)],
            "hookEventName": "Stop",
            "lastUserInput": "Check why the tests failed",
        }
        res = self.run_cli("record", stdin_data=json.dumps(payload))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"decision": "allow"})

        data = json.loads(self.store.read_text())
        conv = data["conversations"]["agy-uuid-2"]
        self.assertEqual(conv["cli"], "agy")
        self.assertEqual(conv["folder"], str(proj))
        self.assertEqual(conv["summary"], "Check why the tests failed")

    def test_record_antigravity_guard_still_emits_allow_and_does_not_record(self):
        payload = {
            "conversationId": "agy-internal",
            "transcriptPath": "",
            "cwd": str(self.root),
            "hookEventName": "Stop",
            "lastUserInput": "summarise this",
        }
        env = self.base_env(extra={"CONV_STOP_INTERNAL": "1"})
        res = self.run_cli("record", "--cli", "agy", stdin_data=json.dumps(payload), env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"decision": "allow"})
        self.assertFalse(self.store.exists())

    def test_record_antigravity_preserves_id_and_summary_on_repeated_stop(self):
        proj = self.root / "proj-repeat"
        proj.mkdir()
        transcript = self.root / "repeat.jsonl"
        transcript.write_text(
            json.dumps({"type": "USER_INPUT", "content": "<USER_REQUEST>\nFirst turn question\n</USER_REQUEST>"})
            + "\n"
        )
        # Use a fake claude that exits non-zero so the background _summarise won't overwrite,
        # while still qualifying as an available summariser so the existing summary is preserved.
        make_fake_bin(self.fake_bin, "claude", "exit 1\n")
        # Pre-seed an existing agy entry with an LLM summary
        self.store.write_text(
            json.dumps({
                "next_id": 2,
                "conversations": {
                    "agy-uuid-repeat": {
                        "id": 1,
                        "cli": "agy",
                        "folder": str(proj),
                        "command": f"cd {proj} && agy --conversation agy-uuid-repeat",
                        "date": "2026-11-22T12:00:00",
                        "summary": "Refactored parser and added hook tests",
                        "transcript": str(transcript),
                    }
                },
            })
        )
        payload = {
            "conversationId": "agy-uuid-repeat",
            "transcriptPath": str(transcript),
            "cwd": str(proj),
            "hookEventName": "Stop",
        }
        res = self.run_cli(
            "record", "--cli", "agy",
            stdin_data=json.dumps(payload),
            env=self.base_env(extra_path=self.fake_bin, include_system_bin=True),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"decision": "allow"})
        data = json.loads(self.store.read_text())
        conv = data["conversations"]["agy-uuid-repeat"]
        self.assertEqual(conv["id"], 1)
        self.assertEqual(conv["summary"], "Refactored parser and added hook tests")

    # ---------- list, show, load, delete ----------

    def test_list_and_show_include_cli_and_default_legacy_to_claude(self):
        p1 = self.home / "proj-a"
        p2 = self.home / "proj-b"
        p1.mkdir()
        p2.mkdir()
        self.store.write_text(
            json.dumps({
                "next_id": 3,
                "conversations": {
                    "legacy-uuid": {
                        "id": 1,
                        "folder": str(p1),
                        "command": f"cd {p1} && claude --resume legacy-uuid",
                        "date": "2026-11-21T10:00:00",
                        "summary": "Legacy Claude conversation",
                        "transcript": "",
                    },
                    "agy-uuid": {
                        "id": 2,
                        "cli": "agy",
                        "folder": str(p2),
                        "command": f"cd {p2} && agy --conversation agy-uuid",
                        "date": "2026-11-22T13:00:00",
                        "summary": "New Antigravity conversation",
                        "transcript": "",
                    },
                },
            })
        )
        res = self.run_cli("list")
        self.assertEqual(res.returncode, 0, res.stderr)
        lines = res.stdout.splitlines()
        self.assertIn("CLI", lines[0])
        self.assertIn("agy", lines[1])
        self.assertIn("~/proj-b", lines[1])
        self.assertIn("claude", lines[2])
        self.assertIn("~/proj-a", lines[2])

        show_legacy = self.run_cli("show", "1")
        self.assertEqual(show_legacy.returncode, 0, show_legacy.stderr)
        self.assertIn("cli      claude", show_legacy.stdout)

        show_agy = self.run_cli("show", "2")
        self.assertEqual(show_agy.returncode, 0, show_agy.stderr)
        self.assertIn("cli      agy", show_agy.stdout)
        self.assertIn("agy --conversation agy-uuid", show_agy.stdout)

    def test_load_dispatches_to_claude_and_agy(self):
        p_claude = self.root / "work-claude"
        p_agy = self.root / "work-agy"
        p_claude.mkdir()
        p_agy.mkdir()
        make_fake_bin(self.fake_bin, "claude", 'printf "CLAUDE:%s:%s\\n" "$PWD" "$*"\n')
        make_fake_bin(self.fake_bin, "agy", 'printf "AGY:%s:%s\\n" "$PWD" "$*"\n')
        self.store.write_text(
            json.dumps({
                "next_id": 3,
                "conversations": {
                    "c-123": {
                        "id": 1,
                        "folder": str(p_claude),
                        "command": f"cd {p_claude} && claude --resume c-123",
                        "date": "2026-11-21T10:00:00",
                        "summary": "Legacy Claude entry",
                        "transcript": "",
                    },
                    "a-456": {
                        "id": 2,
                        "cli": "agy",
                        "folder": str(p_agy),
                        "command": f"cd {p_agy} && agy --conversation a-456",
                        "date": "2026-11-22T10:00:00",
                        "summary": "Antigravity entry",
                        "transcript": "",
                    },
                },
            })
        )
        env = self.base_env(extra_path=self.fake_bin, include_system_bin=True)

        res_c = self.run_cli("load", "1", env=env)
        self.assertEqual(res_c.returncode, 0, res_c.stderr)
        self.assertEqual(res_c.stdout.strip(), f"CLAUDE:{p_claude.resolve()}:--resume c-123")
        self.assertIn("(claude)", res_c.stderr)

        res_a = self.run_cli("load", "2", env=env)
        self.assertEqual(res_a.returncode, 0, res_a.stderr)
        self.assertEqual(res_a.stdout.strip(), f"AGY:{p_agy.resolve()}:--conversation a-456")
        self.assertIn("(agy)", res_a.stderr)

    # ---------- summarisation ----------

    def test_summarise_uses_claude_when_present_and_agy_as_fallback(self):
        transcript = self.root / "t.jsonl"
        transcript.write_text(
            json.dumps({"type": "USER_INPUT", "content": "<USER_REQUEST>\nTest summary\n</USER_REQUEST>"})
            + "\n"
            + json.dumps({"type": "PLANNER_RESPONSE", "content": "Done."})
            + "\n"
        )
        self.store.write_text(
            json.dumps({
                "next_id": 2,
                "conversations": {
                    "s-1": {
                        "id": 1,
                        "cli": "agy",
                        "folder": str(self.root),
                        "command": f"cd {self.root} && agy --conversation s-1",
                        "date": "2026-11-22T12:00:00",
                        "summary": "Test summary",
                        "transcript": str(transcript),
                    }
                },
            })
        )

        # Fallback: only agy on PATH
        make_fake_bin(self.fake_bin, "agy", 'echo "Antigravity fallback summary worked cleanly here"\n')
        res = self.run_cli(
            "_summarise", "s-1",
            env=self.base_env(extra_path=self.fake_bin, include_system_bin=True),
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(self.store.read_text())
        self.assertEqual(data["conversations"]["s-1"]["summary"], "Antigravity fallback summary worked cleanly here")

        # Preferred: claude also on PATH
        make_fake_bin(self.fake_bin, "claude", 'echo "Claude haiku summary preferred over agy"\n')
        res2 = self.run_cli(
            "_summarise", "s-1",
            env=self.base_env(extra_path=self.fake_bin, include_system_bin=True),
        )
        self.assertEqual(res2.returncode, 0, res2.stderr)
        data = json.loads(self.store.read_text())
        self.assertEqual(data["conversations"]["s-1"]["summary"], "Claude haiku summary preferred over agy")

    # ---------- install / uninstall ----------

    def test_install_and_uninstall_both_hooks_idempotently(self):
        # Pre-populate both config files with existing unrelated hooks
        self.claude_settings.parent.mkdir(parents=True)
        self.claude_settings.write_text(
            json.dumps({
                "model": "opus",
                "hooks": {
                    "SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": "echo hi"}]}],
                },
            })
        )
        self.agy_hooks.parent.mkdir(parents=True)
        self.agy_hooks.write_text(
            json.dumps({
                "other-hook": {
                    "PostToolUse": [{"matcher": "run_command", "hooks": [{"type": "command", "command": "echo ok"}]}],
                }
            })
        )

        # Install both
        res = self.run_cli("install")
        self.assertEqual(res.returncode, 0, res.stderr)

        c_cfg = json.loads(self.claude_settings.read_text())
        self.assertEqual(len(c_cfg["hooks"]["SessionEnd"]), 1)
        self.assertIn("record --cli claude", c_cfg["hooks"]["SessionEnd"][0]["hooks"][0]["command"])
        self.assertIn("SessionStart", c_cfg["hooks"])
        self.assertTrue(self.claude_settings.with_name("settings.json.bak").exists())

        a_cfg = json.loads(self.agy_hooks.read_text())
        self.assertIn("other-hook", a_cfg)
        self.assertIn("conv-stop", a_cfg)
        # Antigravity Stop hook must be a flat list of handler objects
        stop_handlers = a_cfg["conv-stop"]["Stop"]
        self.assertEqual(len(stop_handlers), 1)
        self.assertEqual(stop_handlers[0]["type"], "command")
        self.assertIn("record --cli agy", stop_handlers[0]["command"])
        self.assertTrue(self.agy_hooks.with_name("hooks.json.bak").exists())

        # Running install again is idempotent (no duplicates)
        res_again = self.run_cli("install")
        self.assertEqual(res_again.returncode, 0, res_again.stderr)
        c_cfg2 = json.loads(self.claude_settings.read_text())
        self.assertEqual(len(c_cfg2["hooks"]["SessionEnd"]), 1)
        a_cfg2 = json.loads(self.agy_hooks.read_text())
        self.assertEqual(len(a_cfg2["conv-stop"]["Stop"]), 1)

        # Uninstall only --agy leaves Claude intact
        res_un_agy = self.run_cli("uninstall", "--agy")
        self.assertEqual(res_un_agy.returncode, 0, res_un_agy.stderr)
        a_cfg3 = json.loads(self.agy_hooks.read_text())
        self.assertNotIn("conv-stop", a_cfg3)
        self.assertIn("other-hook", a_cfg3)
        c_cfg3 = json.loads(self.claude_settings.read_text())
        self.assertIn("SessionEnd", c_cfg3["hooks"])

        # Uninstall remaining (Claude) and verify double-uninstall is safe
        res_un_all = self.run_cli("uninstall")
        self.assertEqual(res_un_all.returncode, 0, res_un_all.stderr)
        c_cfg4 = json.loads(self.claude_settings.read_text())
        self.assertNotIn("SessionEnd", c_cfg4["hooks"])
        self.assertIn("SessionStart", c_cfg4["hooks"])

        res_un_twice = self.run_cli("uninstall")
        self.assertEqual(res_un_twice.returncode, 0, res_un_twice.stderr)

    def test_install_upgrades_legacy_claude_hook_without_cli_flag(self):
        self.claude_settings.parent.mkdir(parents=True)
        self.claude_settings.write_text(
            json.dumps({
                "hooks": {
                    "SessionEnd": [
                        {"hooks": [{"type": "command", "command": "/old/path/conv-stop record"}]}
                    ]
                }
            })
        )
        res = self.run_cli("install", "--claude")
        self.assertEqual(res.returncode, 0, res.stderr)
        cfg = json.loads(self.claude_settings.read_text())
        self.assertEqual(len(cfg["hooks"]["SessionEnd"]), 1)
        self.assertEqual(
            cfg["hooks"]["SessionEnd"][0]["hooks"][0]["command"],
            f"{SCRIPT} record --cli claude",
        )
        self.assertFalse(self.agy_hooks.exists())

    def test_install_auto_detects_only_present_cli(self):
        # Fresh HOME with only agy on PATH -> should only create ~/.gemini/config/hooks.json
        make_fake_bin(self.fake_bin, "agy", "exit 0\n")
        env = {
            "HOME": str(self.home),
            "CONV_STOP_FILE": str(self.store),
            "PATH": str(self.fake_bin),
        }
        res = self.run_cli("install", env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((self.home / ".gemini" / "config" / "hooks.json").exists())
        self.assertFalse((self.home / ".claude" / "settings.json").exists())


if __name__ == "__main__":
    unittest.main()
