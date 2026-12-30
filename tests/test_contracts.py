#!/usr/bin/env python3
"""Unit tests for the contract tests (lib/afield_contracts.py). Run: python3 -I tests/test_contracts.py

Three kinds:
- the pure helpers (flag parsing, file scanning, diffs, when to pause, when to re-run)
- each check against a deliberately broken fake, to prove it notices the change it guards against
- the catalogue stays in step: every contract is documented in CONTRACTS.md and referenced in the code
"""
import glob
import importlib.machinery
import importlib.util
import json
import time
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error

here = os.path.dirname(os.path.abspath(__file__))
repo = os.path.dirname(here)


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


os.environ["AFIELD_CONFIG"] = os.path.join(tempfile.mkdtemp(), "none.json")  # the defaults, not yours
rc = load("afield_for_contracts", os.path.join(repo, "bin", "afield"))
c = load("afield_contracts", os.path.join(repo, "lib", "afield_contracts.py"))
REGISTRY = {x["id"]: x for x in c.CONTRACTS}


def own_proc_start():
    if sys.platform.startswith("linux"):
        with open("/proc/self/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[19]
    out = subprocess.run(["ps", "-o", "lstart=", "-p", str(os.getpid())], capture_output=True, text=True,
                         env=dict(os.environ, TZ="UTC", LC_ALL="C")).stdout
    return " ".join(out.split())


class Patched:
    """Temporarily replaces attributes on the afield module (the checks read it as ctx.rc)."""

    def __init__(self, **values):
        self.values, self.saved = values, {}

    def __enter__(self):
        for key, value in self.values.items():
            self.saved[key] = getattr(rc, key)
            setattr(rc, key, value)
        return self

    def __exit__(self, *exc):
        for key, value in self.saved.items():
            setattr(rc, key, value)


def fake_program(text_by_args, extra_bytes=b""):
    """An executable that prints canned --help text; its bytes stand in for the claude binary."""
    d = tempfile.mkdtemp()
    path = os.path.join(d, "claude")
    cases = "\n".join(f'  "{args}") cat <<"EOT"\n{text}\nEOT\n  ;;' for args, text in text_by_args.items())
    with open(path, "wb") as fh:
        fh.write(f'#!/bin/sh\ncase "$*" in\n{cases}\nesac\n'.encode() + b"\n# " + extra_bytes + b"\n")
    os.chmod(path, 0o755)
    return path


# --- helpers ----------------------------------------------------------------------------------

class Helpers(unittest.TestCase):
    def test_help_flags(self):
        flags = c.help_flags("  --resume [id]\n  --[no-]chrome   x\n  --session-id <uuid>\n  -p, --print")
        self.assertTrue({"resume", "chrome", "no-chrome", "session-id", "print"} <= flags)

    def test_scan_file_finds_needles_across_chunk_boundaries(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"x" * 13 + b"bridgeSessionId" + b"y" * 40)
        found = c.scan_file(fh.name, ["bridgeSessionId", "procStart"], chunk=16)
        self.assertEqual(found, {"bridgeSessionId"})

    def test_scan_file_finds_text_kept_as_utf16(self):
        with tempfile.NamedTemporaryFile(delete=False) as fh:
            fh.write(b"x" * 13 + "❯ standing down".encode("utf-16-le") + b"y" * 40)
        found = c.scan_file(fh.name, ["❯", "standing down", "procStart"], chunk=16)
        self.assertEqual(found, {"❯", "standing down"})

    def test_type_problems(self):
        spec = {"pid": int, "cwd": str, "at": (int, float)}
        self.assertEqual(c.type_problems({"pid": 1, "cwd": "/", "at": 1.5}, spec), [])
        problems = c.type_problems({"pid": True, "at": "x"}, spec, "f: ")
        self.assertIn("f: 'pid' is bool, expected int", problems)
        self.assertIn("f: missing key 'cwd'", problems)
        self.assertIn("f: 'at' is str, expected int/float", problems)

    def test_diff_observed_names_what_changed(self):
        old = {"keys": ["a", "b"], "version": "1", "gone": 1}
        new = {"keys": ["b", "c"], "version": "2", "new": [1]}
        lines = c.diff_observed(old, new)
        self.assertIn("keys: +c -a", lines)
        self.assertIn("version: 1 -> 2", lines)
        self.assertIn("gone: no longer seen (was 1)", lines)
        self.assertIn("new: new: [1]", lines)
        self.assertEqual(c.diff_observed(old, old), [])

    def test_snapshot_difference_marks_ok_as_changed(self):
        results = [c.result("SESS-1", c.OK, [], {"keys": ["pid", "remoteId"]}),
                   c.result("SESS-2", c.FAIL, ["x"], {"keys": []}),
                   c.result("CLI-1", c.OK, [], {"flags": ["resume"]})]
        snap = {"observed": {"SESS-1": {"keys": ["pid", "bridgeSessionId"]}, "SESS-2": {"keys": ["y"]},
                             "CLI-1": {"flags": ["resume"]}}}
        c.compare_to_snapshot(results, snap)
        self.assertEqual(results[0]["status"], c.CHANGED)
        self.assertIn("keys: +remoteId -bridgeSessionId", results[0]["detail"])
        self.assertEqual(results[1]["status"], c.FAIL)  # a failure stays a failure
        self.assertEqual(results[2]["status"], c.OK)

    def test_only_critical_failures_pause(self):
        registry = {"A": {"critical": True}, "B": {"critical": False}, "C": {"critical": True}}
        results = [c.result("A", c.FAIL), c.result("B", c.FAIL), c.result("C", c.CHANGED)]
        self.assertEqual(c.blocking(results, registry), ["A"])
        self.assertEqual(c.blocking([c.result("A", c.SKIP)], registry), [])
        manual = {"E": {"critical": True, "level": "e2e"}}
        self.assertEqual(c.blocking([c.result("E", c.FAIL)], manual), [])  # e2e is manual: it never pauses

    def test_when_the_supervisor_runs_the_checks_again(self):
        saved = {"fingerprint": "v1", "ran_at": 1000, "results": [c.result("X", c.OK)]}
        self.assertTrue(c.is_stale(None, "v1", 1000))
        self.assertTrue(c.is_stale(saved, "v2", 1001))  # a new version: at once
        self.assertFalse(c.is_stale(saved, "v1", 1000 + 3600))
        self.assertTrue(c.is_stale(saved, "v1", 1000 + 6 * 3600))
        with_skip = dict(saved, results=[c.result("X", c.SKIP)])
        self.assertFalse(c.is_stale(with_skip, "v1", 1000 + 60))
        self.assertTrue(c.is_stale(with_skip, "v1", 1000 + 600))
        turned_off = dict(saved, results=[c.turned_off("X", "archive_sync")])
        self.assertFalse(c.is_stale(turned_off, "v1", 1000 + 600))  # off in the config: not retried

    def test_report_points_at_the_catalogue(self):
        results = [c.result("SESS-1", c.FAIL, ["1.json: missing key 'procStart'"]), c.result("CLI-1", c.OK)]
        text = c.format_report(results, {"claude": "9.9.9"})
        self.assertIn("FAIL     SESS-1", text)
        self.assertIn("missing key 'procStart'", text)
        self.assertIn("see CONTRACTS.md#sess-1 · used by live_processes", text)
        self.assertIn("paused until fixed", text)
        self.assertIn("1 ok, 0 changed, 1 failed, 0 skipped", text)

    def test_status_line(self):
        self.assertIn("not checked yet", rc.contracts_line(None, 0))
        ok = {"ran_at": 0, "versions": {"claude": "2.1.319"}, "blocking": [],
              "results": [{"id": "A", "status": "ok"}, {"id": "B", "status": "skip"}]}
        self.assertEqual(rc.contracts_line(ok, 120), "ok (1 pass, 1 skip) · claude 2.1.319 · checked 2 min ago")
        bad = dict(ok, blocking=["SESS-1"])
        self.assertTrue(rc.contracts_line(bad, 0).startswith("FAILED SESS-1"))


# --- each check notices the change it guards against ------------------------------------------

class StaticChecks(unittest.TestCase):
    HELP = "--resume --session-id --remote-control --print"
    SERVER = "--[no-]create-session-in-dir --spawn"

    def ctx(self, help_text=HELP, server=SERVER, extra=b""):
        return c.Ctx(rc, fake_program({"--help": help_text, "remote-control --help": server}, extra))

    def test_flags_present(self):
        self.assertEqual(c.check_cli_flags(self.ctx())["status"], c.OK)
        self.assertEqual(c.check_server_flags(self.ctx())["status"], c.OK)

    def test_a_removed_flag_fails_and_is_named(self):
        r = c.check_cli_flags(self.ctx(help_text="--resume --session-id --rc"))
        self.assertEqual(r["status"], c.FAIL)
        self.assertEqual(r["detail"], ["`claude --help` no longer lists --remote-control"])
        r = c.check_server_flags(self.ctx(server="--spawn"))
        self.assertEqual(r["status"], c.FAIL)

    def test_a_renamed_field_in_the_binary_fails(self):
        names = [n for n in c.BINARY_NAMES if n != "procStart"]
        r = c.check_binary_names(self.ctx(extra=" ".join(names).encode()))
        self.assertEqual(r["status"], c.FAIL)
        self.assertTrue(any("'procStart' no longer appears" in d for d in r["detail"]))

    def test_even_missing_while_its_unit_is_enabled_fails(self):
        # 2026-11-10: doctor said "skip: not installed" while Even crash-looped on a PATH without it.
        ctx = self.ctx()
        ctx.even = None
        for wanted, status in ((True, c.FAIL), (False, c.SKIP)):
            with Patched(even_expected=lambda props=None, w=wanted: w):
                for check in (c.check_even_flags, c.check_even_port_env):
                    r = check(ctx)
                    self.assertEqual(r["status"], status, (check.__name__, wanted))
            if wanted:
                self.assertIn("not on afield's PATH", r["detail"][0])
                self.assertEqual(c.blocking([r]), [])  # sessions still run, just without the glasses

    def test_an_unsupported_even_version_is_named_with_the_rollback(self):
        # 0.20 took over from 0.10 on 2026-12-30: no --claude-allowed-tools, another way to attach.
        old_help = "Usage: even-terminal [options]\n  --port <n>\n  --log-file <f>\n  --log-level <l>\n" \
                   "  even-terminal claude [args]"
        new_help = "Usage: even-terminal [options] [command]\n  claude [options] [args...]\n" \
                   "  -p, --port <n>\n  --log-file [file]\n  --log-level <l>"
        real = c.versions
        try:
            for help_text, version, status, hint in ((new_help, "0.20.2", c.OK, False),
                                                      (old_help, "0.10.5", c.FAIL, True),
                                                      (new_help, "0.30.0", c.FAIL, True),
                                                      (new_help.replace("--log-level", ""), "0.20.9", c.FAIL, False)):
                c.versions = lambda rc, claude=None, v=version: {"claude": "x", "even-terminal": v}
                ctx = c.Ctx(rc)
                ctx.even = fake_program({"--help": help_text})
                r = c.check_even_flags(ctx)
                self.assertEqual(r["status"], status, version)
                self.assertEqual(any("not supported" in d and "@0.20.2" in d for d in r["detail"]), hint, version)
        finally:
            c.versions = real

    def test_a_terminal_part_npm_did_not_build_is_noticed(self):
        # 2026-12-30: npm 12 skipped node-pty's install script; every wrapper then exits at once.
        pkg = tempfile.mkdtemp()
        self.assertFalse(c.even_pty(pkg))
        os.makedirs(os.path.join(pkg, "node_modules/node-pty/build/Release"))
        open(os.path.join(pkg, "node_modules/node-pty/build/Release/pty.node"), "w").close()
        self.assertTrue(c.even_pty(pkg))

    def test_a_changed_hook_command_fails(self):
        for text, status in ((" ".join(c.EVEN_HOOK_NAMES), c.OK), ("_claude-hook2 EVEN_TERMINAL_CLAUDE_HOOK", c.FAIL)):
            ctx = c.Ctx(rc)
            ctx.even = fake_program({}, extra_bytes=text.encode())
            self.assertEqual(c.check_even_hook(ctx)["status"], status)

    def test_screen_text(self):
        good = self.ctx(extra=" ".join(c.SCREEN_TEXT).encode())
        self.assertEqual(c.check_screen_text(good)["status"], c.OK)
        reworded = [t for t in c.SCREEN_TEXT if t != "standing down"] + ["stood down"]
        r = c.check_screen_text(self.ctx(extra=" ".join(reworded).encode()))
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("'standing down'", r["detail"][0])

    def test_env_setup_text(self):
        good = self.ctx(extra=" ".join(c.ENV_SETUP_TEXT).encode())
        self.assertEqual(c.check_env_setup_text(good)["status"], c.OK)
        reworded = [t for t in c.ENV_SETUP_TEXT if t != "Don't show again"] + ["Never ask again"]
        r = c.check_env_setup_text(self.ctx(extra=" ".join(reworded).encode()))
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("show again", r["detail"][0])
        self.assertEqual(c.blocking([r]), [])  # reported, but nothing else pauses


class LoginCheck(unittest.TestCase):
    def check(self, info):
        with Patched(read_login=lambda claude="claude": info):
            return c.check_login(c.Ctx(rc))

    def stamp(self, days):
        return rc.datetime.fromtimestamp(time.time() + days * 86400, rc.timezone.utc).isoformat()

    def test_far_away_passes_and_shows_the_date(self):
        r = self.check({"loggedIn": True, "email": "someone@example.com", "loginExpiresAt": self.stamp(20)})
        self.assertEqual(r["status"], c.OK)
        self.assertIn("login ends", r["note"][0])
        self.assertNotIn("example.com", json.dumps(r))  # key names only
        self.assertIn("email", r["observed"]["keys"])

    def test_close_signed_out_or_reshaped_fails_without_pausing(self):
        for info in ({"loggedIn": True, "loginExpiresAt": self.stamp(1)}, {"loggedIn": False},
                     {"loggedIn": True, "expires": "x"}, None):
            r = self.check(info)
            self.assertEqual(r["status"], c.FAIL, info)
            self.assertEqual(c.blocking([r]), [])


class BackgroundSessionCheck(unittest.TestCase):
    def ctx(self, stop_help):
        ctx = c.Ctx(rc)
        ctx._help[(ctx.claude, "stop")] = stop_help
        ctx._help[(ctx.claude, "rm")] = "Usage: claude rm <id>\n  remove a background session from the list"
        return ctx

    def test_stop_and_rm_as_expected(self):
        with Patched(SESSIONS_DIR=tempfile.mkdtemp()):
            r = c.check_background_sessions(self.ctx("Usage: claude stop <id>\n  Stop a background session."))
        self.assertEqual(r["status"], c.OK)

    def test_renamed_stop_fails_without_pausing(self):
        with Patched(SESSIONS_DIR=tempfile.mkdtemp()):
            r = c.check_background_sessions(self.ctx("Usage: claude bg kill <id>"))
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("claude stop", r["detail"][0])
        self.assertEqual(c.blocking([r]), [])

    def test_only_an_unknown_kind_is_remembered(self):
        folder = tempfile.mkdtemp()
        for n, kind in enumerate(("interactive", "bg", "swarm")):
            with open(os.path.join(folder, f"{n}.json"), "w") as fh:
                json.dump({"pid": os.getpid(), "procStart": own_proc_start(), "kind": kind}, fh)
        with Patched(SESSIONS_DIR=folder):
            r = c.check_background_sessions(self.ctx("Usage: claude stop <id>\n  Stop a background session."))
        self.assertEqual(r["observed"], {"new_kinds": ["swarm"]})


class RetireNoteChecks(unittest.TestCase):
    def test_summary_flags(self):
        good = "--print --model --no-session-persistence --tools --strict-mcp-config --settings --system-prompt"
        ctx = c.Ctx(rc, fake_program({"--help": good}))
        self.assertEqual(c.check_summary_flags(ctx)["status"], c.OK)
        ctx = c.Ctx(rc, fake_program({"--help": good.replace("--no-session-persistence ", "")}))
        r = c.check_summary_flags(ctx)
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("--no-session-persistence", r["detail"][0])
        self.assertEqual(c.blocking([r]), [])

    def test_off_skips_all_three(self):
        with Patched(RETIRE_SAVES_MEMORY=False):
            for fn in (c.check_summary_flags, c.check_compact_summary, c.check_auto_memory):
                self.assertEqual(fn(c.Ctx(rc, fake_program({"--help": ""})))["off"], True)

    def memory_check(self, binary_bytes, settings=None, make_folder=True):
        home, projects = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(home, ".claude"))
        if settings is not None:
            with open(os.path.join(home, ".claude", "settings.json"), "w") as fh:
                json.dump(settings, fh)
        with Patched(PROJECTS_DIR=projects, SERVED_DIR="/home/me/afield"):
            if make_folder:
                os.makedirs(rc.memory_dir("/home/me/afield"))
            old = os.environ.get("HOME")
            os.environ["HOME"] = home
            try:
                return c.check_auto_memory(c.Ctx(rc, fake_program({"--help": ""}, binary_bytes)))
            finally:
                os.environ["HOME"] = old

    def test_auto_memory_as_expected(self):
        self.assertEqual(self.memory_check(b"MEMORY.md", {})["status"], c.OK)

    def test_auto_memory_gone_from_the_binary_fails(self):
        r = self.memory_check(b"NOTES.md", {})
        self.assertEqual(r["status"], c.FAIL)
        self.assertEqual(c.blocking([r]), [])

    def test_auto_memory_moved_or_off_in_settings_fails(self):
        self.assertEqual(self.memory_check(b"MEMORY.md", {"autoMemoryDirectory": "/x"})["status"], c.FAIL)
        self.assertEqual(self.memory_check(b"MEMORY.md", {"autoMemoryEnabled": False})["status"], c.FAIL)

    def test_no_memory_folder_yet_skips(self):
        self.assertEqual(self.memory_check(b"MEMORY.md", {}, make_folder=False)["status"], c.SKIP)


