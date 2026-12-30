#!/usr/bin/env python3
"""Decision tests for the afield supervisor. Run: python3 -I test_afield.py"""
import importlib.machinery
import importlib.util
import io
import json
import subprocess
import os
import plistlib
import shutil
import tempfile
import unittest
from unittest import mock

os.environ["AFIELD_CONFIG"] = os.path.join(tempfile.mkdtemp(), "none.json")  # the defaults, not yours

here = os.path.dirname(os.path.abspath(__file__))
path = os.environ.get("AFIELD_SCRIPT") or next(
    (p for p in (os.path.join(here, "..", "bin", "afield"), os.path.expanduser("~/.local/bin/afield"))
     if os.path.exists(p)))
loader = importlib.machinery.SourceFileLoader("afield", path)
spec = importlib.util.spec_from_loader("afield", loader)
rc = importlib.util.module_from_spec(spec)
loader.exec_module(rc)


def entry(**kw):
    base = dict(uuid="u1", host="tmux", invocation="t1", state="open", absent=0)
    base.update(kw)
    return base


INV = {"server": "s1", "tmux": "t1"}
NOW = 10_000


class Decide(unittest.TestCase):
    def d(self, e, live=(), inv=INV, oom=False):
        return rc.decide(e, set(live), inv, oom, NOW)

    def test_live_session_needs_nothing(self):
        self.assertEqual(self.d(entry(), live={"u1"}), "none")

    def test_closed_session_is_never_reopened(self):
        self.assertEqual(self.d(entry(state="closed")), "none")

    def test_failed_session_is_not_retried(self):
        self.assertEqual(self.d(entry(state="failed")), "none")

    def test_host_down_waits(self):
        self.assertEqual(self.d(entry(), inv={"server": "s1", "tmux": None}), "none")

    def test_tmux_restarted_reopens(self):
        # A reboot or tmux restart takes every window with it; nobody closed anything.
        self.assertEqual(self.d(entry(), inv={"server": "s1", "tmux": "t2"}), "reopen")

    def test_first_absence_with_same_host_only_counts(self):
        self.assertEqual(self.d(entry(absent=0)), "count")

    def test_second_absence_with_same_host_means_user_closed_it(self):
        # You typed /exit in the window.
        self.assertEqual(self.d(entry(absent=1)), "closed")

    def test_oom_killed_session_is_reopened_not_closed(self):
        self.assertEqual(self.d(entry(absent=1), oom=True), "reopen")

    def test_session_that_died_right_after_launch_is_retried_not_closed(self):
        self.assertEqual(self.d(entry(absent=1, launched_at=NOW - 20)), "reopen")

    def test_window_that_died_before_the_session_ever_ran_is_retried_not_closed(self):
        # 2026-12-12, the torrent chat: Even refused the wrapper ("in use elsewhere"), the window
        # exited at once, and a minute later afield took that for you closing the chat.
        dead_start = entry(absent=1, launched_at=NOW - 120, came_up=False)
        self.assertEqual(self.d(dead_start), "reopen")
        self.assertEqual(self.d(entry(absent=0, launched_at=NOW - 120, came_up=False)), "reopen")

    def test_session_that_ran_and_was_exited_is_still_closed(self):
        # The fix must not make /exit undoable: it ran, so a missing window is you closing it.
        self.assertEqual(self.d(entry(absent=1, launched_at=NOW - 120, came_up=True)), "closed")

    def test_entries_from_before_came_up_existed_behave_as_before(self):
        self.assertEqual(self.d(entry(absent=1, launched_at=NOW - 120)), "closed")

    def test_old_background_session_is_moved_to_tmux(self):
        self.assertEqual(self.d(entry(host="daemon", invocation="d0")), "reopen")

    def test_even_restart_reopens_wrapped_sessions(self):
        # The wrapper exits with its Claude when the Even server goes away; nobody closed it.
        e = entry(absent=1, wrapped=True, even="e1")
        self.assertEqual(self.d(e, inv={**INV, "even": "e2"}), "reopen")

    def test_wrapped_session_waits_while_even_is_down(self):
        e = entry(absent=1, wrapped=True, even="e1")
        self.assertEqual(self.d(e, inv={**INV, "even": None}), "none")

    def test_wrapped_session_stops_waiting_once_the_even_wait_runs_out(self):
        # 2026-11-10: Even crash-looped (binary not on its PATH) and held every glasses session for
        # 25 min. Past the wait, they start without it and go back to it once it is up.
        e = entry(absent=1, wrapped=True, even="e1")
        self.assertEqual(self.d(e, inv={**INV, "even": None, "even_waiting": False}), "reopen")
        self.assertEqual(self.d(e, inv={**INV, "even": None, "even_waiting": True}), "none")

    def test_same_even_and_gone_twice_means_closed(self):
        e = entry(absent=1, wrapped=True, even="e1")
        self.assertEqual(self.d(e, inv={**INV, "even": "e1"}), "closed")

    def test_phone_child_waits_for_server(self):
        e = entry(host="server", invocation="s1", absent=0)
        self.assertEqual(self.d(e, inv={"server": None, "tmux": "t1"}), "none")


class LaunchCommand(unittest.TestCase):
    def test_wrapped_so_the_glasses_can_join(self):
        self.assertEqual(
            rc.launch_command("abc-uuid", wrapped=True),
            ["node", rc.EVEN_WRAPPER, "claude", "--resume", "abc-uuid", "--remote-control"],
        )

    def test_plain_when_even_terminal_is_unavailable(self):
        self.assertEqual(
            rc.launch_command("abc-uuid", wrapped=False),
            ["claude", "--resume", "abc-uuid", "--remote-control"],
        )

    def test_no_name_flag_so_the_phone_title_is_never_overwritten(self):
        self.assertNotIn("--name", rc.launch_command("abc-uuid", wrapped=True))

    def test_new_session_gets_its_id_and_phone_title(self):
        self.assertEqual(
            rc.launch_command("abc-uuid", wrapped=True, new=True, title="Groceries"),
            ["node", rc.EVEN_WRAPPER, "claude", "--session-id", "abc-uuid", "--remote-control", "Groceries"],
        )

    def test_new_session_without_a_title(self):
        self.assertEqual(rc.launch_command("abc-uuid", wrapped=False, new=True),
                         ["claude", "--session-id", "abc-uuid", "--remote-control"])


class EvenInstance(unittest.TestCase):
    def test_the_running_server_is_found_by_its_port(self):
        home = tempfile.mkdtemp()
        os.makedirs(f"{home}/.even-terminal/services")
        def put(name, **record):
            with open(f"{home}/.even-terminal/services/{name}.json", "w") as fh:
                json.dump(record, fh)
        put("dead", pid=2 ** 22 + 1, url=f"http://127.0.0.1:{rc.EVEN_PORT}", startedAt=1)
        put("other", pid=os.getpid(), url="http://127.0.0.1:9", startedAt=2)
        put("odd", pid=os.getpid(), url=5)
        with mock.patch.object(rc, "HOME", home):
            self.assertIsNone(rc.even_instance())
            self.assertFalse(rc.even_up())  # listening but not registered: a wrapper would find nothing
            put("ours", pid=os.getpid(), url=f"http://127.0.0.1:{rc.EVEN_PORT}", startedAt=7)
            self.assertEqual(rc.even_instance(), f"{os.getpid()}:7")


class SharedLink(unittest.TestCase):
    """2026-12-30: /clear left two open sessions with one phone link; they relaunched each other for ever."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        patcher = mock.patch.object(rc, "PROJECTS_DIR", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.old = self.chat("old", "2026-12-17T18:00:00Z")
        self.new = self.chat("new", "2026-12-30T05:37:00Z")
        self.reg = {"old": self.old, "new": self.new, "other": self.chat("other", "2026-12-30T06:00:00Z", "session_B")}

    def chat(self, uuid, at, link="session_A"):
        path = rc.transcript_path("/w", uuid)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(json.dumps({"type": "user", "timestamp": at}, separators=(",", ":")) + "\n")
            fh.write('{"type":"system","timestamp":"2027-01-01T00:00:00Z"}\n' * 50)  # added by every relaunch
        return entry(uuid=uuid, cwd="/w", link=link, name=uuid, state="open")

    def settle(self, procs=(), panes=()):
        closed = []
        with mock.patch.object(rc, "close_window", lambda w, why: closed.append(w)), mock.patch.object(rc, "log"):
            rc.settle_shared_links(self.reg, list(procs), list(panes))
        return {u: e["state"] for u, e in self.reg.items()}, closed

    def proc(self, uuid, status="idle", host="tmux"):
        return dict(uuid=uuid, host=host, status=status)

    def test_after_clear_the_running_chat_keeps_the_link(self):
        self.assertEqual(self.settle([self.proc("old")])[0], dict(old="open", new="closed", other="open"))

    def test_after_a_restart_the_newest_message_decides(self):
        os.utime(rc.transcript_path("/w", "old"))  # the file's own time says nothing
        self.assertEqual(self.settle()[0], dict(old="closed", new="open", other="open"))

    def test_two_running_ones_are_settled_and_the_window_closes(self):
        states, closed = self.settle([self.proc("old"), self.proc("new")], [("@1", "old", False, 1, ""), ("@2", "new", False, 2, "")])
        self.assertEqual((states["old"], closed), ("closed", ["@1"]))

    def test_a_reply_is_never_cut_off(self):
        states, closed = self.settle([self.proc("old", "busy"), self.proc("new")], [("@1", "old", False, 1, "")])
        self.assertEqual((states["old"], closed), ("open", []))

    def test_both_spellings_of_a_link_are_the_same(self):
        self.old["link"] = "cse_A"
        self.assertEqual(rc.link_holder(self.reg, self.old), self.new)
        self.assertIsNone(rc.link_holder(self.reg, self.reg["other"]))
        self.assertIsNone(rc.link_holder(self.reg, entry(uuid="x", link=None)))

    def test_the_last_message_is_found_across_chunks(self):
        for chunk in (7, 64, 1000):
            self.assertEqual(rc.last_message_at(self.old, chunk), "2026-12-17T18:00:00Z", chunk)
        self.assertEqual(rc.last_message_at(dict(uuid="none", cwd="/w")), "")

    def test_reopening_the_old_one_is_refused_while_the_new_one_is_open(self):
        self.old["state"] = "closed"
        with mock.patch.object(rc, "tmux_panes", return_value=[]), mock.patch.object(rc, "live_processes", return_value=[]), \
                mock.patch.object(rc, "save"), mock.patch.object(rc, "stale_job"), mock.patch.object(rc, "tmux_ready", return_value=True), \
                mock.patch.object(rc, "invocations", return_value={}), mock.patch.object(rc, "even_up", return_value=False), \
                mock.patch.object(rc, "launch", return_value=True) as launch:
            self.assertIn("same phone link", rc.reopen_entry(self.reg, self.old))
            launch.assert_not_called()
            self.new["state"] = "closed"
            self.assertEqual(rc.reopen_entry(self.reg, self.old), "Reopened.")

    def test_retiring_the_old_one_leaves_the_phone_chat_alone(self):
        for holder_state, archived in (("open", 0), ("closed", 1)):
            reg = {"old": dict(self.old, state="closed"), "new": dict(self.new, state=holder_state)}
            with mock.patch.object(rc, "Locked"), mock.patch.object(rc, "load", return_value=reg), mock.patch.object(rc, "save"), \
                    mock.patch.object(rc, "RETIRE_ARCHIVES", True), mock.patch.object(rc, "tmux_panes", return_value=[]), \
                    mock.patch.object(rc, "remember", return_value=None), mock.patch.object(rc, "remember_status"), \
                    mock.patch.object(rc, "start_remember"), mock.patch("builtins.print"), \
                    mock.patch.object(rc, "archive_link", return_value=True) as archive:
                rc.cmd_retire("old")
            self.assertEqual(archive.call_count, archived, holder_state)
            self.assertEqual(reg["old"]["state"], "forgotten")


class LinkRecord(unittest.TestCase):
    def test_phone_link_becomes_bridge_session_record(self):
        self.assertEqual(
            rc.link_record("session_015ABCxyz", "abc-uuid"),
            {"type": "bridge-session", "bridgeSessionId": "cse_015ABCxyz", "sessionId": "abc-uuid"},
        )

    def test_missing_or_odd_link_gives_no_record(self):
        self.assertIsNone(rc.link_record(None, "abc-uuid"))
        self.assertIsNone(rc.link_record("env_015ABC", "abc-uuid"))


class Convert(unittest.TestCase):
    def proc(self, **kw):
        base = dict(host="server", status="idle", status_at=0, cwd="/srv", has_chat=True)
        base.update(kw)
        return base

    def test_idle_phone_session_with_a_chat_is_converted(self):
        self.assertTrue(rc.should_convert(self.proc(), now_ms=60_000, min_idle_ms=20_000))

    def test_idle_old_background_session_is_converted(self):
        self.assertTrue(rc.should_convert(self.proc(host="daemon"), 60_000, 20_000))

    def test_busy_session_waits(self):
        self.assertFalse(rc.should_convert(self.proc(status="busy"), 60_000, 20_000))

    def test_just_finished_session_waits_in_case_you_are_still_typing(self):
        self.assertFalse(rc.should_convert(self.proc(status_at=50_000), 60_000, 20_000))

    def test_empty_session_is_left_alone(self):
        self.assertFalse(rc.should_convert(self.proc(has_chat=False), 60_000, 20_000))

    def test_session_in_its_window_is_already_converted(self):
        self.assertFalse(rc.should_convert(self.proc(host="tmux"), 60_000, 20_000))

    def test_terminal_session_you_handed_over_is_moved_once_idle(self):
        self.assertTrue(rc.should_convert(self.proc(host="external"), 60_000, 20_000, handover=True))

    def test_terminal_session_you_did_not_hand_over_is_never_touched(self):
        self.assertFalse(rc.should_convert(self.proc(host="external"), 60_000, 20_000))

    def test_handed_over_session_waits_while_busy(self):
        self.assertFalse(rc.should_convert(self.proc(host="external", status="busy"), 60_000, 20_000, handover=True))

    def test_idle_wait_is_five_seconds_and_a_tick_is_no_longer(self):
        self.assertEqual(rc.IDLE_MS, 5_000)
        self.assertLessEqual(rc.TICK_SECONDS, 5)


class Adopt(unittest.TestCase):
    def t(self, **kw):
        base = dict(uuid="g1", entrypoint="sdk-ts", created=500, mtime=900)
        base.update(kw)
        return base

    def a(self, t, tracked=(), live=()):
        return rc.should_adopt(t, now=1000, since=100, tracked=set(tracked), live=set(live), min_idle=20)

    def test_idle_glasses_session_is_adopted(self):
        self.assertTrue(self.a(self.t()))

    def test_glasses_session_mid_turn_waits(self):
        self.assertFalse(self.a(self.t(mtime=990)))

    def test_running_glasses_session_waits(self):
        self.assertFalse(self.a(self.t(), live={"g1"}))

    def test_already_tracked_session_is_not_adopted_again(self):
        self.assertFalse(self.a(self.t(), tracked={"g1"}))

    def test_glasses_session_in_an_ignored_folder_is_left_alone(self):
        t = self.t()
        t["cwd"] = "/srv/even-test/sub"
        adopt = lambda ignored: rc.should_adopt(t, now=1000, since=100, tracked=set(), live=set(),
                                                min_idle=20, ignored=ignored)
        self.assertFalse(adopt(["/srv/even-test"]))
        self.assertTrue(adopt(["/srv/even-tes"]))
        self.assertTrue(adopt([]))

    def test_glasses_sessions_from_before_adoption_was_switched_on_are_left_alone(self):
        self.assertFalse(self.a(self.t(created=50)))

    def test_terminal_and_phone_sessions_are_not_glasses_sessions(self):
        self.assertFalse(self.a(self.t(entrypoint="cli")))
        self.assertFalse(self.a(self.t(entrypoint="sdk-cli")))


class Trust(unittest.TestCase):
    PROMPT = """
 Accessing workspace:

 /home/alice

 Quick safety check: Is this a project you created or one you trust?
 ❯ No, exit
   Yes, I trust this folder
"""

    PROMPT_353 = """
 Trust this folder?

 /home/alice

 Files here can run code without asking. Learn more

 ❯ No, exit
   Yes, I trust this folder

 enter to confirm · esc to cancel