class ReadCredentials(unittest.TestCase):
    """A Mac keeps Claude Code's login in the Keychain, not in ~/.claude/.credentials.json."""
    GOOD = '{"claudeAiOauth": {"accessToken": "secret-token"}}'

    def run_with(self, ran, linux=False, user="me"):
        with mock.patch.object(rc, "ON_LINUX", linux), mock.patch.object(rc, "CREDENTIALS", "/nonexistent/x"), \
                mock.patch.object(rc.subprocess, "run", ran):
            return rc.read_credentials()

    def test_the_file_comes_first(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, ".credentials.json")
            with open(path, "w") as fh:
                fh.write(self.GOOD)
            with mock.patch.object(rc, "CREDENTIALS", path), mock.patch.object(rc.subprocess, "run", side_effect=AssertionError):
                self.assertEqual(rc.read_credentials()["claudeAiOauth"]["accessToken"], "secret-token")

    def test_mac_reads_the_keychain_item(self):
        calls = []

        def ran(args, **kw):
            calls.append(args)
            return mock.Mock(returncode=0, stdout=self.GOOD + "\n")
        self.assertEqual(self.run_with(ran)["claudeAiOauth"]["accessToken"], "secret-token")
        self.assertEqual(calls[0][:2], ["security", "find-generic-password"])
        self.assertIn("Claude Code-credentials", calls[0])
        self.assertEqual(calls[0][-1], "-w")

    def test_mac_falls_back_to_any_account(self):
        answers = [mock.Mock(returncode=44, stdout=""), mock.Mock(returncode=0, stdout=self.GOOD)]
        self.assertIn("claudeAiOauth", self.run_with(lambda *a, **k: answers.pop(0)))

    def test_no_item_and_no_file_raises(self):
        with self.assertRaises(OSError):
            self.run_with(lambda *a, **k: mock.Mock(returncode=44, stdout=""))

    def test_a_waiting_permission_dialog_is_an_error_not_a_hang(self):
        def ran(*a, **k):
            raise rc.subprocess.TimeoutExpired("security", 20)
        with self.assertRaises(OSError):
            self.run_with(ran)

    def test_linux_never_asks_the_keychain(self):
        with self.assertRaises(OSError):
            self.run_with(mock.Mock(side_effect=AssertionError), linux=True)


class CredentialsOnlyWhenUsed(unittest.TestCase):
    def test_token_file_is_not_read_while_nothing_uses_it(self):
        with Patched(ARCHIVE_SYNC=False, PHONE_TITLES=False, RETIRE_ARCHIVES=False,
                     CREDENTIALS="/nonexistent/should-not-be-opened"):
            r = c.check_credentials(c.Ctx(rc))
        self.assertEqual((r["status"], r.get("off")), (c.SKIP, True))
        with Patched(ARCHIVE_SYNC=False, PHONE_TITLES=False, RETIRE_ARCHIVES=True,
                     CREDENTIALS="/nonexistent/x"):
            self.assertEqual(c.check_credentials(c.Ctx(rc))["status"], c.FAIL)


class NotOnLinux(unittest.TestCase):
    """macOS has no systemd, cgroups or /proc: those checks say so instead of crashing or failing."""

    def run_here(self, on_linux):
        with Patched(ON_LINUX=on_linux, SESSIONS_DIR=tempfile.mkdtemp()):
            results, _v = c.run(rc, ("live",))
        return {r["id"]: r for r in results}

    def test_linux_only_contracts_are_not_applicable_on_macos(self):
        results = self.run_here(False)
        for cid in ("SYSD-1", "PROC-1"):
            self.assertTrue(results[cid].get("na"), cid)
            self.assertEqual(results[cid]["status"], c.SKIP)
            self.assertIn("does not apply on macOS", results[cid]["detail"][0])

    def test_a_check_for_another_platform_is_not_run(self):
        calls = []
        saved = list(c.CONTRACTS)
        c.CONTRACTS[:] = [dict(id="M-1", level="live", title="t", used_by=[], critical=True,
                               platforms=("macos",), fn=lambda ctx: calls.append(1))]
        try:
            with Patched(ON_LINUX=True):
                results, _v = c.run(rc, ("live",))
        finally:
            c.CONTRACTS[:] = saved
        self.assertEqual(calls, [])
        self.assertTrue(results[0]["na"])

    def test_not_applicable_is_reported_apart_and_never_blocks_or_retries(self):
        results = [c.not_applicable("SYSD-1", "macos"), c.result("X-1", c.OK)]
        self.assertEqual(c.summary_counts(results)["na"], 1)
        self.assertEqual(c.summary_counts(results)[c.SKIP], 0)
        self.assertEqual(c.blocking(results), [])
        text = c.format_report(results, {"claude": "1"})
        self.assertIn("n/a      SYSD-1", text)
        self.assertIn("1 n/a on this platform", text)
        self.assertFalse(c.is_stale(dict(fingerprint="f", ran_at=0, results=results), "f", now=1000))

    def test_every_contract_names_real_platforms_and_the_docs_list_them(self):
        for entry in c.CONTRACTS:
            self.assertTrue(entry["platforms"] and set(entry["platforms"]) <= set(c.PLATFORMS), entry["id"])
        with open(os.path.join(repo, "CONTRACTS.md")) as fh:
            text = fh.read()
        for name, label in (("linux", "Linux only"), ("macos", "macOS only")):
            only = sorted(e["id"] for e in c.CONTRACTS if e["platforms"] == (name,))
            line = re.search(rf"^- {label}: (.*)$", text, re.M).group(1)
            self.assertEqual([] if line == "none yet" else sorted(i.strip() for i in line.split(",")), only, label)

    def test_no_systemctl_does_not_crash_the_even_checks(self):
        def missing(*args, **kw):
            raise FileNotFoundError(2, "No such file or directory", "systemctl")
        with Patched(ON_LINUX=False), mock.patch.object(rc.subprocess, "run", side_effect=missing):
            self.assertEqual(rc.units_show(["x.service"], ["ActiveState"]), {})
            self.assertEqual(rc.unit_property("x.service", "MainPID"), "")
            self.assertIs(rc.even_expected(), False)