"""

    def test_the_2_1_353_prompt_folder_is_read(self):
        self.assertEqual(rc.trust_prompt_dir(self.PROMPT_353), "/home/alice")

    def test_prompt_folder_is_read(self):
        self.assertEqual(rc.trust_prompt_dir(self.PROMPT), "/home/alice")

    def test_normal_screen_is_not_a_prompt(self):
        self.assertIsNone(rc.trust_prompt_dir("❯ Reply with only the word: one\n● one\n"))

    def test_no_folder_is_answered_unless_configured(self):
        self.assertEqual(rc.AUTO_TRUST_DIRS, [])


class Host(unittest.TestCase):
    PANES = {100: "u1", 200: ""}

    def test_process_under_a_tagged_window_is_ours(self):
        self.assertEqual(rc.classify([300, 150, 100, 1], self.PANES, ""), "tmux")

    def test_process_in_your_own_window_is_external(self):
        self.assertEqual(rc.classify([300, 200, 1], self.PANES, ""), "external")

    def test_server_child_by_cgroup(self):
        self.assertEqual(rc.classify([300, 1], self.PANES, "0::/x/afield.service"), "server")

    def test_old_background_session_by_cgroup(self):
        # a Claude Code background session (claude daemon), e.g. a chat branched with a slash command
        self.assertEqual(rc.classify([300, 1], self.PANES, "0::/x/tmux-spawn-1.scope", "bg"), "daemon")
        # a daemon started by a chat in a window: that window is not the background session's
        self.assertEqual(rc.classify([300, 150, 100, 1], self.PANES, "", "bg"), "daemon")
        self.assertEqual(rc.classify([300, 1], self.PANES, "0::/x/tmux-spawn-1.scope", "interactive"), "external")


class Windows(unittest.TestCase):
    def test_live_window_is_left_alone(self):
        self.assertEqual(rc.windows_to_close([("@1", "u1", False)]), [])

    def test_dead_window_is_closed(self):
        self.assertEqual(rc.windows_to_close([("@1", "u1", True)]), ["@1"])

    def test_your_own_windows_are_never_touched(self):
        self.assertEqual(rc.windows_to_close([("@1", "", True), ("@2", "", False)]), [])

    def test_duplicate_windows_for_one_session_collapse_to_one(self):
        self.assertEqual(rc.windows_to_close([("@1", "u1", False), ("@2", "u1", False)]), ["@2"])

    def test_window_name_is_the_phone_title(self):
        self.assertEqual(rc.window_name({"title": "Ping ping", "name": "afield-52", "uuid": "aa32ff14-x"}),
                         "Ping ping")

    def test_window_name_falls_back_to_local_name(self):
        self.assertEqual(rc.window_name({"name": "afield-52", "uuid": "aa32ff14-x"}), "afield-52")

    def test_long_titles_are_shortened(self):
        self.assertEqual(len(rc.window_name({"title": "x" * 80, "uuid": "u"})), 30)


class Retire(unittest.TestCase):
    PROCS = [dict(pid=100, uuid="u1"), dict(pid=200, uuid="u2")]

    def test_session_is_found_from_the_process_that_asked(self):
        self.assertEqual(rc.session_of([555, 100, 1], self.PROCS), "u1")

    def test_no_session_when_run_outside_one(self):
        self.assertIsNone(rc.session_of([555, 1], self.PROCS))

    def test_archive_url_uses_the_cse_form_of_the_link(self):
        self.assertEqual(rc.archive_path("session_015ABC"), "/v1/code/sessions/cse_015ABC/archive")


class DeletedOnPhone(unittest.TestCase):
    def deleted(self, statuses, answer, others=("session_B",)):
        def api(_path, **_kw):
            if isinstance(answer, Exception):
                raise answer
            return answer
        with mock.patch.object(rc, "fetch_statuses", return_value=statuses), \
                mock.patch.object(rc, "api_request", api):
            return rc.link_deleted("session_A", others)

    LISTED = {"session_B": ("idle", 1)}
    GONE = rc.urllib.error.HTTPError("u", 404, "Not Found", {}, None)

    def test_gone_link_means_deleted(self):
        self.assertTrue(self.deleted(self.LISTED, self.GONE))

    def test_link_that_still_answers_is_not_deleted(self):
        self.assertFalse(self.deleted(self.LISTED, {"session_status": "archived"}))

    def test_other_failures_are_not_a_deletion(self):
        for err in (rc.urllib.error.HTTPError("u", 401, "no", {}, None),
                    rc.urllib.error.HTTPError("u", 500, "no", {}, None), OSError("offline")):
            self.assertFalse(self.deleted(self.LISTED, err))

    def test_another_account_or_an_unreadable_list_is_not_a_deletion(self):
        self.assertFalse(self.deleted({"session_Z": ("idle", 1)}, self.GONE))
        self.assertFalse(self.deleted({}, self.GONE))
        self.assertFalse(self.deleted(None, self.GONE))


class ArchivedOnPhone(unittest.TestCase):
    """statuses: {link: (status, updated_at)}."""

    def e(self, **kw):
        base = dict(uuid="u1", state="open", link="session_A", launched_at=0)
        base.update(kw)
        return base

    def r(self, entries, statuses, live=("u1", "u2")):
        return rc.archived_to_retire(entries, statuses, set(live), now=1000, grace=120)

    def test_running_session_archived_in_the_app_is_retired(self):
        self.assertEqual(self.r([self.e()], {"session_A": ("archived", 900)}), ["u1"])

    def test_session_that_archived_itself_at_shutdown_is_kept(self):
        # Every chat archives itself when the machine shuts down (reboot 2026-11-08).
        self.assertEqual(self.r([self.e()], {"session_A": ("archived", 510)}, live=()), [])

    def test_message_sent_while_the_machine_was_down_does_not_retire_it(self):
        # updated_at moves when you send a message, not when anything is archived.
        self.assertEqual(self.r([self.e()], {"session_A": ("archived", 990)}, live=()), [])

    def test_active_session_is_kept(self):
        self.assertEqual(self.r([self.e()], {"session_A": ("idle", 900)}), [])

    def test_session_missing_from_the_list_is_kept(self):
        self.assertEqual(self.r([self.e()], {}), [])

    def test_just_launched_session_is_kept_while_its_status_catches_up(self):
        self.assertEqual(self.r([self.e(launched_at=950)], {"session_A": ("archived", 800)}), [])

    def test_forgotten_and_linkless_entries_are_ignored(self):
        entries = [self.e(state="forgotten"), self.e(uuid="u2", link=None)]
        self.assertEqual(self.r(entries, {"session_A": ("archived", 900)}), [])


class Scope(unittest.TestCase):
    def test_only_the_served_folder_is_tracked(self):
        self.assertTrue(rc.in_scope("/home/u/afield", "/home/u/afield"))
        self.assertFalse(rc.in_scope("/home/u/afield-proto/d", "/home/u/afield"))
        self.assertFalse(rc.in_scope(None, "/home/u/afield"))


class Duplicates(unittest.TestCase):
    """A server child for a windowed session means the phone reached the server, not the window
    (2026-11-09: the window's Remote Control stood down with code 4090 and every phone message
    started a server child, which the old rule killed within 15s, mid-reply)."""

    def p(self, **kw):
        base = dict(uuid="u1", host="server", pid=10, status="idle", status_at=0)
        base.update(kw)
        return base

    def d(self, procs):
        return rc.duplicates_to_stop(procs, now_ms=60_000, min_idle_ms=10_000)

    def test_idle_server_child_is_stopped_when_window_copy_exists(self):
        self.assertEqual(self.d([self.p(), self.p(host="tmux", pid=20)]), [10])

    def test_busy_server_child_is_left_to_finish_your_reply(self):
        self.assertEqual(self.d([self.p(status="busy"), self.p(host="tmux", pid=20)]), [])

    def test_just_finished_server_child_waits_in_case_you_reply(self):
        self.assertEqual(self.d([self.p(status_at=55_000), self.p(host="tmux", pid=20)]), [])

    def test_single_processes_are_left_alone(self):
        self.assertEqual(self.d([self.p(), self.p(uuid="u2", host="tmux", pid=20)]), [])

    def test_external_terminal_is_never_stopped(self):
        self.assertEqual(self.d([self.p(host="external", pid=30), self.p(host="tmux", pid=20)]), [])


class TiedToServer(unittest.TestCase):
    """A chat started on the phone stays tied to the server it was created on: while that server
    runs, every phone message for it starts a second copy on the server, even though the chat
    lives in a window (seen 2026-11-15)."""

    def t(self, entries, children=(), age=600, server="s1"):
        return [e["uuid"] for e in rc.tied_to_server(entries, server, list(children), age, 30)]

    def test_moved_chat_is_untied_once_the_server_is_empty(self):
        self.assertEqual(self.t([entry(server_bound="s1")]), ["u1"])

    def test_server_answering_any_chat_is_not_restarted(self):
        self.assertEqual(self.t([entry(server_bound="s1")], children=["4242"]), [])

    def test_server_that_just_started_is_left_alone(self):
        self.assertEqual(self.t([entry(server_bound="s1")], age=5), [])

    def test_chats_from_an_earlier_server_are_already_untied(self):
        self.assertEqual(self.t([entry(server_bound="s0")]), [])

    def test_only_open_window_sessions_count(self):
        self.assertEqual(self.t([entry(server_bound="s1", state="closed"),
                                 entry(uuid="u2", server_bound="s1", host="server"),
                                 entry(uuid="u3")]), [])

    def test_no_server_running(self):
        self.assertEqual(self.t([entry(server_bound="s1")], server=None), [])


class GhostWindows(unittest.TestCase):
    def p(self, **kw):
        base = dict(uuid="u1", host="tmux", pid=20, status="busy", status_at=0)
        base.update(kw)
        return base

    def test_busy_window_with_a_server_copy_is_a_ghost(self):
        procs = [self.p(), self.p(host="server", pid=10, status="busy")]
        self.assertEqual([p["pid"] for p in rc.ghost_windows(procs)], [20])

    def test_idle_window_is_not(self):
        self.assertEqual(rc.ghost_windows([self.p(status="idle"), self.p(host="server", pid=10)]), [])

    def test_window_running_a_shell_command_is_working_too(self):
        self.assertEqual(len(rc.ghost_windows([self.p(status="shell"), self.p(host="server", pid=10)])), 1)

    def test_busy_window_alone_is_fine(self):
        self.assertEqual(rc.ghost_windows([self.p(), self.p(uuid="u2", host="server", pid=10)]), [])


class PhoneLink(unittest.TestCase):
    """2026-11-17: a chat's window stood down (4090) and stayed off the phone for
    25 minutes. The notice had scrolled off screen, so stood_down() never saw it; the session file
    had lost its bridgeSessionId all along."""

    NOW = 10_000

    def w(self, **kw):
        base = dict(uuid="u1", host="tmux", pid=20, status="idle", status_at=0, link="session_x")
        base.update(kw)
        return base

    def test_window_without_its_link_is_relaunched(self):
        self.assertTrue(rc.phone_lost(entry(link="session_x"), self.w(link=None), self.NOW))

    def test_connected_window_is_left_alone(self):
        self.assertFalse(rc.phone_lost(entry(link="session_x"), self.w(), self.NOW))

    def test_window_still_connecting_gets_a_minute(self):
        self.assertFalse(rc.phone_lost(entry(link="session_x", launched_at=self.NOW - 20), self.w(link=None), self.NOW))

    def test_session_that_never_had_a_link_is_not_a_loss(self):
        self.assertFalse(rc.phone_lost(entry(), self.w(link=None), self.NOW))

    def test_relaunched_at_most_every_five_minutes(self):
        self.assertFalse(rc.phone_lost(entry(link="session_x", phone_relaunch_at=self.NOW - 60),
                                       self.w(link=None), self.NOW))

    def test_list_says_the_phone_is_disconnected(self):
        self.assertIn("PHONE DISCONNECTED", rc.describe(self.w(link=None), entry(link="session_x")))
        self.assertNotIn("DISCONNECTED", rc.describe(self.w(), entry(link="session_x")))

    def test_server_restart_waits_for_new_window_to_settle(self):
        e = entry(server_bound="s1", launched_at=self.NOW - 5)
        settled = {"u1": self.w(status_at=(self.NOW - 30) * 1000)}
        self.assertEqual(rc.tied_to_server([e], "s1", [], 600, 30, settled, self.NOW), [])
        e["launched_at"] = self.NOW - 120
        self.assertEqual(len(rc.tied_to_server([e], "s1", [], 600, 30, settled, self.NOW)), 1)
        for not_ready in (self.w(link=None), self.w(status="busy"), self.w(status_at=(self.NOW - 1) * 1000), None):
            self.assertEqual(rc.tied_to_server([e], "s1", [], 600, 30, {"u1": not_ready}, self.NOW), [], not_ready)


class OneCopyPerSession(unittest.TestCase):
    """Replays 2026-11-15 through the real tick: a chat started on the phone, lives
    in a window; while its window is working, a phone message reaches the server, which starts a
    second copy. Afterwards only one copy may be working, and the chat must be untied from the
    server so the next phone message goes to the window."""

    UUID = "0c0ffee0-0000-4000-8000-000000000001"

    def setUp(self):
        self.calls = []
        self.server = {"invocation": "s1", "children": []}
        self.registry = {self.UUID: dict(uuid=self.UUID, state="open", host="server", invocation="s1",
                                         cwd="/srv", name="chat", link="session_x", absent=0)}
        self.procs = []
        fakes = dict(
            tmux_ready=lambda: True,
            invocations=lambda: {"server": self.server["invocation"], "tmux": "t1", "even": None,
                                 "even_expected": False, "server_restarts": 0, "even_restarts": 0},
            record_all_restarts=lambda *a: None,
            tmux_panes=lambda: [("@9", self.UUID, False, 200, "chat")] if self.window() else [],
            live_processes=lambda panes: [dict(p) for p in self.procs],
            load=lambda: self.registry,
            save=lambda reg: None,
            contracts_paused=lambda: False,
            oom_kills=lambda: 0,
            wrap_now=lambda state, expected: False,
            has_conversation=lambda cwd, uuid: True,
            in_scope=lambda cwd, served: True,
            tmux=lambda *args: self.calls.append(("tmux",) + args),
            stop_process=self.stop,
            launch=self.launch,
            server_children=lambda: list(self.server["children"]),
            seconds_since_start=lambda unit: 600,
            capture_screens=lambda ids: {},
            recent_transcripts=lambda: [],
            adopt_since=lambda: 0,
            transcript_mtime=lambda cwd, uuid: 0,
            slice_memory=lambda: 0,
            sync_windows=lambda reg, panes: None,
            log=lambda msg: self.calls.append(("log", msg)),
            # the same call on either platform: the test is about the supervisor's decision
            service_control=lambda action, unit: self.fake_run(["systemctl", "--user", action, unit]) and True,
        )
        self.saved_attrs = {k: getattr(rc, k) for k in fakes}
        for k, v in fakes.items():
            setattr(rc, k, v)
        self.real_run = rc.subprocess.run
        rc.subprocess.run = self.fake_run

    def tearDown(self):
        for k, v in self.saved_attrs.items():
            setattr(rc, k, v)
        rc.subprocess.run = self.real_run

    # the world the tick sees
    def window(self):
        return next((p for p in self.procs if p["host"] == "tmux"), None)

    def stop(self, proc):
        self.calls.append(("stop", proc["host"]))
        self.procs = [p for p in self.procs if p["pid"] != proc["pid"]]
        self.server["children"] = [c for c in self.server["children"] if c != str(proc["pid"])]
        return True

    def launch(self, entry, wrapped, invs):
        self.calls.append(("launch",))
        entry.update(host="tmux", invocation="t1")
        self.procs = [p for p in self.procs if p["host"] != "tmux"]  # a relaunch replaces the window
        self.procs.append(dict(pid=200, uuid=self.UUID, host="tmux", status="idle", status_at=0,
                               cwd="/srv", name="chat", link="session_x"))
        return True

    def fake_run(self, cmd, **kw):
        self.calls.append(("run",) + tuple(cmd))
        if cmd[:3] == ["systemctl", "--user", "restart"] and cmd[3] == rc.SERVER_UNIT:
            self.server.update(invocation="s2", children=[])
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def phone_message_reaches_server(self, status="busy", at=None):
        self.procs.append(dict(pid=100, uuid=self.UUID, host="server", status=status,
                               status_at=at if at is not None else rc.time.time() * 1000,
                               cwd="/srv", name="chat", link="session_x"))
        self.server["children"].append("100")

    def working(self):
        return [p for p in self.procs if p["status"] != "idle"]

    def restarts(self):
        return [c for c in self.calls if c[:4] == ("run", "systemctl", "--user", "restart")]

    def test_moved_chat_is_untied_from_the_server_once(self):
        state = {}
        # 1. The phone chat is answered on the server, goes idle, and is moved into a window.
        self.phone_message_reaches_server(status="idle", at=0)
        rc.tick(state)
        self.assertIn(("launch",), self.calls)
        self.assertEqual(self.registry[self.UUID]["server_bound"], "s1")
        self.assertEqual([p["host"] for p in self.procs], ["tmux"])
        self.assertEqual(self.restarts(), [])  # one change per tick

        # 2. The server is now empty, so the next tick restarts it: the chat is untied.
        rc.tick(state)
        self.assertEqual(len(self.restarts()), 1)
        self.assertEqual(self.server["invocation"], "s2")

        # 3. A restarted server has nothing tied to it, so it is not restarted again.
        state["untied_at"] = 0
        rc.tick(state)
        self.assertEqual(len(self.restarts()), 1)

    def test_server_busy_with_another_chat_is_not_restarted(self):
        state = {}
        self.phone_message_reaches_server(status="idle", at=0)
        rc.tick(state)
        self.server["children"].append("555")  # another phone chat is being answered
        rc.tick(state)
        self.assertEqual(self.restarts(), [])
        self.server["children"].remove("555")
        state["untied_at"] = 0
        rc.tick(state)
        self.assertEqual(len(self.restarts()), 1)

    def lose_the_phone_link(self, deleted, sync=True):
        """One tick with an idle window whose phone link is gone; returns link_deleted's mock."""
        self.launch(self.registry[self.UUID], False, {})
        self.registry[self.UUID].update(state="open", link="session_x")
        self.registry["other"] = dict(uuid="other", state="forgotten", link="session_y")
        self.procs[0]["link"] = None
        self.calls.clear()
        with mock.patch.object(rc, "ARCHIVE_SYNC", sync), mock.patch.object(rc, "start_remember"), \
                mock.patch.object(rc, "close_window", lambda w, why: self.calls.append(("close", w, why))), \
                mock.patch.object(rc, "link_deleted", return_value=deleted) as asked:
            rc.tick({})
        return asked

    def test_chat_deleted_in_the_app_is_retired_not_restarted(self):
        self.lose_the_phone_link(True).assert_called_once_with("session_x", ["session_y"])
        self.assertEqual(self.registry[self.UUID]["state"], "forgotten")
        self.assertIn(("close", "@9", "deleted in the app"), self.calls)
        self.assertNotIn(("launch",), self.calls)

    def test_lost_link_of_a_chat_not_deleted_is_relaunched(self):
        self.lose_the_phone_link(False)
        self.assertEqual(self.registry[self.UUID]["state"], "open")
        self.assertIn(("launch",), self.calls)

    def test_with_archive_sync_off_the_api_is_not_asked(self):
        self.lose_the_phone_link(True, sync=False).assert_not_called()
        self.assertIn(("launch",), self.calls)

    def test_window_mid_reply_stops_when_a_server_copy_takes_the_phone(self):
        state = {}
        self.launch(self.registry[self.UUID], False, {})
        self.procs[0]["status"] = "busy"  # the window is working on a reply, editing files
        self.phone_message_reaches_server(status="busy")
        self.calls.clear()
        rc.tick(state)
        self.assertIn(("tmux", "send-keys", "-t", "@9", "Escape"), self.calls)
        self.procs[0]["status"] = "idle"  # what Esc does
        self.assertEqual([p["host"] for p in self.working()], ["server"])  # one copy works
        # The busy server copy is answering you: nothing is stopped, launched or restarted.
        self.assertFalse([c for c in self.calls if c[0] in ("stop", "launch", "run")])

        # It finishes and goes idle: it is stopped, the window relaunched and the chat tied to this
        # server, which is restarted on the next tick.
        self.procs[1].update(status="idle", status_at=0)
        self.calls.clear()
        rc.tick(state)
        self.assertEqual([c for c in self.calls if c[0] in ("stop", "launch")], [("stop", "server"), ("launch",)])
        self.assertEqual([p["host"] for p in self.procs], ["tmux"])
        rc.tick(state)
        self.assertEqual(self.server["invocation"], "s2")

    def test_esc_is_sent_once_not_every_tick(self):
        state = {}
        self.launch(self.registry[self.UUID], False, {})
        self.procs[0]["status"] = "busy"
        self.phone_message_reaches_server(status="busy")
        rc.tick(state)
        rc.tick(state)
        self.assertEqual(sum(1 for c in self.calls if c[:2] == ("tmux", "send-keys")), 1)

    def test_window_that_lost_its_phone_link_is_relaunched_once(self):
        state = {}
        self.launch(self.registry[self.UUID], False, {})
        self.registry[self.UUID].update(launched_at=0, server_bound="s0")
        self.procs[0]["link"] = None  # stood down; the notice scrolled off screen
        self.calls.clear()
        rc.tick(state)
        self.assertEqual([c for c in self.calls if c[0] in ("stop", "launch")], [("stop", "tmux"), ("launch",)])
        self.procs[0]["link"] = None  # still no link (offline?): not relaunched again every tick
        self.calls.clear()
        rc.tick(state)
        self.assertFalse([c for c in self.calls if c[0] in ("stop", "launch")])


class StoodDown(unittest.TestCase):
    SCREEN = """
● Remote Control disconnected — another connection took over this
  session (usually another device or Claude Code session) — this device
  is standing down (code 4090)
────────────────────────────────────────────────────────────────────────────────
❯
"""

    def test_window_that_lost_its_phone_connection_is_seen(self):
        self.assertTrue(rc.stood_down(self.SCREEN))

    def test_normal_window_is_fine(self):
        self.assertFalse(rc.stood_down("● /remote-control is active\n❯ \n"))

    def test_reconnected_after_standing_down_is_fine(self):
        self.assertFalse(rc.stood_down(self.SCREEN + "\n● /remote-control is active · Continue here\n❯\n"))


class Selection(unittest.TestCase):
    def test_newest_first_up_to_limit(self):
        c = [dict(uuid="old", mtime=1), dict(uuid="new", mtime=3), dict(uuid="mid", mtime=2)]
        self.assertEqual([x["uuid"] for x in rc.select_reopen(c, live_count=4, limit=6, now=10, max_age=100)],
                         ["new", "mid"])

    def test_dormant_sessions_are_skipped(self):
        c = [dict(uuid="old", mtime=1)]
        self.assertEqual(rc.select_reopen(c, live_count=0, limit=6, now=1000, max_age=100), [])


class Revive(unittest.TestCase):
    def test_forgotten_entry_comes_back_closed_with_its_link_and_title(self):
        e = rc.revive_entry(dict(uuid="u1", state="forgotten", cwd="/a"), "u1", "/a",
                            "session_X", "rctest")
        self.assertEqual((e["state"], e["link"], e["title"], e["name"], e["cwd"]),
                         ("closed", "session_X", "rctest", "rctest", "/a"))

    def test_untracked_session_without_link_or_title_is_named_by_id(self):
        e = rc.revive_entry(None, "abcdef12-0000", "/a", None, None)
        self.assertEqual(e["name"], "abcdef12")
        self.assertNotIn("link", e)
        self.assertNotIn("title", e)

    def test_known_link_wins_over_transcript_link(self):
        e = rc.revive_entry(dict(uuid="u1", link="session_OLD"), "u1", "/a", "session_NEW", None)
        self.assertEqual(e["link"], "session_OLD")

    def test_title_falls_back_to_what_the_old_entry_knew(self):
        e = rc.revive_entry(dict(uuid="u1", title="Old title"), "u1", "/a", None, None)
        self.assertEqual((e["name"], e["title"]), ("Old title", "Old title"))


class LocateTranscript(unittest.TestCase):
    def setUp(self):
        import tempfile, json
        self.dir = tempfile.mkdtemp()
        self.saved = rc.PROJECTS_DIR
        rc.PROJECTS_DIR = self.dir
        os.makedirs(f"{self.dir}/-w")
        self.uuid = "f00dcafe-1111-4222-8333-444455556666"
        with open(f"{self.dir}/-w/{self.uuid}.jsonl", "w") as fh:
            fh.write(json.dumps({"type": "summary"}) + "\n")
            fh.write(json.dumps({"type": "user", "cwd": self.dir}) + "\n")
            fh.write(json.dumps({"type": "bridge-session", "bridgeSessionId": "cse_A"}) + "\n")
            fh.write(json.dumps({"type": "bridge-session", "bridgeSessionId": "cse_B"}) + "\n")

    def tearDown(self):
        rc.PROJECTS_DIR = self.saved

    def test_finds_uuid_folder_and_latest_link_from_a_prefix(self):
        self.assertEqual(rc.locate_transcript("f00dcafe"), (self.uuid, self.dir, "session_B"))

    def test_unknown_id_is_refused(self):
        with self.assertRaises(SystemExit):
            rc.locate_transcript("00000000")

    def test_a_name_is_not_an_id(self):
        with self.assertRaises(SystemExit):
            rc.locate_transcript("rctest")



class Titles(unittest.TestCase):
    """Phone titles are fetched before the lock is taken and applied inside the tick."""

    def test_only_open_sessions_with_a_link_and_a_stale_title_are_due(self):
        reg = {"a": dict(uuid="a", state="open", link="session_a", title_at=0),
               "b": dict(uuid="b", state="open", link="session_b", title_at=1000),
               "c": dict(uuid="c", state="closed", link="session_c"),
               "d": dict(uuid="d", state="open")}
        self.assertEqual(rc.titles_due(reg, now=1000 + rc.TITLE_REFRESH_SECONDS), ["session_a"])

    def test_at_most_two_per_tick(self):
        reg = {str(i): dict(uuid=str(i), state="open", link=f"session_{i}") for i in range(5)}
        self.assertEqual(len(rc.titles_due(reg, now=10**9)), 2)

    def test_fetched_title_is_applied_and_a_failed_fetch_keeps_the_old_one(self):
        reg = {"a": dict(uuid="a", state="open", link="session_a", title="old"),
               "b": dict(uuid="b", state="open", link="session_b", title="keep")}
        rc.apply_titles(reg, {"session_a": "new", "session_b": None}, now=50)
        self.assertEqual((reg["a"]["title"], reg["b"]["title"]), ("new", "keep"))
        self.assertEqual(reg["b"]["title_at"], 50)  # not retried every tick

    def test_a_session_forgotten_meanwhile_is_left_alone(self):
        reg = {"a": dict(uuid="a", state="forgotten")}
        rc.apply_titles(reg, {"session_a": "new"}, now=50)
        self.assertNotIn("title", reg["a"])


class Describe(unittest.TestCase):
    def test_open_but_not_running_under_the_cap_is_starting(self):
        self.assertEqual(rc.describe(None, dict(uuid="u", state="open"), running=2, limit=6), "starting")

    def test_open_but_not_running_at_the_cap_is_queued(self):
        self.assertIn("queued", rc.describe(None, dict(uuid="u", state="open"), running=6, limit=6))

    def test_failed_says_how_to_fix_it(self):
        self.assertIn("reopen", rc.describe(None, dict(uuid="u", state="failed")))

    def test_closed_is_closed(self):
        self.assertEqual(rc.describe(None, dict(uuid="u", state="closed")), "closed")


class Untracked(unittest.TestCase):
    def t(self, uuid, mtime):
        return dict(uuid=uuid, mtime=mtime)

    def test_forgotten_and_never_tracked_are_listed_newest_first(self):
        reg = {"f": dict(uuid="f", state="forgotten"), "o": dict(uuid="o", state="open")}
        rows = rc.untracked(reg, [self.t("f", 10), self.t("o", 30), self.t("n", 20)], now=40, max_age=100)
        self.assertEqual([r["uuid"] for r in rows], ["n", "f"])

    def test_old_chats_are_left_out(self):
        self.assertEqual(rc.untracked({}, [self.t("n", 0)], now=1000, max_age=100), [])


class EvenOptional(unittest.TestCase):
    """Even Terminal (the glasses) is optional: install.sh --with-even."""

    def test_up_means_wrapped(self):
        self.assertTrue(rc.wrap_choice(up=True, expected=True, waited=0))

    def test_not_installed_means_no_wait_and_no_wrapper(self):
        self.assertIs(rc.wrap_choice(up=False, expected=False, waited=0), False)

    def test_installed_but_down_waits_then_goes_without(self):
        self.assertIsNone(rc.wrap_choice(up=False, expected=True, waited=10, limit=90))
        self.assertIs(rc.wrap_choice(up=False, expected=True, waited=90, limit=90), False)

    def wrapped_entry(self):
        return entry(wrapped=True, even="e1", launched_at=0)

    def test_wrapped_session_waits_for_an_installed_even_to_come_back(self):
        invs = dict(server="s1", tmux="t1", even=None, even_expected=True)
        self.assertEqual(rc.decide(self.wrapped_entry(), set(), invs, False, now=1000), "none")

    def test_wrapped_session_is_reopened_once_even_is_removed(self):
        invs = dict(server="s1", tmux="t1", even=None, even_expected=False)
        self.assertEqual(rc.decide(self.wrapped_entry(), set(), invs, False, now=1000), "reopen")


class DiedBeforeItRan(unittest.TestCase):
    """The whole sequence behind the 2026-12-12 torrent chat, with launch and record_live for real."""

    def launch(self, e, wrapped):
        with mock.patch.object(rc, "keep_link"), mock.patch.object(rc, "tmux_panes", return_value=[]), \
                mock.patch.object(rc, "close_window"), mock.patch.object(rc, "even_up", return_value=True), \
                mock.patch.object(rc, "log"), \
                mock.patch.object(rc, "tmux", return_value=mock.Mock(stdout="@9\n", stderr="")):
            self.assertTrue(rc.launch(e, wrapped, {"tmux": "t1", "even": "e1"}))

    def test_launch_says_it_has_not_run_yet_and_seeing_it_run_clears_that(self):
        e = entry(cwd=rc.SERVED_DIR, name="n", uuid="u1")
        self.launch(e, True)
        self.assertIs(e["came_up"], False)
        proc = dict(host="tmux", cwd=rc.SERVED_DIR, uuid="u1", name="n", link=None, status="idle")
        with mock.patch.object(rc, "has_conversation", return_value=True):
            rc.record_live({"u1": e}, [proc], {"tmux": "t1", "even": "e1"})
        self.assertIs(e["came_up"], True)

    def test_a_chat_whose_windows_keep_dying_is_never_taken_for_closed(self):
        e = entry(cwd=rc.SERVED_DIR, name="n", uuid="u1", attempts=0)
        now = 1_000_000
        for _ in range(rc.MAX_ATTEMPTS):
            self.launch(e, True)
            for age in (10, 120, 3600):  # inside the grace, just after it, much later
                e["launched_at"] = now - age
                for absent in (0, 1, 2):
                    e["absent"] = absent
                    self.assertEqual(rc.decide(e, set(), {"tmux": "t1", "even": "e1"}, False, now), "reopen")