class LaunchdCheck(unittest.TestCase):
    RUNNING = "gui/501/com.afield = {\n\tstate = running\n\truns = 1\n\tpid = 847\n}\n"

    def check(self, outputs):
        def fake_run(args, **kw):
            text = outputs.get(args[2].rsplit("/", 1)[1])
            return mock.Mock(returncode=0 if text is not None else 113, stdout=text or "")
        with Patched(ON_LINUX=False, SERVER_UNIT="afield.service", TMUX_UNIT="afield-tmux.service",
                     proc_start=lambda pid: "Sun Dec 13 09:21:37 2026"), \
                mock.patch.object(c.subprocess, "run", fake_run):
            return c.check_launchd(c.Ctx(rc))

    def test_good(self):
        self.assertEqual(self.check({"com.afield": self.RUNNING})["status"], c.OK)

    def test_agents_not_installed_is_a_skip(self):
        self.assertEqual(self.check({})["status"], c.SKIP)

    def test_no_state_line_fails(self):
        r = self.check({"com.afield": "gui/501/com.afield = {\n\truns = 1\n\tpid = 847\n}\n"})
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("no `state = ` line", r["detail"][0])

    def test_no_run_count_fails(self):
        r = self.check({"com.afield": "gui/501/com.afield = {\n\tstate = running\n\tpid = 847\n}\n"})
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("runs", r["detail"][0])

    def test_running_without_a_pid_fails(self):
        r = self.check({"com.afield": "gui/501/com.afield = {\n\tstate = running\n\truns = 1\n}\n"})
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("no `pid = ` line", r["detail"][0])

    def test_pid_without_a_start_time_fails(self):
        with Patched(ON_LINUX=False, SERVER_UNIT="afield.service", TMUX_UNIT="afield-tmux.service",
                     proc_start=lambda pid: None), \
                mock.patch.object(c.subprocess, "run", lambda a, **k: mock.Mock(returncode=0, stdout=self.RUNNING)):
            r = c.check_launchd(c.Ctx(rc))
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("no start time", r["detail"][0])

    def test_stopped_service_without_pid_is_fine(self):
        stopped = "gui/501/com.afield = {\n\tstate = not running\n\truns = 3\n}\n"
        self.assertEqual(self.check({"com.afield": stopped})["status"], c.OK)


class ProcessTableCheck(unittest.TestCase):
    def check(self, table):
        with Patched(process_table=lambda: table):
            return c.check_process_table(c.Ctx(rc))

    def good(self):
        return [(os.getppid(), 1, 100), (os.getpid(), os.getppid(), 5000)]

    def test_good(self):
        self.assertEqual(self.check(self.good())["status"], c.OK)

    def test_this_process_missing_fails(self):
        self.assertEqual(self.check([(1, 0, 1)])["status"], c.FAIL)

    def test_wrong_parent_fails(self):
        r = self.check([(os.getpid(), 1, 5000)])
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("parent", r["detail"][0])

    def test_no_size_fails(self):
        r = self.check([(os.getpid(), os.getppid(), 0)])
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("rss", r["detail"][0])


class SessionChecks(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.good = {"pid": os.getpid(), "procStart": own_proc_start(), "sessionId": "u1", "cwd": "/x",
                     "status": "idle", "statusUpdatedAt": 1, "bridgeSessionId": "session_abc"}

    def write(self, record):
        with open(os.path.join(self.dir, f"{os.getpid()}.json"), "w") as fh:
            json.dump(record, fh)

    def run_check(self, fn, record):
        self.write(record)
        with Patched(SESSIONS_DIR=self.dir):
            return fn(c.Ctx(rc))

    def test_good_session_file(self):
        self.assertEqual(self.run_check(c.check_session_files, self.good)["status"], c.OK)
        self.assertEqual(self.run_check(c.check_proc_start, self.good)["status"], c.OK)

    def test_renamed_key_fails(self):
        record = dict(self.good)
        record["processStart"] = record.pop("procStart")
        r = self.run_check(c.check_session_files, record)
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn(f"{os.getpid()}.json: missing key 'procStart'", r["detail"])
        self.assertIn("processStart", r["observed"]["keys"])  # the diff will show the new name

    def test_missing_link_fails(self):
        record = {k: v for k, v in self.good.items() if k != "bridgeSessionId"}
        r = self.run_check(c.check_session_files, record)
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("no live session records a bridgeSessionId (its phone link)", r["detail"])

    def test_phone_link_is_not_in_the_compared_keys(self):
        # A session without a link (a glasses turn) must not make the snapshot diff flicker.
        r = self.run_check(c.check_session_files, self.good)
        self.assertNotIn("bridgeSessionId", r["observed"]["keys"])

    def test_new_status_value_is_reported(self):
        r = self.run_check(c.check_session_files, dict(self.good, status="thinking"))
        self.assertEqual(r["status"], c.CHANGED)
        self.assertIn("new status value 'thinking'", r["detail"][0])

    def test_wrong_proc_start_fails(self):
        r = self.run_check(c.check_proc_start, dict(self.good, procStart="1"))
        self.assertEqual(r["status"], c.FAIL)

    def test_no_sessions_is_a_skip(self):
        with Patched(SESSIONS_DIR=tempfile.mkdtemp()):
            self.assertEqual(c.check_session_files(c.Ctx(rc))["status"], c.SKIP)


class TranscriptChecks(unittest.TestCase):
    def setUp(self):
        self.sessions, self.projects = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.uuid, self.cwd = "11111111-2222-3333-4444-555555555555", "/home/me/afield"
        with open(os.path.join(self.sessions, f"{os.getpid()}.json"), "w") as fh:
            json.dump({"pid": os.getpid(), "procStart": own_proc_start(), "sessionId": self.uuid, "cwd": self.cwd,
                       "status": "idle", "statusUpdatedAt": 1, "bridgeSessionId": "session_XYZ"}, fh)
        self.registry = {self.uuid: {"uuid": self.uuid, "state": "open", "link": "session_XYZ", "cwd": self.cwd}}
        self.host = "tmux"  # where the process tree says the session runs

    def transcript(self, *lines):
        with Patched(PROJECTS_DIR=self.projects):
            path = rc.transcript_path(self.cwd, self.uuid)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write("\n".join(lines) + "\n")

    def check(self, fn):
        with Patched(SESSIONS_DIR=self.sessions, PROJECTS_DIR=self.projects, load=lambda: self.registry,
                     tmux_panes=lambda: [], pane_map=lambda panes: {},
                     live_processes=lambda panes: [{"uuid": self.uuid, "host": self.host}]):
            return fn(c.Ctx(rc))

    def test_compact_summary_marked_passes(self):
        self.transcript('{"type":"user","message":{"content":"hi"}}',
                        '{"type":"user","isCompactSummary":true,"message":{"content":"This session is being continued from a previous conversation..."}}')
        self.assertEqual(self.check(c.check_compact_summary)["status"], c.OK)

    def test_compact_summary_without_the_flag_fails_without_pausing(self):
        self.transcript('{"type":"user","message":{"content":"This session is being continued from a previous conversation..."}}')
        r = self.check(c.check_compact_summary)
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("without isCompactSummary", r["detail"][0])
        self.assertEqual(c.blocking([r]), [])

    def test_compact_summary_that_is_no_longer_text_fails(self):
        self.transcript('{"type":"system","isCompactSummary":true,"message":{"content":[{"type":"text"}]}}')
        self.assertEqual(self.check(c.check_compact_summary)["status"], c.FAIL)

    def test_no_summary_yet_skips(self):
        self.transcript('{"type":"user","message":{"content":"hi"}}')
        self.assertEqual(self.check(c.check_compact_summary)["status"], c.SKIP)

    def test_path_encoding(self):
        self.transcript('{"type":"user"}')
        self.assertTrue(os.path.isdir(os.path.join(self.projects, "-home-me-afield")))
        self.assertEqual(self.check(c.check_transcript_path)["status"], c.OK)

    def test_matching_bridge_line(self):
        self.transcript('{"type":"bridge-session","sessionId":"%s","bridgeSessionId":"cse_XYZ"}' % self.uuid)
        self.assertEqual(self.check(c.check_bridge_line)["status"], c.OK)

    def test_only_the_known_optional_bridge_field_is_ignored(self):
        self.transcript('{"type":"bridge-session","sessionId":"%s","bridgeSessionId":"cse_XYZ",'
                        '"noHistoryBackfill":true,"brandNew":1}' % self.uuid)
        r = self.check(c.check_bridge_line)
        self.assertEqual(r["status"], c.OK)
        self.assertEqual(r["observed"]["keys"], ["brandNew", "bridgeSessionId", "sessionId", "type"])

    def test_bridge_line_naming_another_link_fails(self):
        self.transcript('{"type":"bridge-session","sessionId":"%s","bridgeSessionId":"cse_OTHER"}' % self.uuid)
        r = self.check(c.check_bridge_line)
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("expected 'cse_XYZ'", r["detail"][0])

    def test_renamed_bridge_record_type_fails(self):
        self.transcript('{"type":"remote-link","sessionId":"%s","bridgeSessionId":"cse_XYZ"}' % self.uuid)
        r = self.check(c.check_bridge_line)
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("transcript has no bridge-session line", r["detail"][0])

    def test_phone_chat_still_on_the_server_is_not_checked(self):
        # The server writes no bridge-session line; only a window's --remote-control does.
        self.host = "server"
        self.transcript('{"type":"user"}')
        self.assertEqual(self.check(c.check_bridge_line)["status"], c.SKIP)

    def test_background_session_is_not_checked_even_if_the_registry_says_window(self):
        # 2026-11-25: a branched chat ran as a Claude Code background session while the registry
        # still said tmux; its missing bridge-session line failed TRANS-2 and paused afield for 42 h.
        self.registry[self.uuid]["host"] = "tmux"
        self.host = "daemon"
        self.transcript('{"type":"user"}')
        self.assertEqual(self.check(c.check_bridge_line)["status"], c.SKIP)

    def test_compact_json(self):
        self.transcript('{"type":"user","message":{"content":"hi"}}')
        self.assertEqual(self.check(c.check_compact_json)["status"], c.OK)
        self.transcript('{"type": "user", "message": {"content": "hi"}}')
        self.assertEqual(self.check(c.check_compact_json)["status"], c.FAIL)


class EntrypointCheck(unittest.TestCase):
    def check(self, *values):
        found = [{"uuid": "u" * 36, "entrypoint": value, "cwd": "/w"} for value in values]
        with Patched(recent_transcripts=lambda max_age=0: found):
            return c.check_entrypoints(c.Ctx(rc))

    def test_values_from_the_phone_and_the_desktop_app_are_known(self):
        self.assertEqual(self.check("cli", "sdk-ts", "remote-control", "claude-desktop", "t3-code")["status"], c.OK)

    def test_an_unknown_value_is_reported(self):
        self.assertEqual(self.check("sdk-new")["status"], c.CHANGED)


class EvenGlassesChecks(unittest.TestCase):
    """EVEN-4/EVEN-5: what afield even-proxy relies on."""

    def package(self, source):
        pkg = tempfile.mkdtemp()
        os.makedirs(os.path.join(pkg, "bin"))
        with open(os.path.join(pkg, "package.json"), "w") as fh:
            fh.write("{}")
        exe = os.path.join(pkg, "bin", "cli.js")
        with open(exe, "w") as fh:
            fh.write(source)
        return exe

    def test_host_env_and_hook_route_found(self):
        ctx = c.Ctx(rc)
        ctx.even = self.package("process.env.EVEN_HOST_MODE; process.env.EVEN_HOST_INTERFACE; "
                                'router.route("/providers/:provider/terminal")')
        with Patched(even_network=lambda: {"mode": "tailscale"}):
            self.assertEqual(c.check_even_host_env(ctx)["status"], c.OK)

    def test_a_moved_hook_route_fails(self):
        # The proxy blocks the route that opens a wrapper's channel by name; a rename must not slip through.
        ctx = c.Ctx(rc)
        ctx.even = self.package('process.env.EVEN_HOST_MODE; process.env.EVEN_HOST_INTERFACE; router.route("/attach")')
        with Patched(even_network=lambda: {"mode": "tailscale"}):
            r = c.check_even_host_env(ctx)
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("/providers/:provider/terminal", r["detail"][0])
        self.assertEqual(c.blocking([r]), [])  # the glasses list everything again; nothing else stops

    def test_an_unsupported_network_mode_fails(self):
        ctx = c.Ctx(rc)
        ctx.even = self.package("EVEN_HOST_MODE EVEN_HOST_INTERFACE /providers/:provider/terminal")
        with Patched(even_network=lambda: {"mode": "expose", "provider": "ngrok"}):
            self.assertEqual(c.check_even_host_env(ctx)["status"], c.FAIL)

    def serve(self, body):
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_a):
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        home = tempfile.mkdtemp()
        os.makedirs(os.path.join(home, ".even-terminal"))
        with open(os.path.join(home, ".even-terminal", "token"), "w") as fh:
            fh.write("t\n")
        return Patched(EVEN_PORT=server.server_address[1], HOME=home, even_up=lambda: True)

    def test_session_list_shape(self):
        with self.serve({"sessions": [{"id": "u1", "title": "x", "cwd": "/"}]}):
            self.assertEqual(c.check_even_sessions(c.Ctx(rc))["status"], c.OK)

    def test_a_renamed_title_field_fails(self):
        with self.serve({"sessions": [{"id": "u1", "name": "x"}]}):
            r = c.check_even_sessions(c.Ctx(rc))
        self.assertEqual(r["status"], c.FAIL)
        self.assertTrue(any("title" in d for d in r["detail"]))