class ProcessHelpers(unittest.TestCase):
    """The same answers from /proc (Linux) and from ps (macOS)."""

    def both(self, check):
        check()
        if rc.ON_LINUX and shutil.which("ps"):  # Linux can also try the ps path; a Mac has no /proc
            with mock.patch.object(rc, "ON_LINUX", False):
                check()

    def test_parent_of_this_process(self):
        self.both(lambda: self.assertEqual(rc.parent_pid(os.getpid()), os.getppid()))

    def test_unknown_process_has_no_parent_size_or_life(self):
        gone = 2**22 + 12345
        self.both(lambda: self.assertIsNone(rc.parent_pid(gone)))
        self.both(lambda: self.assertIsNone(rc.rss_bytes(gone)))
        self.both(lambda: self.assertFalse(rc.pid_alive(gone)))

    def test_this_process_is_alive_and_has_a_size(self):
        self.both(lambda: self.assertTrue(rc.pid_alive(os.getpid())))
        self.both(lambda: self.assertGreater(rc.rss_bytes(os.getpid()), 0))

    def test_ancestors_start_at_the_process_and_climb(self):
        chain = rc.ancestors(os.getpid())
        self.assertEqual(chain[0], os.getpid())
        self.assertEqual(chain[1], os.getppid())

    def test_macos_start_time_is_what_ps_prints_squeezed(self):
        # Seen on a MacBook: session file procStart "Sun Dec 13 09:21:37 2026"; ps pads a one-digit day.
        with mock.patch.object(rc, "ON_LINUX", False), \
                mock.patch.object(rc, "ps_value", return_value="Thu Dec  3 09:21:37 2026"):
            self.assertEqual(rc.proc_start(1), "Thu Dec 3 09:21:37 2026")
            self.assertTrue(rc.pid_is_current(1, "Thu Dec 3 09:21:37 2026"))
            self.assertTrue(rc.pid_is_current(1, "Thu Dec  3 09:21:37 2026"))
            self.assertTrue(rc.pid_is_current(1, None))
            self.assertFalse(rc.pid_is_current(1, "Thu Dec 3 09:21:38 2026"))  # a reused pid
        with mock.patch.object(rc, "ON_LINUX", False), mock.patch.object(rc, "ps_value", return_value=None):
            self.assertFalse(rc.pid_is_current(2**22 + 12345, None))

    def test_ps_is_asked_for_utc_in_the_c_locale(self):
        # Found on a Mac in Singapore: procStart said 09:21:36 and the local clock 17:21:36, so every
        # session failed SESS-2 and moving chats was paused. A user's locale also reorders the words.
        seen = {}

        def fake_run(args, **kw):
            seen.update(kw["env"])
            return mock.Mock(stdout="Mon Dec 14 09:21:36 2026\n")
        with mock.patch.object(rc.subprocess, "run", fake_run), \
                mock.patch.dict(os.environ, {"TZ": "Asia/Singapore", "LC_ALL": "en_SG.UTF-8"}):
            self.assertEqual(rc.ps_value(1, "lstart"), "Mon Dec 14 09:21:36 2026")
        self.assertEqual((seen["TZ"], seen["LC_ALL"]), ("UTC", "C"))

    @unittest.skipUnless(shutil.which("ps"), "needs ps")
    def test_ps_start_time_ignores_the_users_time_zone(self):
        with mock.patch.dict(os.environ, {"TZ": "Asia/Singapore", "LC_ALL": "en_SG.UTF-8"}):
            local = rc.ps_value(os.getpid(), "lstart")
        with mock.patch.dict(os.environ, {"TZ": "UTC", "LC_ALL": "C"}):
            utc = rc.ps_value(os.getpid(), "lstart")
        self.assertEqual(local, utc)

    def test_this_process_start_time_is_current_on_this_platform(self):
        self.assertTrue(rc.pid_is_current(os.getpid(), rc.proc_start(os.getpid())))
        self.assertFalse(rc.pid_is_current(os.getpid(), "not a start time"))


# What `launchctl print gui/501/com.apple.MENotificationService` printed on macOS 27.2.1 (an M4 MacBook Air),
# cut down: the service's own lines are one tab deep, the blocks below them two.
LAUNCHCTL_RUNNING = (
    "gui/501/com.apple.MENotificationService = {\n\tactive count = 2\n\tpath = /System/x.plist\n"
    "\ttype = LaunchAgent\n\tstate = running\n\n\tprogram = /System/x\n\tinherited environment = {\n"
    "\t\tSSH_AUTH_SOCK => /var/run/x\n\t}\n\n\tenvironment = {\n\t\tXPC_SERVICE_NAME => x\n\t}\n\n"
    "\tdomain = gui/501 [100020]\n\truns = 1\n\tpid = 847\n\timmediate reason = xpc event\n"
    "\tlast exit code = (never exited)\n\n\tevent triggers = {\n\t\tcom.apple.x => {\n"
    "\t\t\tstate = 9\n\t\t\tpid = 1\n\t\t}\n\t}\n}\n")