class ApiChecks(unittest.TestCase):
    ITEM = {"id": "session_1", "session_status": "idle", "updated_at": "2026-11-09T00:00:00Z", "title": "t"}

    def check(self, response):
        def fake(path, data=None, timeout=10):
            if isinstance(response, Exception):
                raise response
            return response
        with Patched(api_request=fake, ARCHIVE_SYNC=True):
            return c.check_api_list(c.Ctx(rc))

    def test_not_called_when_its_feature_is_off(self):
        def fake(*_a, **_k):
            raise AssertionError("the API was called")
        with Patched(api_request=fake, ARCHIVE_SYNC=False, PHONE_TITLES=False):
            for check in (c.check_api_list, c.check_api_one):
                r = check(c.Ctx(rc))
                self.assertEqual((r["status"], r.get("off")), (c.SKIP, True))

    def one_chat(self, data):
        with Patched(api_request=lambda *_a, **_k: data, PHONE_TITLES=True), \
                mock.patch.object(c, "tracked_live", return_value=[({"link": "session_A"}, {})]):
            return c.check_api_one(c.Ctx(rc))

    def test_other_fields_of_a_chat_do_not_matter(self):
        r = self.one_chat({"title": "t", "session_status": "idle", "brand_new": 1})
        self.assertEqual((r["status"], r.get("observed")), (c.OK, None))

    def test_a_chat_without_the_fields_afield_reads_fails(self):
        for gone in ("title", "session_status"):
            data = {"title": "t", "session_status": "idle"}
            del data[gone]
            self.assertEqual(self.one_chat(data)["status"], c.FAIL)

    def test_good_list(self):
        self.assertEqual(self.check({"data": [self.ITEM], "has_more": False})["status"], c.OK)

    def test_renamed_field_fails(self):
        item = {k: v for k, v in self.ITEM.items() if k != "session_status"}
        item["status"] = "idle"
        r = self.check({"data": [item]})
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("session_1: missing key 'session_status'", r["detail"])

    def test_http_error_fails_but_offline_is_a_skip(self):
        err = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        self.assertEqual(self.check(err)["detail"], ["HTTP 404 Not Found"])
        self.assertEqual(self.check(err)["status"], c.FAIL)
        self.assertEqual(self.check(urllib.error.URLError("down"))["status"], c.SKIP)

    def test_optional_fields_do_not_count_as_a_change(self):
        r = self.check({"data": [dict(self.ITEM, post_turn_summary="x"), self.ITEM]})
        self.assertEqual(r["observed"]["item"], sorted(self.ITEM))

    def test_new_status_value_is_reported(self):
        r = self.check({"data": [dict(self.ITEM, session_status="paused")]})
        self.assertEqual(r["status"], c.CHANGED)

    def test_a_crashing_check_counts_as_a_failure(self):
        def boom(_ctx):
            raise KeyError("data")
        saved = list(c.CONTRACTS)
        c.CONTRACTS[:] = [dict(id="X-1", level="live", title="t", used_by=[], critical=True, fn=boom)]
        try:
            with Patched(SESSIONS_DIR=tempfile.mkdtemp()):
                results = [r for r in c.run(rc, ("live",))[0]]
        finally:
            c.CONTRACTS[:] = saved
        self.assertEqual(results[0]["status"], c.FAIL)
        self.assertIn("the check crashed: KeyError", results[0]["detail"][0])


class SystemdCheck(unittest.TestCase):
    FILES = {"memory.current": "100\n", "memory.stat": "anon 50\ninactive_file 30\n", "memory.events": "oom_kill 0\n"}
    SHOWN = {"afield.service": {"ActiveState": "active", "InvocationID": "a", "NRestarts": "0"},
             "afield-tmux.service": {"ActiveState": "active", "InvocationID": "b"}}

    def check(self, files=None, shown=None):
        files = dict(self.FILES, **(files or {}))
        with Patched(ON_LINUX=True, slice_file=lambda name: files.get(name, ""), units_show=lambda u, p: shown or self.SHOWN,
                     SERVER_UNIT="afield.service", TMUX_UNIT="afield-tmux.service"):
            return c.check_systemd(c.Ctx(rc))

    def test_good(self):
        self.assertEqual(self.check()["status"], c.OK)

    def test_missing_inactive_file_fails(self):
        r = self.check({"memory.stat": "anon 50\n"})
        self.assertEqual(r["status"], c.FAIL)
        self.assertIn("inactive_file", r["detail"][0])

    def test_missing_restart_count_fails(self):
        shown = {k: dict(v) for k, v in self.SHOWN.items()}
        del shown["afield.service"]["NRestarts"]
        self.assertEqual(self.check(shown=shown)["status"], c.FAIL)