class Launchd(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(rc.launchd_label("afield.service"), "com.afield")
        self.assertEqual(rc.launchd_label("afield-tmux.service"), "com.afield.tmux")
        self.assertEqual(rc.launchd_label("afield-supervisor.service"), "com.afield.supervisor")

    def test_parses_the_service_lines_and_ignores_nested_blocks(self):
        self.assertEqual(rc.parse_launchctl_print(LAUNCHCTL_RUNNING),
                         {"state": "running", "runs": "1", "pid": "847"})  # not the nested state = 9 / pid = 1

    def test_a_service_that_is_not_loaded_parses_to_nothing(self):
        self.assertEqual(rc.parse_launchctl_print('Bad request.\nCould not find service "x" in domain for user gui: 501\n'), {})

    def test_running_service_is_active_with_an_invocation_that_changes_on_restart(self):
        info = rc.parse_launchctl_print(LAUNCHCTL_RUNNING)
        a = rc.launchd_properties("afield.service", info, True, "Sun Dec 13 09:21:37 2026")
        b = rc.launchd_properties("afield.service", dict(info, pid="900"), True, "Sun Dec 13 09:30:00 2026")
        self.assertEqual((a["ActiveState"], a["MainPID"], a["NRestarts"], a["UnitFileState"]),
                         ("active", "847", "0", "enabled"))
        self.assertEqual(a["InvocationID"], "847:Sun Dec 13 09:21:37 2026")
        self.assertNotEqual(a["InvocationID"], b["InvocationID"])

    def test_restart_count_is_runs_minus_one(self):
        info = dict(rc.parse_launchctl_print(LAUNCHCTL_RUNNING), runs="4")
        self.assertEqual(rc.launchd_properties("afield.service", info, True, "x")["NRestarts"], "3")

    def test_stopped_service_is_inactive_and_has_no_invocation(self):
        p = rc.launchd_properties("afield.service", {}, False)
        self.assertEqual((p["ActiveState"], p["InvocationID"], p["MainPID"], p["UnitFileState"]),
                         ("inactive", "", "0", "disabled"))
        waiting = rc.launchd_properties("afield.service", {"state": "spawn scheduled", "runs": "2"}, True)
        self.assertEqual(waiting["ActiveState"], "activating")  # KeepAlive between restarts: not down for good

    def test_launchd_show_runs_launchctl_per_unit(self):
        calls = []

        def fake_run(args, **kw):
            calls.append(args)
            if args[2].endswith("com.afield"):
                return mock.Mock(returncode=0, stdout=LAUNCHCTL_RUNNING)
            return mock.Mock(returncode=113, stdout="")
        with mock.patch.object(rc, "ON_LINUX", False), mock.patch.object(rc.subprocess, "run", fake_run), \
                mock.patch.object(rc, "proc_start", return_value="T"):
            shown = rc.units_show(["afield.service", "afield-tmux.service"], ["ActiveState"])
        self.assertEqual(calls[0][:2], ["launchctl", "print"])
        self.assertEqual(calls[0][2], f"gui/{os.getuid()}/com.afield")
        self.assertEqual(shown["afield.service"]["ActiveState"], "active")
        self.assertEqual(shown["afield-tmux.service"]["ActiveState"], "inactive")

    def test_process_table_and_descendants(self):
        table = rc.parse_ps_table("  1     0  100\n 10     1  2000\n 11    10  3000\n 12    11  4000\n 20     1  500\nbad line\n")
        self.assertEqual(len(table), 5)
        self.assertEqual(rc.descendants(table, [10]), {10, 11, 12})
        self.assertEqual(rc.descendants(table, [0, None]), set())

    def test_elapsed_time(self):
        self.assertEqual(rc.parse_etime("05:23"), 323)
        self.assertEqual(rc.parse_etime(" 01:05:23\n"), 3923)
        self.assertEqual(rc.parse_etime("2-01:05:23"), 2 * 86400 + 3923)
        self.assertIsNone(rc.parse_etime("garbage"))

    def test_afield_memory_on_a_mac_is_its_own_process_trees(self):
        table = [(1, 0, 100), (10, 1, 2000), (11, 10, 3000), (20, 1, 500), (30, 1, 7000), (31, 30, 1000)]
        mains = {"afield.service": "30", "afield-tmux.service": "10"}
        with mock.patch.object(rc, "ON_LINUX", False), mock.patch.object(rc, "process_table", return_value=table), \
                mock.patch.object(rc, "unit_property", side_effect=lambda u, p: mains[u]):
            self.assertEqual(rc.slice_memory(), (2000 + 3000 + 7000 + 1000) * 1024)
            self.assertEqual(rc.oom_kills(), 0)

    def test_starting_a_service_that_is_not_loaded_bootstraps_it_first(self):
        calls = []
        with mock.patch.object(rc, "ON_LINUX", False), \
                mock.patch.object(rc.subprocess, "run", lambda args, **kw: calls.append(args) or mock.Mock()), \
                mock.patch.object(rc, "launchd_show", return_value={"afield.service": {"MainPID": "0"}}), \
                mock.patch.object(rc.os.path, "exists", return_value=True):
            rc.service_control("restart", "afield.service")
        self.assertEqual([c[1] for c in calls], ["bootstrap", "kickstart"])
        self.assertIn("-k", calls[1])
        self.assertTrue(calls[1][-1].endswith("/com.afield"))


class PlatformWords(unittest.TestCase):
    def test_log_and_status_hints_name_the_right_tool(self):
        with mock.patch.object(rc, "ON_LINUX", True):
            self.assertEqual(rc.log_hint("afield.service"), "journalctl --user -u afield.service")
            self.assertEqual(rc.status_hint("afield-tmux.service"), "systemctl --user status afield-tmux")
        with mock.patch.object(rc, "ON_LINUX", False):
            self.assertTrue(rc.log_hint("afield.service").endswith("/Library/Logs/afield/afield.log"))
            self.assertTrue(rc.log_hint("afield-tmux.service").endswith("/tmux.log"))
            self.assertEqual(rc.status_hint("afield-tmux.service"), f"launchctl print gui/{os.getuid()}/com.afield.tmux")

    def test_server_health_words_point_at_the_log_of_this_platform(self):
        with mock.patch.object(rc, "ON_LINUX", False):
            ok, words = rc.server_health("inactive", [], 1000)
        self.assertFalse(ok)
        self.assertIn("tail -f", words)
        self.assertNotIn("journalctl", words)

    def test_retire_note_runs_as_a_detached_process_on_a_mac_not_a_systemd_unit(self):
        d = tempfile.mkdtemp()
        note = os.path.join(d, "t.jsonl")
        open(note, "w").close()
        launched = []
        with mock.patch.object(rc, "ON_LINUX", False), mock.patch.object(rc, "MAC_LOGS", d), \
                mock.patch.object(rc, "RETIRE_SAVES_MEMORY", True), mock.patch.object(rc, "remember_status"), \
                mock.patch.object(rc.subprocess, "Popen", lambda cmd, **kw: launched.append((cmd, kw))):
            self.assertTrue(rc.start_remember("0c0ffee0-0000-4000-8000-000000000001", note, "t"))
        cmd, kw = launched[0]
        self.assertNotIn("systemd-run", cmd)
        self.assertEqual(cmd[1:2], ["-I"])
        self.assertIn("remember", cmd)
        self.assertIs(kw["start_new_session"], True)


class OneTimeSetup(unittest.TestCase):
    """The two questions Claude Code asks at a keyboard, which launchd cannot answer."""
    # The log text a Mac wrote while the server kept exiting at the question (14 Dec 2026).
    STUCK = ("Take this session with you and pick up right where you left off on any device.\n\n"
             "Enable Remote Control? (y/n) \nRemote Control did not start: \"Enable Remote Control?\" got no answer. "
             "Run `claude remote-control` at a terminal and answer y once; it won't ask again.\n")
    UP = ("[2026-12-14T09:31:10.863Z] Serving /Users/me/afield-chats · Spawn mode: same-dir\n"
          "[2026-12-14T09:31:10.870Z] Ready\n")

    def test_the_question_is_pending_while_the_server_keeps_stopping_at_it(self):
        self.assertTrue(rc.remote_control_prompt_pending(self.STUCK * 3))

    def test_it_is_not_pending_once_the_server_is_ready(self):
        self.assertFalse(rc.remote_control_prompt_pending(self.STUCK + self.UP))
        self.assertFalse(rc.remote_control_prompt_pending(self.UP))
        self.assertFalse(rc.remote_control_prompt_pending(""))

    def test_a_later_stop_at_the_question_counts_again(self):
        self.assertTrue(rc.remote_control_prompt_pending(self.UP + self.STUCK))

    def test_folder_trust_comes_from_the_folder_or_a_parent(self):
        home = os.path.realpath(tempfile.mkdtemp())
        sub = os.path.join(home, "chats", "a")
        os.makedirs(sub)
        yes = {"projects": {os.path.join(home, "chats"): {"hasTrustDialogAccepted": True}}}
        self.assertTrue(rc.folder_trusted(os.path.join(home, "chats"), yes))
        self.assertTrue(rc.folder_trusted(sub, yes))
        self.assertFalse(rc.folder_trusted(home, yes))
        self.assertFalse(rc.folder_trusted(sub, {"projects": {os.path.join(home, "chats"): {"hasTrustDialogAccepted": False}}}))

    def test_odd_claude_json_never_counts_as_trust(self):
        for data in ({}, None, [], {"projects": None}, {"projects": {"/x": "yes"}}, {"projects": []}):
            self.assertFalse(rc.folder_trusted("/x", data))

    def test_setup_check_says_what_is_missing_and_exits_3_when_the_server_waits(self):
        with tempfile.TemporaryDirectory() as d:
            claude_json, log = os.path.join(d, "claude.json"), os.path.join(d, "afield.log")
            with open(log, "w") as fh:
                fh.write(self.STUCK)
            err = io.StringIO()
            with mock.patch.object(rc, "CLAUDE_JSON", claude_json), mock.patch.object(rc, "MAC_LOGS", d), \
                    mock.patch.object(rc, "SERVED_DIR", d), mock.patch("sys.stderr", err):
                self.assertEqual(rc.cmd_setup_check(wait=0), 3)
            self.assertIn("trust this folder", err.getvalue())
            self.assertIn("afield enable-remote-control", err.getvalue())
            with open(log, "w") as fh:
                fh.write(self.UP)
            with open(claude_json, "w") as fh:
                json.dump({"projects": {os.path.realpath(d): {"hasTrustDialogAccepted": True}}}, fh)
            err = io.StringIO()
            with mock.patch.object(rc, "CLAUDE_JSON", claude_json), mock.patch.object(rc, "MAC_LOGS", d), \
                    mock.patch.object(rc, "SERVED_DIR", d), mock.patch("sys.stderr", err):
                self.assertEqual(rc.cmd_setup_check(wait=0), 0)
            self.assertEqual(err.getvalue(), "")


class LaunchAgents(unittest.TestCase):
    def plists(self, **kw):
        args = dict(served="/Users/u/afield", path_dirs=["/opt/homebrew/bin", "/Users/u/.local/bin"],
                    python="/opt/homebrew/bin/python3", afield_bin="/Users/u/.local/bin/afield",
                    claude="/opt/homebrew/bin/claude", tmux_bin="/opt/homebrew/bin/tmux", home="/Users/u",
                    logs="/Users/u/Library/Logs/afield")
        args.update(kw)
        return rc.launchd_plists(**args)

    def test_three_agents_with_the_labels_launchd_show_looks_for(self):
        self.assertEqual(sorted(self.plists()), ["com.afield", "com.afield.supervisor", "com.afield.tmux"])
        for unit in (rc.SERVER_UNIT, rc.TMUX_UNIT, "afield-supervisor.service"):
            self.assertIn(rc.launchd_label(unit), self.plists())

    def test_server_runs_claude_remote_control_without_a_server_owned_session(self):
        server = self.plists()["com.afield"]
        self.assertEqual(server["ProgramArguments"],
                         ["/opt/homebrew/bin/claude", "remote-control", "--no-create-session-in-dir"])
        self.assertEqual(server["WorkingDirectory"], "/Users/u/afield")
        self.assertNotIn("--continue", server["ProgramArguments"])

    def test_supervisor_runs_the_isolated_installed_script(self):
        sup = self.plists()["com.afield.supervisor"]
        self.assertEqual(sup["ProgramArguments"], ["/opt/homebrew/bin/python3", "-I", "/Users/u/.local/bin/afield", "supervise"])

    def test_every_agent_restarts_itself_logs_to_a_file_and_has_utf8_and_a_path_that_finds_claude(self):
        for label, plist in self.plists().items():
            self.assertIs(plist["KeepAlive"], True, label)
            self.assertIs(plist["RunAtLoad"], True, label)
            self.assertGreaterEqual(plist["ThrottleInterval"], 5, label)
            self.assertTrue(plist["StandardOutPath"].startswith("/Users/u/Library/Logs/afield/"), label)
            self.assertEqual(plist["EnvironmentVariables"]["LANG"], "en_US.UTF-8", label)
            path = plist["EnvironmentVariables"]["PATH"].split(":")
            self.assertEqual(path[:2], ["/opt/homebrew/bin", "/Users/u/.local/bin"], label)
            self.assertEqual(len(path), len(set(path)), label)  # no duplicates
        self.assertEqual(self.plists()["com.afield.supervisor"]["StandardOutPath"],
                         "/Users/u/Library/Logs/afield/supervisor.log")  # what `afield logs` tails

    def test_tmux_agent_stays_in_the_foreground_and_stops_tmux_when_stopped(self):
        script = rc.tmux_agent_script("/opt/homebrew/bin/tmux", "afield", "rc")
        self.assertIn("new-session -d -s rc -n shell", script)
        self.assertIn("trap '/opt/homebrew/bin/tmux -L afield kill-server; exit 0' TERM INT", script)
        self.assertIn("while /opt/homebrew/bin/tmux -L afield has-session -t rc", script)
        self.assertEqual(self.plists()["com.afield.tmux"]["ProgramArguments"][:2], ["/bin/sh", "-c"])
        self.assertEqual(subprocess.run(["/bin/sh", "-n", "-c", script]).returncode, 0)  # valid sh

    def test_writing_reports_new_changed_and_ok_and_only_rewrites_what_differs(self):
        d = tempfile.mkdtemp()
        self.assertEqual(set(rc.write_launch_agents(self.plists(), d).values()), {"new"})
        self.assertEqual(set(rc.write_launch_agents(self.plists(), d).values()), {"ok"})
        again = rc.write_launch_agents(self.plists(served="/Users/u/other"), d)
        self.assertEqual(again, {"com.afield": "changed", "com.afield.tmux": "changed",
                                 "com.afield.supervisor": "ok"})  # the supervisor runs in the home folder
        with open(os.path.join(d, "com.afield.plist"), "rb") as fh:
            self.assertEqual(plistlib.load(fh)["WorkingDirectory"], "/Users/u/other")


class Rewrap(unittest.TestCase):
    def proc(self, **kw):
        base = dict(host="tmux", status="idle", status_at=0)
        base.update(kw)
        return base

    def test_session_started_without_even_goes_back_once_idle(self):
        self.assertTrue(rc.should_rewrap(dict(state="open", rewrap=True), self.proc(), True, 60_000, 5_000))

    def test_not_while_even_is_still_down(self):
        self.assertFalse(rc.should_rewrap(dict(state="open", rewrap=True), self.proc(), False, 60_000, 5_000))

    def test_not_while_busy_or_just_finished(self):
        e = dict(state="open", rewrap=True)
        self.assertFalse(rc.should_rewrap(e, self.proc(status="busy"), True, 60_000, 5_000))
        self.assertFalse(rc.should_rewrap(e, self.proc(status_at=58_000), True, 60_000, 5_000))

    def test_deliberately_unwrapped_session_is_left_alone(self):
        self.assertFalse(rc.should_rewrap(dict(state="open"), self.proc(), True, 60_000, 5_000))


class TickCost(unittest.TestCase):
    """The tick runs every 5 s, so it batches its systemctl and tmux calls."""

    def test_parse_show_splits_units(self):
        text = "Id=a.service\nActiveState=active\nInvocationID=x\n\nId=b.service\nActiveState=inactive\nInvocationID=\n"
        shown = rc.parse_show(text)
        self.assertEqual(shown["a.service"]["InvocationID"], "x")
        self.assertEqual(shown["b.service"]["ActiveState"], "inactive")
        self.assertEqual(shown["b.service"]["InvocationID"], "")

    def test_even_expected_from_shown_props(self):
        self.assertTrue(rc.even_expected({"UnitFileState": "linked", "ActiveState": "inactive"}))
        self.assertTrue(rc.even_expected({"UnitFileState": "disabled", "ActiveState": "activating"}))
        self.assertFalse(rc.even_expected({"UnitFileState": "", "ActiveState": "inactive"}))

    def test_one_capture_call_for_many_windows(self):
        args = rc.capture_args(["@1", "@2"])
        self.assertEqual(args.count("capture-pane"), 2)
        self.assertEqual(args[:4], ["capture-pane", "-p", "-t", "@1"])
        out = "screen one\n" + rc.CAPTURE_SEP + "\nscreen two\n"
        self.assertEqual(rc.split_captures(["@1", "@2"], out), {"@1": "screen one\n", "@2": "screen two\n"})
        self.assertEqual(rc.split_captures([], ""), {})

    def test_trust_prompt_only_looked_for_in_new_windows(self):
        self.assertTrue(rc.trust_check_due(dict(launched_at=1000), 1060))
        self.assertFalse(rc.trust_check_due(dict(launched_at=1000), 1000 + rc.TRUST_CHECK_SECONDS))
        self.assertFalse(rc.trust_check_due(dict(), 1000))

    def test_save_skips_unchanged_registry(self):
        import tempfile
        old = rc.REGISTRY
        rc.REGISTRY = os.path.join(tempfile.mkdtemp(), "registry.json")
        try:
            rc.save({"u1": {"state": "open"}})
            before = os.stat(rc.REGISTRY).st_mtime_ns
            os.utime(rc.REGISTRY, ns=(before - 10**9, before - 10**9))
            rc.save({"u1": {"state": "open"}})
            self.assertEqual(os.stat(rc.REGISTRY).st_mtime_ns, before - 10**9)
            rc.save({"u1": {"state": "closed"}})
            self.assertEqual(rc.load(), {"u1": {"state": "closed"}})
        finally:
            rc.REGISTRY = old


class Config(unittest.TestCase):
    def write(self, data):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        with open(path, "w") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def test_no_file_means_the_defaults(self):
        config, problems = rc.load_config(os.path.join(tempfile.mkdtemp(), "missing.json"))
        self.assertEqual((config, problems), (rc.CONFIG_DEFAULTS, []))

    def test_phone_titles_and_archive_sync_are_on_by_default_and_retire_archives_is_not(self):
        self.assertFalse(rc.CONFIG_DEFAULTS["retire_archives"])
        self.assertTrue(rc.CONFIG_DEFAULTS["phone_titles"])  # the owner's choice, 14 Dec 2026
        self.assertTrue(rc.CONFIG_DEFAULTS["archive_sync"])  # likewise
        self.assertEqual(rc.CONFIG_DEFAULTS["auto_trust_dirs"], [])

    def test_values_override_the_defaults(self):
        config, problems = rc.load_config(self.write({"max_open": 3, "archive_sync": True, "auto_trust_dirs": ["~"]}))
        self.assertEqual(problems, [])
        self.assertEqual((config["max_open"], config["archive_sync"], config["auto_trust_dirs"]), (3, True, ["~"]))
        self.assertEqual(config["even_port"], 3456)

    def test_unknown_keys_and_wrong_types_are_reported_and_ignored(self):
        config, problems = rc.load_config(self.write(
            {"max_opn": 3, "max_open": "3", "archive_sync": 1, "idle_seconds": True, "auto_trust_dirs": [1]}))
        self.assertEqual(len(problems), 5)
        self.assertEqual(config, {**rc.CONFIG_DEFAULTS, "archive_sync": False})  # mistyped: off

    def test_zero_or_negative_numbers_are_refused(self):
        config, problems = rc.load_config(self.write({"max_open": 0}))
        self.assertEqual((config["max_open"], len(problems)), (6, 1))

    def test_broken_json_keeps_the_defaults_but_sends_nothing(self):
        config, problems = rc.load_config(self.write("{not json"))
        self.assertEqual(config, {**rc.CONFIG_DEFAULTS, **dict.fromkeys(rc.OFF_WHEN_UNREADABLE, False)})
        self.assertEqual(len(problems), 1)

    def test_counts_must_be_whole_numbers(self):
        config, problems = rc.load_config(self.write({"max_open": 7.5, "memory_max_gb": 7.5}))
        self.assertEqual((config["max_open"], config["memory_max_gb"], len(problems)), (6, 7.5, 1))


class ConfigSet(unittest.TestCase):
    # `afield config set <key> <words...>`, added 2026-11-12.
    def test_every_key_says_what_it_does_and_how_it_applies(self):
        self.assertEqual(set(rc.CONFIG_HELP), set(rc.CONFIG_DEFAULTS))
        self.assertTrue(all(how in rc.CONFIG_APPLY for _text, how in rc.CONFIG_HELP.values()))

    def test_numbers(self):
        self.assertEqual(rc.parse_config_value("max_open", ["10"]), 10)
        self.assertEqual(rc.parse_config_value("memory_max_gb", ["7.5"]), 7.5)
        for words in (["0"], ["-1"], ["2.5"], ["ten"], ["1", "2"], []):
            with self.assertRaises(ValueError):
                rc.parse_config_value("max_open", words)

    def test_booleans(self):
        for text, want in (("true", True), ("On", True), ("yes", True), ("false", False), ("off", False)):
            self.assertIs(rc.parse_config_value("archive_sync", [text]), want)
        with self.assertRaises(ValueError):
            rc.parse_config_value("archive_sync", ["1"])

    def test_lists(self):
        self.assertEqual(rc.parse_config_value("auto_trust_dirs", ["~", "~/projects"]), ["~", "~/projects"])
        self.assertEqual(rc.parse_config_value("auto_trust_dirs", ["~,/srv"]), ["~", "/srv"])
        self.assertEqual(rc.parse_config_value("auto_trust_dirs", ['["~"]']), ["~"])
        self.assertEqual(rc.parse_config_value("auto_trust_dirs", ["[]"]), [])
        for words in ([], ["[1]"], ["[not json"]):
            with self.assertRaises(ValueError):
                rc.parse_config_value("auto_trust_dirs", words)

    def test_strings_and_unknown_keys(self):
        self.assertEqual(rc.parse_config_value("served_dir", ["~/rc"]), "~/rc")
        with self.assertRaises(ValueError):
            rc.parse_config_value("served_dir", [""])
        with self.assertRaises(ValueError):
            rc.parse_config_value("max_opn", ["3"])

    def test_a_parsed_value_loads_back(self):
        for key, words in (("max_open", ["10"]), ("archive_sync", ["on"]), ("auto_trust_dirs", ["~"])):
            path = Config().write({key: rc.parse_config_value(key, words)})
            self.assertEqual(rc.load_config(path)[1], [])

    def test_help_lists_every_key_with_its_value(self):
        text = rc.config_help(dict(rc.CONFIG_DEFAULTS, max_open=10), "/x/config.json")
        self.assertIn("afield config set <key>", text)
        for key in rc.CONFIG_DEFAULTS:
            self.assertIn(key, text)
        self.assertIn("max_open             10  (default 6; supervisor)", text)


class EvenHealth(unittest.TestCase):
    # 2026-11-10: Even crash-looped 298 times while status said only "activating, port DOWN".
    def test_a_quiet_even_is_fine(self):
        self.assertTrue(rc.even_health([1, 2, 3], 10_000)[0])

    def test_a_crash_loop_is_reported(self):
        with mock.patch.object(rc, "ON_LINUX", True):
            ok, words = rc.even_health([9_000, 9_500, 9_900], 10_000)
        self.assertFalse(ok)
        self.assertIn("RESTARTING (3 times in the last hour)", words)
        self.assertIn("journalctl --user -u even-terminal.service", words)

    def test_even_restarts_are_kept_apart_from_the_servers(self):
        path = os.path.join(tempfile.mkdtemp(), "health.json")
        state = {}
        old_log, rc.log = rc.log, lambda _m: None
        try:
            rc.record_server_restarts(state, 0, 100, path)
            rc.record_restarts(state, "even", 5, 100, path)   # first look
            rc.record_restarts(state, "even", 7, 110, path)   # two more
            rc.record_server_restarts(state, 1, 120, path)
        finally:
            rc.log = old_log
        health = rc.read_server_health(path)
        self.assertEqual(health["even_restarts"], [110, 110])
        self.assertEqual(health["restarts"], [120])


class ServerHealth(unittest.TestCase):
    def test_active_with_no_restarts_is_ok(self):
        self.assertEqual(rc.server_health("active", [], 10_000)[0], True)

    def test_old_restarts_do_not_count(self):
        self.assertTrue(rc.server_health("active", [1, 2, 3, 4], 10_000)[0])

    def test_a_crash_loop_is_reported(self):
        ok, words = rc.server_health("active", [9_000, 9_500, 9_900], 10_000)
        self.assertFalse(ok)
        self.assertIn("RESTARTING (3 times", words)

    def test_a_stopped_server_is_reported(self):
        self.assertFalse(rc.server_health("failed", [], 10_000)[0])

    def test_restarts_are_recorded_once_each(self):
        path = os.path.join(tempfile.mkdtemp(), "health.json")
        state, logged = {}, []
        old_log, rc.log = rc.log, logged.append
        try:
            rc.record_server_restarts(state, 2, 100, path)   # first look: nothing new
            rc.record_server_restarts(state, 2, 105, path)
            rc.record_server_restarts(state, 4, 110, path)   # two more
            rc.record_server_restarts(state, 0, 115, path)   # counter reset by a reload
            rc.record_server_restarts(state, 1, 120, path)
        finally:
            rc.log = old_log
        self.assertEqual(rc.read_server_health(path)["restarts"], [110, 110, 120])
        self.assertEqual(len(logged), 2)

    def test_unknown_count_is_ignored(self):
        state = {}
        rc.record_server_restarts(state, None, 100, os.path.join(tempfile.mkdtemp(), "h.json"))
        self.assertEqual(state, {})


class Memory(unittest.TestCase):
    def test_own_process_has_a_size(self):
        self.assertGreater(rc.rss_bytes(os.getpid()), 0)

    def test_gone_process_has_none(self):
        self.assertIsNone(rc.rss_bytes(2**22 + 12345))

    def test_inactive_file_cache_does_not_count(self):
        stat = "anon 1800\nfile 2400\ninactive_file 2100\nactive_file 300\n"
        self.assertEqual(rc.working_set(4400, stat), 2300)

    def test_no_stat_means_all_of_it(self):
        self.assertEqual(rc.working_set(4400, ""), 4400)
        self.assertEqual(rc.working_set(100, "inactive_file 300\n"), 0)

    def test_words(self):
        self.assertEqual(rc.memory_words(450 * 1024**2), "450 MB")
        self.assertEqual(rc.memory_words(int(1.5 * 1024**3)), "1.5 GB")
        self.assertEqual(rc.memory_words(None), "")


class GlassesList(unittest.TestCase):
    # 2026-11-10: the glasses listed every project's sessions, afield's under "afield-eb".
    REGISTRY = {
        "a": {"uuid": "a", "state": "open", "title": "Site redesign", "name": "afield-eb"},
        "b": {"uuid": "b", "state": "open", "name": "afield-32"},
        "c": {"uuid": "c", "state": "forgotten"},
    }

    def test_only_open_sessions_under_their_phone_titles(self):
        upstream = [{"id": "x", "title": "other project"}, {"id": "a", "title": "afield-eb", "status": "idle"},
                    {"id": "c", "title": "retired"}, {"id": "b", "title": "afield-32"}]
        got = rc.glasses_sessions(upstream, self.REGISTRY, 10)
        self.assertEqual([(s["id"], s["title"]) for s in got], [("a", "Site redesign"), ("b", "afield-32")])
        self.assertEqual(got[0]["status"], "idle")  # everything else Even sent is kept

    def test_the_glasses_limit_is_kept(self):
        upstream = [{"id": "a"}, {"id": "b"}]
        self.assertEqual(len(rc.glasses_sessions(upstream, self.REGISTRY, 1)), 1)

    def test_list_request_asks_even_for_more(self):
        path, limit = rc.glasses_list_request("/api/sessions?provider=claude")
        self.assertEqual(limit, 10)  # Even's own default
        self.assertIn("provider=claude", path)
        self.assertIn(f"limit={rc.GLASSES_FETCH}", path)
        self.assertEqual(rc.glasses_list_request("/api/sessions?limit=3&token=t")[1], 3)
        self.assertIsNone(rc.glasses_list_request("/api/sessions/a/history?limit=10"))
        self.assertIsNone(rc.glasses_list_request("/api/info"))

    def test_only_authenticated_api_routes_are_passed_on(self):
        # /api/providers/<agent>/terminal gives out the token of the channel that types into terminals.
        for path in ("/api/sessions?provider=claude", "/api/events", "/api/prompt", "/api/providers", "/api/sessions/a/history"):
            self.assertTrue(rc.glasses_may_forward(path, {}), path)
        for path in ("/api/providers/claude/terminal", "/API/Providers/codex/Terminal", "/api/providers/claude/%74erminal",
                     "/api/providers/claude/terminal/", "/api/providers/claude/terminal?x=1", "//api/info", "/", "/health", "/api/../x"):
            self.assertFalse(rc.glasses_may_forward(path, {}), path)
        self.assertFalse(rc.glasses_may_forward("/api/events", {"Upgrade": "websocket"}))

    def test_outside_address_follows_evens_network_mode(self):
        run = lambda args, **_k: subprocess.CompletedProcess(args, 0, stdout="100.1.2.3\nfd7a::1\n")
        self.assertEqual(rc.even_outside_address({"mode": "tailscale"}, run=run), "100.1.2.3")
        ip = lambda args, **_k: subprocess.CompletedProcess(args, 0, stdout=(
            "1: lo    inet 127.0.0.1/8 scope host lo\n"
            "2: eth0    inet 192.168.1.20/24 brd 192.168.1.255 scope global eth0\n"))
        self.assertEqual(rc.even_outside_address({"mode": "lan"}, run=ip), "192.168.1.20")
        self.assertEqual(rc.even_outside_address({"mode": "interface", "name": "eth0"}, run=ip), "192.168.1.20")
        self.assertIsNone(rc.even_outside_address({"mode": "expose", "provider": "ngrok"}, run=ip))


RULE = "─" * 80
# Screens captured from the windows on 2026-11-19, where glasses messages were being lost.
OFFER = f"""● Sent. Monitor is running.
{RULE}
  Teach auto mode about your environment?

  Auto mode works better when it knows your environment. Takes about a minute.

  ❯ 1. Yes
    2. Not now
    3. Don't show again

  Enter to confirm · Esc to cancel
{RULE}
❯ Add a day trip on Saturday
{RULE}
  ⏵⏵ auto mode on (shift+tab to cycle)
"""
WIZARD_TOGGLES = """  Should I push feat/sis-implementation now?
✻ Brewed for 23s · done 4:46 AM
  Teach auto mode about your environment?
  Claude Code reads this project, your recent Claude sessions, and optionally
  your shell history and other repositories. Claude analyzes this data and
  customizes auto mode to make better decisions.
    How you use Claude here     Mixed
  ❯ Also scan shell history     on
    Also scan your other repos  off
    Continue
  ↑/↓ to navigate · Space to toggle · Esc to cancel
"""
WIZARD_ARROWS = WIZARD_TOGGLES.replace("     on", "     true").replace(
    "↑/↓ to navigate · Space to toggle · Esc to cancel", "←/→ to change · Enter to continue · Esc to cancel")
# This conversation, on screen in its own window: it quotes the pop-up but is not it.
QUOTED = f"""● The pop-up reads "Teach auto mode about your environment?" with three options:
  Teach auto mode about your environment?
  1. Yes, 2. Not now, 3. Don't show again. Press Esc to cancel.
{RULE}
❯
{RULE}
  ⏵⏵ auto mode on (shift+tab to cycle) · esc to interrupt
"""


class EnvSetupPopup(unittest.TestCase):
    """2026-11-19: Claude Code's "Teach auto mode about your environment?" pop-up sat in five
    windows. The glasses type a message and press Enter; the Enter answered the pop-up (or started
    its setup) and the message never reached the chat."""

    def test_recognises_the_offer_and_both_wizard_screens(self):
        self.assertEqual(rc.env_setup_prompt(OFFER), "offer")
        self.assertEqual(rc.env_setup_prompt(WIZARD_TOGGLES), "wizard")
        self.assertEqual(rc.env_setup_prompt(WIZARD_ARROWS), "wizard")

    def test_a_pop_up_with_reordered_options_is_not_recognised(self):
        # the only guard on the order: the SCREEN-2 check cannot read it from the binary
        swapped = OFFER.replace("2. Not now", "2. @").replace("3. Don't show again", "3. Not now") \
                       .replace("2. @", "2. Don't show again")
        self.assertNotEqual(swapped, OFFER)
        self.assertIsNone(rc.env_setup_prompt(swapped))

    def test_a_chat_quoting_the_pop_up_is_left_alone(self):
        self.assertIsNone(rc.env_setup_prompt(QUOTED))
        self.assertIsNone(rc.env_setup_prompt("❯ \n  ⏵⏵ auto mode on\n"))

    def test_a_pop_up_scrolled_up_by_later_output_is_left_alone(self):
        later = OFFER + "\n".join(f"● line {i}" for i in range(20))
        self.assertIsNone(rc.env_setup_prompt(later))

    def answer(self, screens, options=("1. Yes", "2. Not now", "3. Don't show again"), start=0):
        calls = []
        at = {}  # window -> index of the selected option; Down moves it, stopping at the last

        class Out:
            def __init__(self, stdout):
                self.stdout = stdout

        def tmux(*args):
            calls.append(args)
            w = args[-2] if args[0] == "send-keys" else args[-1]
            if args[0] == "send-keys" and args[-1] == "Down":
                at[w] = min(at.get(w, start) + 1, len(options) - 1)
            i = at.get(w, start)
            return Out("".join(("  ❯ " if n == i else "    ") + o + "\n" for n, o in enumerate(options)))
        fakes = dict(capture_screens=lambda ids: {w: screens[w] for w in ids if w in screens},
                     tmux=tmux, log=lambda msg: calls.append(("log", msg)))
        saved = {k: getattr(rc, k) for k in fakes}
        saved_sleep = rc.time.sleep
        try:
            for k, v in fakes.items():
                setattr(rc, k, v)
            rc.time.sleep = lambda s: None
            registry = {"u1": entry(name="Trip planning"), "u2": entry(uuid="u2", name="Ratings"),
                        "u3": entry(uuid="u3", name="this chat")}
            panes = [("@6", "u1", False, 1, "x"), ("@9", "u2", False, 2, "y"), ("@4", "u3", False, 3, "z")]
            state = {}
            n = rc.dismiss_env_setup(state, registry, panes)
            again = rc.dismiss_env_setup(state, registry, panes)  # the next tick, 5 s later
        finally:
            for k, v in saved.items():
                setattr(rc, k, v)
            rc.time.sleep = saved_sleep
        return n, again, [c for c in calls if c[0] == "send-keys"], calls

    def test_offer_gets_dont_show_again_and_wizard_gets_esc(self):
        n, again, keys, _ = self.answer({"@6": OFFER, "@9": WIZARD_TOGGLES, "@4": QUOTED})
        self.assertEqual(n, 2)
        by_window = {w: [k[3] for k in keys if k[2] == w] for w in ("@6", "@9", "@4")}
        self.assertEqual(by_window, {"@6": ["Down", "Down", "Enter"], "@9": ["Escape"], "@4": []})
        self.assertEqual(again, 0)  # not answered twice while the window redraws

    def test_already_on_dont_show_again_just_confirms(self):
        # 2026-11-19: the selection had been moved to option 3 by hand.
        _, _, keys, _ = self.answer({"@6": OFFER}, start=2)
        self.assertEqual([k[3] for k in keys], ["Enter"])

    def test_enter_only_when_dont_show_again_is_selected(self):
        _, _, keys, calls = self.answer({"@6": OFFER}, options=("1. Yes", "2. Not now", "3. Never"))
        self.assertNotIn("Enter", [k[3] for k in keys])
        self.assertEqual(keys[-1], ("send-keys", "-t", "@6", "Escape"))
        self.assertTrue(any("screen-2" in c[1] for c in calls if c[0] == "log"))


class ContractAlerts(unittest.TestCase):
    """Contract failures reach your phone, through your webhook, once each."""

    FAIL = {"id": "SCREEN-2", "status": "FAIL", "detail": ["'Esc to cancel' no longer appears"]}
    CHANGED = {"id": "API-1", "status": "changed", "detail": ["item: +permission_mode"]}
    OK = {"id": "CLI-1", "status": "ok", "detail": []}

    def test_all_passing_from_the_start_sends_nothing(self):
        self.assertIsNone(rc.contract_alert([self.OK], None))

    def test_failure_is_sent_once_then_recovery(self):
        key, title, text = rc.contract_alert([self.OK, self.FAIL, self.CHANGED], None)
        self.assertEqual(title, "afield: 1 contract FAILED")
        self.assertTrue(text.startswith("SCREEN-2: 'Esc to cancel'"))
        self.assertNotIn("API-1", text)
        self.assertIsNone(rc.contract_alert([self.CHANGED, self.FAIL, self.OK], key))  # same again
        worse = dict(self.FAIL, detail=["'Also scan shell history' no longer appears"])
        self.assertIsNotNone(rc.contract_alert([worse], key))  # a new detail is news
        back = rc.contract_alert([self.OK], key)
        self.assertEqual(back[1], "afield: contracts pass again")
        self.assertIsNone(rc.contract_alert([self.OK], back[0]))

    def test_changed_alone_is_not_sent(self):
        # 2026-11-19: API-2 flips between ok and changed as optional fields come and go.
        self.assertIsNone(rc.contract_alert([self.CHANGED], None))
        self.assertIsNone(rc.contract_alert([self.OK], None))

    def test_signed_as_the_webhook_checks_it(self):
        import hashlib, hmac
        secret = os.path.join(tempfile.mkdtemp(), "s")
        with open(secret, "w") as fh:
            fh.write("sekrit\n")
        sent = []

        class Resp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False

        real = rc.urllib.request.urlopen
        rc.urllib.request.urlopen = lambda req, timeout: sent.append(req) or Resp()
        try:
            self.assertEqual(rc.send_alert("t", "x", url="https://example.invalid/", secret_path=secret), 200)
        finally:
            rc.urllib.request.urlopen = real
        req = sent[0]
        stamp, body = req.get_header("X-timestamp"), req.data
        # what a receiver verifying X-Signature computes
        expected = hmac.new(b"sekrit", stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        self.assertEqual(req.get_header("X-signature"), expected)
        self.assertEqual(json.loads(body)["title"], "t")

    def test_a_failed_send_is_retried_later_not_every_tick(self):
        d = tempfile.mkdtemp()
        calls = []

        def send(title, text):
            calls.append(title)
            if len(calls) == 1:
                raise OSError("offline")
        saved = {k: getattr(rc, k) for k in ("ALERTS_URL", "ALERTS_STATE", "saved_contracts", "send_alert", "log")}
        rc.ALERTS_URL, rc.ALERTS_STATE = "https://example.invalid/", os.path.join(d, "alerts.json")
        rc.saved_contracts = lambda: {"results": [self.FAIL]}
        rc.send_alert, rc.log = send, lambda m: None
        try:
            state = {}
            rc.notify_contracts(state, now=1000)            # offline
            rc.notify_contracts(state, now=1005)            # next tick: waits
            rc.notify_contracts(state, now=1000 + rc.ALERT_RETRY_SECONDS)  # retried, sent
            rc.notify_contracts(state, now=5000)            # already sent
        finally:
            for k, v in saved.items():
                setattr(rc, k, v)
        self.assertEqual(len(calls), 2)

    def test_alerts_url_must_be_https_or_this_machine(self):
        self.assertTrue(rc.config_value_ok("alerts_url", "https://hooks.example.com/abc"))
        self.assertTrue(rc.config_value_ok("alerts_url", "http://localhost:8080/afield"))
        self.assertTrue(rc.config_value_ok("alerts_url", "http://127.0.0.1/x"))
        self.assertFalse(rc.config_value_ok("alerts_url", "http://example.com/x"))
        self.assertFalse(rc.config_value_ok("alerts_url", "http://localhost.evil.com/x"))
        self.assertTrue(rc.config_value_ok("alerts_format", "ntfy"))
        self.assertFalse(rc.config_value_ok("alerts_format", "carrier-pigeon"))

    def test_formats(self):
        body, headers = rc.alert_request("json", "T", "x", None, 100, "afield on h")
        self.assertEqual(json.loads(body), {"source": "afield on h", "title": "T", "text": "x"})
        self.assertNotIn("X-Signature", headers)  # no secret file: unsigned
        body, headers = rc.alert_request("ntfy", "T", "x", "tk_1", 100, "s")
        self.assertEqual((headers["Title"], headers["Authorization"]), ("T", "Bearer tk_1"))
        self.assertTrue(body.startswith(b"x"))
        self.assertNotIn("Authorization", rc.alert_request("ntfy", "T", "x", None, 100, "s")[1])
        self.assertIn("*T*", json.loads(rc.alert_request("slack", "T", "x", None, 100, "s")[0])["text"])
        self.assertIn("**T**", json.loads(rc.alert_request("discord", "T", "x", None, 100, "s")[0])["content"])

    def test_webhook_paths_are_not_printed(self):
        self.assertEqual(rc.masked_url("https://hooks.slack.com/services/T0/B0/xyz"), "https://hooks.slack.com/…")
        self.assertEqual(rc.masked_url("https://ntfy.sh/"), "https://ntfy.sh/")
        self.assertEqual(rc.masked_url(""), "")
        text = rc.config_help(dict(rc.CONFIG_DEFAULTS, alerts_url="https://h.example/secret-path"), "/c.json")
        self.assertNotIn("secret-path", text)


class LoginExpiry(unittest.TestCase):
    NOW = 1795000000.0  # 2026-11-18 11:06:40 UTC

    def info(self, days):
        stamp = rc.datetime.fromtimestamp(self.NOW + days * 86400, rc.timezone.utc).isoformat().replace("+00:00", "Z")
        return {"loggedIn": True, "email": "someone@example.com", "loginExpiresAt": stamp}

    def test_states(self):
        self.assertEqual(rc.login_status(self.info(5), self.NOW)[0], "ok")
        self.assertEqual(rc.login_status(self.info(2.9), self.NOW)[0], "soon")
        self.assertEqual(rc.login_status(self.info(-1), self.NOW)[0], "ended")
        self.assertEqual(rc.login_status({"loggedIn": False}, self.NOW), ("signed_out", None))
        self.assertEqual(rc.login_status(None, self.NOW), ("unknown", None))
        self.assertEqual(rc.login_status({"loggedIn": True}, self.NOW), ("unknown", None))

    def test_words(self):
        state, ends = rc.login_status(self.info(2.5), self.NOW)
        self.assertEqual(rc.login_words(state, ends, self.NOW),
                         "ends 2026-11-20 23:06 UTC (in 2 d 12 h): run `claude auth login` before then")
        # without now there is no countdown, so a repeated alert has the same text
        self.assertEqual(rc.login_words(state, ends), rc.login_words(state, ends))
        self.assertNotIn("(in", rc.login_words(state, ends))
        self.assertNotIn("example.com", rc.login_words(state, ends, self.NOW))

    def test_status_line_names_a_failure_that_pauses_nothing(self):
        saved = {"ran_at": self.NOW, "versions": {}, "blocking": [],
                 "results": [{"id": "AUTH-1", "status": "FAIL"}, {"id": "CLI-1", "status": "ok"}]}
        self.assertTrue(rc.contracts_line(saved, self.NOW).startswith("WARNING: AUTH-1 failed (pauses nothing)"))
        saved["results"][0]["status"] = "ok"
        self.assertTrue(rc.contracts_line(saved, self.NOW).startswith("ok (2 pass)"))

    def test_read_login_survives_a_missing_binary(self):
        self.assertIsNone(rc.read_login("/nonexistent/claude"))


class RetireNotes(unittest.TestCase):
    def rec(self, kind, content, **kw):
        return dict(type=kind, message=dict(content=content), **kw)

    def chat(self):
        return [
            self.rec("user", "set up the backup job"),
            self.rec("assistant", [{"type": "text", "text": "Doing it."}, {"type": "tool_use", "name": "Bash"}]),
            self.rec("user", [{"type": "tool_result", "content": "huge output " * 100}]),
            self.rec("user", "<system-reminder>noise</system-reminder>"),
            self.rec("user", "This session is being continued... SUMMARY-ONE", isCompactSummary=True),
            self.rec("user", "now add a timer"),
            self.rec("assistant", [{"type": "text", "text": "Added backup.timer at 03:00."}]),
            dict(type="bridge-session", sessionId="x"),
            self.rec("assistant", [{"type": "text", "text": "subagent chatter"}], isSidechain=True),
        ]

    def test_condense_drops_tool_calls_and_keeps_summary_and_what_followed(self):
        text = rc.condense_transcript(self.chat())
        self.assertIn("- set up the backup job", text)  # your earlier message
        self.assertIn("SUMMARY-ONE", text)
        self.assertIn("**You:** now add a timer", text)
        self.assertIn("**Claude:** Added backup.timer", text)
        for gone in ("huge output", "noise", "Doing it.", "subagent chatter"):
            self.assertNotIn(gone, text)
        self.assertLess(text.index("set up the backup"), text.index("SUMMARY-ONE"))
        self.assertLess(text.index("SUMMARY-ONE"), text.index("now add a timer"))

    def test_only_the_last_summary_is_kept(self):
        recs = self.chat() + [self.rec("user", "SUMMARY-TWO", isCompactSummary=True), self.rec("user", "last bit")]
        text = rc.condense_transcript(recs)
        self.assertNotIn("SUMMARY-ONE", text)
        self.assertIn("SUMMARY-TWO", text)
        self.assertIn("- now add a timer", text)  # became an earlier message

    def test_over_budget_drops_the_oldest_first(self):
        recs = [self.rec("user", f"message {i:03d} " + "x" * 50) for i in range(100)]
        text = rc.condense_transcript(recs, budget=1000)
        self.assertIn("message 099", text)
        self.assertNotIn("message 000", text)
        self.assertIn("left out", text)
        self.assertLessEqual(len(text), 1100)

    def test_a_long_message_keeps_its_start_and_end(self):
        text = rc.message_text(self.rec("user", "START" + "y" * 10000 + "END"))
        self.assertTrue(text.startswith("START") and text.endswith("END"))
        self.assertLess(len(text), rc.MEMORY_MESSAGE_CHARS + 10)

    def test_an_empty_chat_condenses_to_nothing(self):
        self.assertEqual(rc.condense_transcript([dict(type="bridge-session")]), "")

    NOTE = "---\nname: whatever\ndescription: Backup job for the homelab\nmetadata:\n  type: project\n---\n- **Done:** timer at 03:00\n"

    def test_parse_sets_the_name_to_the_file_stem(self):
        note, desc = rc.parse_memory_note(self.NOTE, "2026-11-30-backup-abcd1234")
        self.assertIn("name: 2026-11-30-backup-abcd1234\n", note)
        self.assertNotIn("whatever", note)
        self.assertEqual(desc, "Backup job for the homelab")

    def test_parse_accepts_a_fenced_answer_and_nothing(self):
        self.assertIsNotNone(rc.parse_memory_note("```markdown\n" + self.NOTE + "```", "s"))
        self.assertEqual(rc.parse_memory_note("NOTHING", "s"), ("", ""))
        self.assertEqual(rc.parse_memory_note("Nothing.", "s"), ("", ""))

    def test_parse_refuses_what_is_not_a_note(self):
        self.assertIsNone(rc.parse_memory_note("Here is a summary: it went fine.", "s"))
        self.assertIsNone(rc.parse_memory_note("---\nname: x\n---\nbody", "s"))  # no description

    def test_parse_cuts_a_long_note_and_removes_secrets(self):
        body = "\n".join(f"- line {i}" for i in range(200))
        note, _ = rc.parse_memory_note(self.NOTE + "token sk-ant-oat01-abcdefghijklmnop\n"
                                       + "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123\n" + body, "s")
        self.assertNotIn("abcdefghijklmnop", note)
        self.assertIn("[secret removed]", note)
        self.assertIn("Bearer [secret removed]", note)
        self.assertLessEqual(len(note.split("---\n", 2)[2].strip().splitlines()), rc.MEMORY_NOTE_LINES + 1)

    def test_the_index_lists_a_chat_once_newest_first(self):
        idx = rc.with_index_line("", "- [A](a.md) — a", "a.md")
        idx = rc.with_index_line(idx, "- [B](b.md) — b", "b.md")
        idx = rc.with_index_line(idx, "- [A](a.md) — a again", "a.md")
        self.assertTrue(idx.startswith(rc.MEMORY_INDEX_HEAD))
        lines = idx[len(rc.MEMORY_INDEX_HEAD):].splitlines()
        self.assertEqual(lines, ["- [A](a.md) — a again", "- [B](b.md) — b"])

    def test_memory_md_gets_the_pointer_once(self):
        once = rc.with_pointer("- [X](x.md) — x")
        self.assertEqual(once, "- [X](x.md) — x\n" + rc.MEMORY_POINTER + "\n")
        self.assertEqual(rc.with_pointer(once), once)
        self.assertEqual(rc.with_pointer(""), rc.MEMORY_POINTER + "\n")

    def test_the_prompt_says_when_the_chat_was_last_active(self):
        self.assertIn("last active on 2026-11-23, retired on 2026-11-30",
                      rc.memory_prompt("T", "u", "2026-11-30", "", "2026-11-23"))

    def test_slug(self):
        self.assertEqual(rc.memory_slug("Data Governance (O&P)"), "data-governance-o-p")
        self.assertEqual(rc.memory_slug(""), "chat")

    def test_remember_files_the_note_index_and_pointer(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "u.jsonl")
        with open(path, "w") as fh:
            fh.write(json.dumps(self.rec("user", "hello")) + "\n")
        os.makedirs(os.path.join(d, "memory"))
        with open(os.path.join(d, "memory", "MEMORY.md"), "w") as fh:
            fh.write("- [Old](old.md) — old\n")
        asked = []
        real = rc.summarise
        rc.summarise = lambda prompt, claude="claude": asked.append(prompt) or self.NOTE
        try:
            note = rc.remember("abcd1234-0000", path, "Backup job")
            again = rc.remember("abcd1234-0000", path, "Backup job")
        finally:
            rc.summarise = real
        self.assertEqual(note, again)  # the same chat noted twice keeps one file
        self.assertTrue(os.path.basename(note).endswith("-backup-job-abcd1234.md"))
        self.assertIn("**You:** hello", asked[0])
        self.assertIn("- [Old](old.md)", asked[0])  # the summariser sees the existing notes
        with open(os.path.join(d, "memory", "retired", "INDEX.md")) as fh:
            index = fh.read()
        self.assertEqual(index.count("[Backup job]("), 1)
        with open(os.path.join(d, "memory", "MEMORY.md")) as fh:
            self.assertEqual(fh.read(), "- [Old](old.md) — old\n" + rc.MEMORY_POINTER + "\n")

    def test_an_untitled_chat_is_named_after_its_note_and_replaces_an_earlier_one(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "u.jsonl")
        open(path, "w").close()
        first = rc.remember("abcd1234-0000", path, None, answer=self.NOTE)  # name: whatever
        second = rc.remember("abcd1234-0000", path, None, answer=self.NOTE.replace("whatever", "backup-job"))
        self.assertTrue(first.endswith("-whatever-abcd1234.md"))
        self.assertTrue(second.endswith("-backup-job-abcd1234.md"))
        self.assertFalse(os.path.exists(first))
        with open(os.path.join(d, "memory", "retired", "INDEX.md")) as fh:
            lines = fh.read()[len(rc.MEMORY_INDEX_HEAD):].splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("- [Backup job]("))

    def test_remember_with_nothing_to_keep_writes_nothing(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "u.jsonl")
        with open(path, "w") as fh:
            fh.write(json.dumps(self.rec("user", "hi")) + "\n")
        self.assertEqual(rc.remember("u", path, "t", answer="NOTHING"), "")
        self.assertFalse(os.path.exists(os.path.join(d, "memory")))

    def test_remember_refuses_a_bad_answer(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "u.jsonl")
        open(path, "w").close()
        with self.assertRaises(RuntimeError):
            rc.remember("u", path, "t", answer="sure, here you go")

    def test_status_words(self):
        self.assertIn("retry: afield remember abcd1234",
                      rc.remember_words(dict(uuid="abcd1234-x", status="failed", title="T", at=0, error="boom")))
        self.assertIn("last note: T", rc.remember_words(dict(uuid="u", status="saved", title="T", at=0, note="/n.md")))


class NewTitle(unittest.TestCase):
    def test_a_title_that_looks_like_a_flag_is_refused(self):
        # the title is passed to claude after the flags; "-p x" would turn into a flag
        with self.assertRaises(SystemExit) as cm:
            rc.cmd_new("-p do something")
        self.assertIn("cannot start with '-'", str(cm.exception))


class PatchFixes(unittest.TestCase):
    def test_opening_a_chat_that_has_a_window_does_not_need_supervisor_state(self):
        with mock.patch.object(rc, "invocations", return_value={}), \
                mock.patch.object(rc, "tmux_panes", return_value=[]), \
                mock.patch.object(rc, "windowed_uuids", return_value={"abc"}):
            self.assertTrue(rc.make_terminal_ready({"uuid": "abc", "name": "n"}))

    def test_every_name_a_function_reads_is_defined(self):
        import ast, builtins
        with open(path) as fh:
            tree = ast.parse(fh.read())
        module = set()

        def top(node):  # names bound outside any function
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                    module.add(child.name)
                    if isinstance(child, ast.ClassDef):
                        top(child)
                    continue
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                    module.add(child.id)
                elif isinstance(child, (ast.Import, ast.ImportFrom)):
                    module.update(a.asname or a.name.split(".")[0] for a in child.names)
                elif isinstance(child, ast.ExceptHandler) and child.name:
                    module.add(child.name)
                top(child)
        top(tree)
        bad = []
        outer = []  # functions not inside another function: an inner one may read its parent's names

        def collect(node):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.FunctionDef):
                    outer.append(child)
                else:
                    collect(child)
        collect(tree)
        for fn in outer:
            local = {a.arg for a in ast.walk(fn) if isinstance(a, ast.arg)}  # parameters, also of inner functions
            for n in ast.walk(fn):
                if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                    local.add(n.id)
                elif isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                    local.add(n.name)
                elif isinstance(n, ast.ExceptHandler) and n.name:
                    local.add(n.name)
                elif isinstance(n, (ast.Import, ast.ImportFrom)):
                    local |= {a.asname or a.name.split(".")[0] for a in n.names}
                elif isinstance(n, (ast.Global, ast.Nonlocal)):
                    local |= set(n.names)
            for n in ast.walk(fn):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in local \
                        and n.id not in module and n.id != "__file__" and not hasattr(builtins, n.id):
                    bad.append(f"{fn.name}: {n.id}")
        self.assertEqual(bad, [])

    def config(self, text):
        path = os.path.join(tempfile.mkdtemp(), "config.json")
        with open(path, "w") as fh:
            fh.write(text)
        return rc.load_config(path)

    def test_an_unreadable_config_turns_off_everything_that_sends_data(self):
        config, problems = self.config('{"retire_saves_memory": false,}')
        for key in rc.OFF_WHEN_UNREADABLE:
            self.assertIs(config[key], False, key)
        self.assertTrue(problems)

    def test_a_mistyped_value_for_such_a_setting_means_off(self):
        config, problems = self.config('{"retire_saves_memory": "false"}')
        self.assertIs(config["retire_saves_memory"], False)
        self.assertTrue(problems)

    def test_served_dir_must_be_absolute_or_under_home(self):
        for good in ("/srv/chats", "~", "~/chats"):
            self.assertTrue(rc.config_value_ok("served_dir", good), good)
        for bad in ("work", "$HOME/x", "./chats"):
            self.assertFalse(rc.config_value_ok("served_dir", bad), bad)

    def test_a_damaged_registry_is_an_error_and_a_missing_one_is_empty(self):
        path = os.path.join(tempfile.mkdtemp(), "registry.json")
        with mock.patch.object(rc, "REGISTRY", path):
            self.assertEqual(rc.load(), {})
            for text in ("{not json", "[]"):
                with open(path, "w") as fh:
                    fh.write(text)
                with self.assertRaises(rc.RegistryError):
                    rc.load()

    def test_a_chat_too_old_to_reopen_is_dormant_not_starting(self):
        entry, now = {"state": "open"}, 10 * rc.MAX_AGE_SECONDS
        self.assertEqual(rc.describe(None, entry, mtime=now - rc.MAX_AGE_SECONDS - 1, now=now),
                         "dormant (afield reopen)")
        self.assertEqual(rc.describe(None, entry, mtime=now - 60, now=now), "starting")
        self.assertEqual(rc.describe(None, entry, mtime=0, now=now), "starting")  # no transcript yet

    def test_adopt_leaves_a_chat_with_no_messages_running(self):
        proc = {"uuid": "abc", "name": "n", "host": "external", "cwd": "/tmp", "link": None, "pid": 1}
        with mock.patch.object(rc, "Locked"), mock.patch.object(rc, "load", return_value={}), \
                mock.patch.object(rc, "tmux_panes", return_value=[]), \
                mock.patch.object(rc, "live_processes", return_value=[proc]), \
                mock.patch.object(rc, "has_conversation", return_value=False), \
                mock.patch.object(rc, "save") as save:
            with self.assertRaises(SystemExit) as cm:
                rc.cmd_adopt("abc")
        self.assertIn("no messages yet", str(cm.exception))
        save.assert_not_called()


GOOD_FACTS = dict(claude="/c/claude", tmux="/c/tmux", node="/c/npm", python_ok=True, session=True, login="ok",
                  package_manager="apt", served_dir="~/afield", installed=False, even_linked=False,
                  linger=False, claude_json={}, rc_done=False, always_on=False)
REPO = "/r/afield"


def plan_for(platform="linux", facts=None, **answers):
    answers.setdefault("dir", "~/afield")
    return rc.build_setup_plan(platform, answers, dict(GOOD_FACTS, **(facts or {})), REPO)


def by_id(plan):
    return {s["id"]: s for s in plan}


class SetupArgs(unittest.TestCase):
    def test_flags(self):
        o = rc.parse_setup_args(["--yes", "--dry-run", "--json", "--dir", "/x", "--with-even"])
        self.assertEqual((o["yes"], o["dry_run"], o["json"], o["dir"], o["even"]), (True, True, True, "/x", "install"))
        self.assertEqual(rc.parse_setup_args(["--dir=/y", "--without-even"])["even"], "remove")
        self.assertEqual(rc.parse_setup_args([])["even"], "keep")

    def test_bad_flags(self):
        for bad in (["--nope"], ["--dir"], ["--dir", "--yes"], ["--with-even", "--without-even"]):
            with self.assertRaises(ValueError):
                rc.parse_setup_args(bad)

    def test_even_is_refused_on_macos(self):
        self.assertIn("not supported on macOS", rc.setup_answers_error("macos", dict(even="install")))
        self.assertIsNone(rc.setup_answers_error("linux", dict(even="install")))
        self.assertIsNone(rc.setup_answers_error("macos", dict(even="remove")))

    def test_default_dir_avoids_the_repo_clone(self):
        home = tempfile.mkdtemp()
        repo = os.path.join(home, "afield")
        os.mkdir(repo)
        self.assertEqual(rc.setup_default_dir(repo, repo, home), "~/afield-chats")
        self.assertEqual(rc.setup_default_dir(repo + "/sub", repo, home), "~/afield-chats")
        self.assertEqual(rc.setup_default_dir("~/chats", repo, home), "~/chats")
        self.assertIn("repo clone", rc.setup_dir_warning(repo, repo, "macos"))
        self.assertIsNone(rc.setup_dir_warning("/elsewhere", repo, "macos"))