class Pause(unittest.TestCase):
    def test_keep_link_writes_nothing_while_a_contract_fails(self):
        state, projects = os.path.join(tempfile.mkdtemp(), "contracts.json"), tempfile.mkdtemp()
        entry = {"uuid": "u-1", "cwd": "/x", "link": "session_A"}
        with Patched(CONTRACTS_STATE=state, PROJECTS_DIR=projects, log=lambda message: None):
            path = rc.transcript_path("/x", "u-1")
            os.makedirs(os.path.dirname(path))
            open(path, "w").close()
            with open(state, "w") as fh:
                json.dump({"blocking": ["TRANS-2"]}, fh)
            self.assertEqual(rc.contracts_paused(), ["TRANS-2"])
            rc.keep_link(entry)
            with open(path) as fh:
                self.assertEqual(fh.read(), "")
            with open(state, "w") as fh:
                json.dump({"blocking": []}, fh)
            rc.keep_link(entry)
            with open(path) as fh:
                self.assertIn('"bridgeSessionId":"cse_A"', fh.read())

    def test_no_saved_result_means_no_pause(self):
        with Patched(CONTRACTS_STATE=os.path.join(tempfile.mkdtemp(), "none.json")):
            self.assertEqual(rc.contracts_paused(), [])


# --- the catalogue stays in step with the code -------------------------------------------------

class Catalogue(unittest.TestCase):
    def test_ids_are_unique_and_levels_known(self):
        ids = [x["id"] for x in c.CONTRACTS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(x["level"] in c.LEVELS for x in c.CONTRACTS))
        self.assertTrue(all(x["fn"] or x["level"] == "e2e" for x in c.CONTRACTS))

    def test_used_by_names_exist(self):
        units = set(os.listdir(os.path.join(repo, "systemd")))
        for x in c.CONTRACTS:
            for name in x["used_by"]:
                self.assertTrue(callable(getattr(rc, name, None)) or name in units,
                                f"{x['id']} says it is used by {name}, which does not exist")

    def test_every_contract_is_documented(self):
        with open(os.path.join(repo, "CONTRACTS.md")) as fh:
            doc = fh.read()
        headings = set(re.findall(r"^### ([A-Z0-9]+-\d+)\b", doc, re.M))
        self.assertEqual(headings, set(REGISTRY), "CONTRACTS.md headings and the registry differ")

    def test_code_references_are_real_and_complete(self):
        refs = set()
        for path in [os.path.join(repo, "bin", "afield")] + glob.glob(os.path.join(repo, "systemd", "*")):
            with open(path) as fh:
                for group in re.findall(r"contract: ((?:[A-Z0-9]+-\d+(?:, )?)+)", fh.read()):
                    refs |= set(group.split(", "))
        self.assertEqual(refs - set(REGISTRY), set(), "code names a contract that does not exist")
        self.assertEqual(set(REGISTRY) - refs, set(), "a contract is not marked where the code relies on it")

    def test_snapshot_only_names_known_contracts(self):
        snap = c.load_snapshot()
        self.assertIsNotNone(snap, "contracts/snapshot.json is missing: run afield doctor --update-snapshot")
        self.assertEqual(set(snap["observed"]) - set(REGISTRY), set())


if __name__ == "__main__":
    unittest.main()