class SetupPlan(unittest.TestCase):
    def test_fresh_linux(self):
        p = by_id(plan_for())
        self.assertEqual([s["id"] for s in plan_for()][-5:], ["even", "install", "trust", "linger", "doctor"])
        self.assertEqual(p["install"]["state"], "todo")
        self.assertEqual(p["install"]["command"], "/r/afield/install.sh")
        self.assertEqual(p["install"]["args"], [])
        self.assertTrue(p["linger"]["sudo"] and p["linger"]["optional"])
        self.assertNotIn("remote-control", p)
        self.assertEqual(p["even"]["state"], "skipped")
        self.assertEqual(rc.setup_missing(plan_for()), [])

    def test_fresh_macos(self):
        p = by_id(plan_for("macos"))
        self.assertEqual(p["remote-control"]["state"], "todo")
        self.assertEqual(p["remote-control"]["command"], "afield enable-remote-control")
        self.assertTrue(p["always-on"]["system"])
        self.assertNotIn("linger", p)
        self.assertEqual(p["install"]["args"], [])

    def test_macos_never_passes_even_flags(self):
        self.assertEqual(rc.setup_install_flags("macos", "remove"), [])
        self.assertEqual(by_id(plan_for("macos", even="install"))["even"]["state"], "unsupported")

    def test_even_flags_on_linux(self):
        self.assertEqual(by_id(plan_for(even="install", facts=dict(even_version="0.20.2")))["install"]["args"], ["--with-even"])
        self.assertEqual(by_id(plan_for(even="remove"))["install"]["args"], ["--without-even"])

    def test_everything_already_done(self):
        facts = dict(installed=True, linger=True, claude_json={"projects": {os.path.realpath("/srv/chats"): {"hasTrustDialogAccepted": True}}},
                     served_dir="/srv/chats")
        p = by_id(plan_for(facts=facts, dir="/srv/chats"))
        for k in ("served-dir", "install", "trust", "linger"):
            self.assertEqual(p[k]["state"], "done", k)
        self.assertEqual(p["doctor"]["state"], "todo")
        mac = by_id(plan_for("macos", facts=dict(facts, rc_done=True, always_on=True), dir="/srv/chats"))
        self.assertEqual([k for k in ("remote-control", "always-on") if mac[k]["state"] != "done"], [])

    def test_changed_folder_or_even_makes_install_todo(self):
        facts = dict(installed=True, served_dir="/old")
        self.assertEqual(by_id(plan_for(facts=facts, dir="/new"))["install"]["state"], "todo")
        facts = dict(installed=True, served_dir="/new", even_linked=True)
        self.assertEqual(by_id(plan_for(facts=facts, dir="/new", even="remove"))["install"]["state"], "todo")
        self.assertEqual(by_id(plan_for(facts=facts, dir="/new"))["install"]["state"], "done")

    def test_missing_prerequisites_with_fixes(self):
        bare = dict(claude=None, tmux=None, python_ok=False, session=False, login="signed_out", node=None)
        miss = {s["id"]: s["fix"] for s in rc.setup_missing(plan_for(facts=bare))}
        self.assertEqual(sorted(miss), ["check-claude", "check-login", "check-python", "check-session", "check-tmux"])
        self.assertEqual(miss["check-tmux"], "sudo apt install tmux")
        self.assertIn("claude auth login", miss["check-login"])
        mac = {s["id"]: s["fix"] for s in rc.setup_missing(plan_for("macos", facts=bare))}
        self.assertEqual(mac["check-tmux"], "brew install tmux node python@3.12")
        self.assertEqual(mac["check-python"], "brew install tmux node python@3.12")
        self.assertEqual(mac["check-claude"], "brew install tmux node python@3.12 && npm install -g @anthropic-ai/claude-code")
        self.assertEqual(rc.setup_missing(plan_for(facts=dict(login="soon"))), [])
        fedora = {s["id"]: s["fix"] for s in rc.setup_missing(plan_for(facts=dict(tmux=None, package_manager="dnf")))}
        self.assertEqual(fedora["check-tmux"], "sudo dnf install tmux")

    def test_even_needs_the_right_version_only_when_asked(self):
        self.assertEqual(rc.setup_missing(plan_for(facts=dict(even_version="0.10.5"))), [])
        miss = rc.setup_missing(plan_for(even="install", facts=dict(even_version="0.10.4")))
        self.assertEqual([s["id"] for s in miss], ["check-even-terminal"])
        self.assertIn("--allow-scripts=node-pty @evenrealities/even-terminal@0.20.2", miss[0]["fix"])

    def test_folder_trust_is_read_for_the_chosen_folder(self):
        # a real folder: macOS rewrites paths like /home (an automount point) when they are resolved
        base = os.path.realpath(tempfile.mkdtemp())
        data = {"projects": {base: {"hasTrustDialogAccepted": True}}}
        self.assertEqual(by_id(plan_for(facts=dict(claude_json=data), dir=base + "/chats"))["trust"]["state"], "done")
        self.assertEqual(by_id(plan_for(facts=dict(claude_json=data), dir=base + "-elsewhere"))["trust"]["state"], "todo")

    def test_text_and_json_shapes(self):
        plan = plan_for(facts=dict(tmux=None))
        text = rc.setup_plan_text("linux", dict(dir="~/afield"), plan)
        self.assertIn("[todo] tmux is installed", text)
        self.assertIn("fix: sudo apt install tmux", text)
        self.assertIn("needs sudo", text)
        js = rc.setup_plan_json("linux", dict(dir="~/afield", even="keep"), plan)
        self.assertEqual((js["prerequisites_ok"], js["missing"]), (False, ["check-tmux"]))
        self.assertEqual(set(js["steps"][0]), {"id", "title", "changes", "kind", "state", "sudo", "system", "optional", "command", "fix", "args"})
        json.dumps(js)


class SetupFacts(unittest.TestCase):
    def facts(self, platform="linux", have=("claude", "tmux", "npm", "systemctl"), results=None, **kw):
        home = tempfile.mkdtemp()
        calls = []

        def which(name, path=None):
            return f"/bin/{name}" if name in have else None

        def run(cmd, **k):
            calls.append(cmd)
            out = (results or {}).get(cmd[0] if cmd[0] != "systemctl" else "systemctl", (0, ""))
            return subprocess.CompletedProcess(cmd, out[0], out[1], "")
        with mock.patch.object(rc, "read_login", return_value={"loggedIn": True, "loginExpiresAt": "2999-01-01T00:00:00Z"}):
            f = rc.gather_setup_facts(platform, REPO, which=which, run=run, home=home, served_dir="/s", claude_json={}, log_text="", **kw)
        return f, calls

    def test_linux_everything_present(self):
        f, calls = self.facts(results={"loginctl": (0, "yes\n")})
        self.assertEqual((f["claude"], f["tmux"], f["session"], f["login"], f["linger"]), ("/bin/claude", "/bin/tmux", True, "ok", True))
        self.assertTrue(f["python_ok"])
        self.assertFalse(f["installed"])

    def test_missing_pieces_are_detected(self):
        f, _ = self.facts(have=(), results={"systemctl": (1, "")})
        self.assertEqual((f["claude"], f["tmux"], f["session"], f["login"]), (None, None, False, None))
        f, _ = self.facts(results={"systemctl": (1, "")})
        self.assertFalse(f["session"])
        f, _ = self.facts(py=(3, 8, 0))
        self.assertFalse(f["python_ok"])

    def test_macos_session_and_always_on(self):
        f, calls = self.facts("macos", have=("claude", "tmux", "brew"), results={
            "defaults": (0, "someone\n"), "pmset": (0, " sleep 10\n displaysleep 5\n")})
        self.assertTrue(f["session"])
        self.assertFalse(f["always_on"])  # still sleeps
        self.assertEqual(f["package_manager"], "brew")
        self.assertIn(["launchctl", "print", f"gui/{os.getuid()}"], calls)
        f, _ = self.facts("macos", results={"defaults": (0, "someone\n"), "pmset": (0, " sleep 0\n")})
        self.assertTrue(f["always_on"])

    def test_only_reads_commands(self):
        _, calls = self.facts(results={"loginctl": (0, "no\n")})
        for cmd in calls:
            self.assertIn(cmd[0], ("systemctl", "loginctl"))
            self.assertNotIn("sudo", cmd)


class SetupRun(unittest.TestCase):
    """cmd_setup with a fake system: nothing real is read or run."""
    def go(self, args, platform="linux", facts=None, answers=(), tty=False, runs=None):
        runs = [] if runs is None else runs
        out, asked = [], []
        replies = list(answers)

        def ask(question, default):
            asked.append(question)
            return replies.pop(0) if replies else default
        code = rc.cmd_setup(args, platform=platform, repo=REPO,
                            gather=lambda p, r: dict(GOOD_FACTS, **(facts or {})),
                            ask=ask, run=lambda cmd: runs.append(cmd) or 0, out=out.append, stdin_tty=tty)
        return code, "\n".join(out), runs, asked

    def test_dry_run_changes_nothing(self):
        code, out, runs, asked = self.go(["--dry-run"])
        self.assertEqual((code, runs, asked), (0, [], []))
        self.assertIn("Dry run: nothing was changed.", out)

    def test_json_changes_nothing_even_with_yes(self):
        code, out, runs, _ = self.go(["--json", "--yes"])
        self.assertEqual((code, runs), (0, []))
        self.assertTrue(json.loads(out)["prerequisites_ok"])

    def test_missing_prerequisite_exit_codes(self):
        bad = dict(tmux=None)
        for args in (["--dry-run"], ["--yes"], ["--json"]):
            code, out, runs, _ = self.go(args, facts=bad)
            self.assertEqual((code, runs), (3, []), args)
        self.assertIn("sudo apt install tmux", out)

    def test_yes_runs_the_steps_in_order_and_asks_nothing(self):
        code, out, runs, asked = self.go(["--yes", "--dir", "/srv/chats"])
        self.assertEqual(asked, [])
        self.assertEqual([r[-1] if r[-1] in ("doctor",) else r[0] if r[0].endswith("install.sh") else "config" for r in runs],
                         ["config", "/r/afield/install.sh", "doctor"])
        self.assertEqual(runs[0][-4:], ["config", "set", "served_dir", "/srv/chats"])
        self.assertEqual(code, 4)  # the trust step is left to the user
        self.assertIn("for you: cd /srv/chats && claude", out)
        self.assertIn("afield new", out)

    def test_yes_when_everything_is_done_runs_only_doctor(self):
        facts = dict(installed=True, served_dir="/srv", linger=True,
                     claude_json={"projects": {"/srv": {"hasTrustDialogAccepted": True}}})
        code, out, runs, _ = self.go(["--yes", "--dir", "/srv"], facts=facts)
        self.assertEqual(code, 0)
        self.assertEqual([r[-1] for r in runs], ["doctor"])
        self.assertIn("Verified: afield doctor passed.", out)

    def test_even_refused_on_macos_before_anything(self):
        code, out, runs, _ = self.go(["--with-even", "--yes"], platform="macos")
        self.assertEqual((code, runs), (2, []))

    def test_even_flag_reaches_install_on_linux(self):
        _, _, runs, _ = self.go(["--yes", "--with-even"], facts=dict(even_version="0.20.2"))
        self.assertIn(["/r/afield/install.sh", "--with-even"], runs)

    def test_a_failed_step_stops_the_rest(self):
        runs = []
        out = []
        code = rc.cmd_setup(["--yes"], platform="linux", repo=REPO, gather=lambda p, r: dict(GOOD_FACTS),
                            run=lambda cmd: runs.append(cmd) or (1 if cmd[0].endswith("install.sh") else 0),
                            out=out.append, stdin_tty=False)
        self.assertEqual(code, 1)
        self.assertEqual([r[0] for r in runs], ["/r/afield/install.sh"])  # the folder was already set; no doctor
        self.assertIn("FAILED", "\n".join(out))

    def test_no_terminal_and_no_yes_is_a_usage_error(self):
        code, _, runs, _ = self.go([], tty=False)
        self.assertEqual((code, runs), (2, []))
        self.assertEqual(self.go(["--bogus"])[0], 2)

    def test_interactive_declining_changes_nothing(self):
        code, out, runs, asked = self.go([], tty=True, answers=["~/mine", "n", "n"])
        self.assertEqual((code, runs), (5, []))
        self.assertEqual(len(asked), 3)  # folder, glasses, go ahead

    def test_interactive_accepting_runs(self):
        code, out, runs, asked = self.go([], tty=True, answers=["/srv/c", "y", "y"], facts=dict(even_version="0.20.2"))
        self.assertIn(["/r/afield/install.sh", "--with-even"], runs)

    def test_macos_asks_about_remote_control_after_install(self):
        facts = dict(rc_done=False)
        runs = []
        codes = {"setup-check": 3}
        out = []
        code = rc.cmd_setup(["--dir", "/srv/c"], platform="macos", repo=REPO, gather=lambda p, r: dict(GOOD_FACTS, **facts),
                            ask=lambda q, d: "y", run=lambda cmd: runs.append(cmd) or codes.get(cmd[-1], 0),
                            out=out.append, stdin_tty=True)
        self.assertTrue(any(r[-1] == "enable-remote-control" for r in runs))
        self.assertTrue(all("with-even" not in " ".join(r) for r in runs))

    def test_macos_with_yes_leaves_remote_control_to_the_user(self):
        runs = []
        out = []
        code = rc.cmd_setup(["--yes", "--dir", "/srv/c"], platform="macos", repo=REPO, gather=lambda p, r: dict(GOOD_FACTS),
                            run=lambda cmd: runs.append(cmd) or (3 if cmd[-1] == "setup-check" else 0),
                            out=out.append, stdin_tty=False)
        self.assertFalse(any(r[-1] == "enable-remote-control" for r in runs))
        self.assertEqual(code, 4)
        self.assertIn("for you: afield enable-remote-control", "\n".join(out))

    def test_repo_clone_as_folder_is_refused(self):
        code, _, runs, _ = self.go(["--yes", "--dir", REPO])
        self.assertEqual((code, runs), (2, []))


class OpenFix(unittest.TestCase):
    def test_opening_a_chat_that_has_a_window_does_not_need_supervisor_state(self):
        with mock.patch.object(rc, "invocations", return_value={}), \
                mock.patch.object(rc, "tmux_panes", return_value=[]), \
                mock.patch.object(rc, "windowed_uuids", return_value={"abc"}):
            self.assertTrue(rc.make_terminal_ready({"uuid": "abc", "name": "n"}))

    def test_every_name_a_function_reads_is_defined(self):
        import ast, builtins
        with open(path) as fh:
            tree = ast.parse(fh.read())
        module = set()

        def top(node):  # names bound outside any function
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.ClassDef)):
                    module.add(child.name)
                    if isinstance(child, ast.ClassDef):
                        top(child)
                    continue
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                    module.add(child.id)
                elif isinstance(child, (ast.Import, ast.ImportFrom)):
                    module.update(a.asname or a.name.split(".")[0] for a in child.names)
                elif isinstance(child, ast.ExceptHandler) and child.name:
                    module.add(child.name)
                top(child)
        top(tree)
        bad = []
        outer = []  # functions not inside another function: an inner one may read its parent's names

        def collect(node):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.FunctionDef):
                    outer.append(child)
                else:
                    collect(child)
        collect(tree)
        for fn in outer:
            local = {a.arg for a in ast.walk(fn) if isinstance(a, ast.arg)}  # parameters, also of inner functions
            for n in ast.walk(fn):
                if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                    local.add(n.id)
                elif isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                    local.add(n.name)
                elif isinstance(n, ast.ExceptHandler) and n.name:
                    local.add(n.name)
                elif isinstance(n, (ast.Import, ast.ImportFrom)):
                    local |= {a.asname or a.name.split(".")[0] for a in n.names}
                elif isinstance(n, (ast.Global, ast.Nonlocal)):
                    local |= set(n.names)
            for n in ast.walk(fn):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in local \
                        and n.id not in module and n.id != "__file__" and not hasattr(builtins, n.id):
                    bad.append(f"{fn.name}: {n.id}")
        self.assertEqual(bad, [])


class PortFirstRun(unittest.TestCase):
    def test_trust_is_found_for_a_folder_written_with_a_tilde(self):
        path = os.path.realpath(os.path.expanduser("~/afield-test-chats"))
        data = {"projects": {path: {"hasTrustDialogAccepted": True}}}
        self.assertTrue(rc.folder_trusted("~/afield-test-chats", data))

    def test_only_a_known_bad_login_fails_setup(self):
        for state, met in (("ok", True), ("soon", True), ("unknown", True), ("signed_out", False), ("ended", False)):
            missing = [s["id"] for s in rc.setup_missing(plan_for(facts=dict(login=state)))]
            self.assertEqual("check-login" not in missing, met, state)

    def test_path_hint_only_when_the_command_would_not_be_found(self):
        self.assertIsNone(rc.path_hint("/usr/bin:/h/.local/bin", "/h"))
        self.assertIn('export PATH="$HOME/.local/bin:$PATH"', rc.path_hint("/usr/bin", "/h"))


if __name__ == "__main__":
    unittest.main()
