# -*- coding: utf-8 -*-
"""The reports of a playback reach the server in the order they were made, and
a pause goes on being reported.

The player told the server how a playback was going with requests that each
left on a thread of its own (fireAndForget), so nothing kept two of them in
order: a "playing" report handed in just before the stop could arrive after
the "stopped" one. And a pause was reported once, then nothing for as long as
it lasted - with the clock and the report timer hanging on pauseService() and
unPauseService(), which are not the only way in or out of a pause.

Both were found by the DreamFin fork, which shares this player, in its own
server's log; its fix (a6ced6a) is ported here, and so are these tests. What
they pin: the queue (one report at a time, in order, the caller never waits,
no progress after the stop), that a report says what was true when it was
MADE - the player may be on the next title by the time it leaves - and that
the pause follows the seek state enigma2 settles on.

Not ported, because here it is different: the reports are URLs the player
builds itself and hands to doRequest(), so there is no library call to teach
about playbacks; and the key the queue tells playbacks apart by is the
player's own, not the server's session id (see TestEveryPlaybackHasItsOwnKey).

DP_Player cannot be imported offline, so its handlers are compiled from the
source and run against stand-ins. The library and the HTTP requests are the
real ones, against the mock server.
"""
from __future__ import absolute_import

import ast
import io
import os
import sys
import threading
import unittest

try:
	from tests import helpers
	from tests.plexmock import MockPMS
except ImportError:  # direct invocation from the tests directory
	import helpers
	from plexmock import MockPMS

helpers.setup_environment()

from src.__common__ import SessionReports, PlaybackClock  # noqa: E402

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
PLAYER = os.path.join(SRC, "DP_Player.py")

MOVIE_ID = "104906"
OTHER_ID = "222847"
LENGTH = 6000  # seconds

TIMELINE = "/:/timeline"
TEAR_DOWN = "/video/:/transcode/universal/stop"
PING = "/video/:/transcode/universal/ping"
RESUME_POINT = "/:/progress"  # servers from before the timeline
WATCHED = "/:/scrobble"

HANDLERS = (
	"handleProgress", "stopTranscoding", "leavePlayerConfirmed", "updateTimeline", "buildTimelineUrl",
	"getPlaybackPosition", "getMediaDuration", "pauseService", "unPauseService", "onSeekStateChanged",
	"keepTranscoderAlive", "setPlayerData", "doSeek", "doSeekRelative",
)

# the calls to the server the player makes that are NOT reports of a playback,
# by the method they are made in, and why they stay out of the queue
NOT_A_REPORT = {
	"keepTranscoderAlive": "a ping every ten seconds: it says nothing about where the playback is",
	"downloadPoster": "fetches a picture and waits for it",
}

WAIT = 10    # seconds a test waits for something that has to happen
GRACE = 0.5  # seconds it gives something that must NOT happen


def drain(reports):
	"""Wait until the queue has sent everything handed in so far."""
	done = threading.Event()
	reports.send(done.set)
	if not done.wait(WAIT):
		raise AssertionError("the queue never sent what it was given")


class Held(object):
	"""A report that stays on its way to the server until the test lets it
	arrive - the slow request. With `when`, only the calls it picks."""

	def __init__(self, work, when=None):
		self.work = work
		self.when = when
		self.leaving = threading.Event()
		self.arrive = threading.Event()
		self.gaveUp = False

	def __call__(self, *args, **kwargs):
		if self.when is None or self.when(*args, **kwargs):
			self.leaving.set()
			if not self.arrive.wait(WAIT):
				self.gaveUp = True
		return self.work(*args, **kwargs)


#===============================================================================
# THE QUEUE
#===============================================================================

class TestTheQueue(unittest.TestCase):

	def setUp(self):
		self.reports = SessionReports()
		self.sent = []

	def report(self, name):
		return lambda: self.sent.append(name)

	def held(self, name):
		held = Held(self.report(name))
		self.addCleanup(held.arrive.set)
		return held

	def test_reports_leave_in_the_order_they_were_handed_in(self):
		for name in ("playing", "paused", "stopped", "torn down"):
			self.reports.send(self.report(name))
		drain(self.reports)

		self.assertEqual(self.sent, ["playing", "paused", "stopped", "torn down"])

	def test_the_caller_never_waits_for_a_report(self):
		slow = self.held("slow")
		self.reports.send(slow)  # a synchronous send would sit here

		self.assertTrue(slow.leaving.wait(WAIT), "the report was never sent")
		self.assertEqual(self.sent, [], "send() only came back once the report had arrived")
		slow.arrive.set()
		drain(self.reports)
		self.assertFalse(slow.gaveUp)
		self.assertEqual(self.sent, ["slow"])

	def test_nothing_overtakes_a_report_that_is_on_its_way(self):
		progress = self.held("progress")
		stopLeft = threading.Event()

		def stopped():
			stopLeft.set()
			self.sent.append("stopped")

		self.reports.sendProgress("playback-A", progress)
		self.assertTrue(progress.leaving.wait(WAIT))
		self.reports.close("playback-A")
		self.reports.send(stopped)
		self.reports.send(self.report("torn down"))

		self.assertFalse(stopLeft.wait(GRACE), "the stop report left while a progress report was still on its way")
		progress.arrive.set()
		drain(self.reports)
		self.assertEqual(self.sent, ["progress", "stopped", "torn down"])

	def test_a_progress_report_still_waiting_is_dropped_when_its_playback_closes(self):
		first = self.held("first")
		self.reports.send(first)
		self.assertTrue(first.leaving.wait(WAIT))
		self.assertTrue(self.reports.sendProgress("playback-A", self.report("progress")))

		self.reports.close("playback-A")
		self.reports.send(self.report("stopped"))
		first.arrive.set()
		drain(self.reports)

		self.assertEqual(self.sent, ["first", "stopped"])

	def test_no_progress_report_is_taken_once_the_playback_is_closed(self):
		self.reports.close("playback-A")

		self.assertFalse(self.reports.sendProgress("playback-A", self.report("late progress")))
		drain(self.reports)
		self.assertEqual(self.sent, [])

	def test_closing_one_playback_leaves_the_next_one_alone(self):
		first = self.held("first")
		self.reports.send(first)
		self.assertTrue(first.leaving.wait(WAIT))
		self.reports.sendProgress("playback-A", self.report("progress of A"))
		self.reports.sendProgress("playback-B", self.report("progress of B"))

		self.reports.close("playback-A")
		first.arrive.set()
		drain(self.reports)

		self.assertEqual(self.sent, ["first", "progress of B"])
		self.assertTrue(self.reports.sendProgress("playback-B", self.report("more of B")))
		drain(self.reports)
		self.assertEqual(self.sent, ["first", "progress of B", "more of B"])

	def test_a_slow_server_gets_the_newest_progress_not_a_backlog(self):
		first = self.held("first")
		self.reports.send(first)
		self.assertTrue(first.leaving.wait(WAIT))

		for second in (5, 10, 15):
			self.assertTrue(self.reports.sendProgress("playback-A", self.report("progress at %d" % second)))
		first.arrive.set()
		drain(self.reports)

		self.assertEqual(self.sent, ["first", "progress at 15"])

	def test_a_report_that_fails_does_not_hold_up_the_ones_behind_it(self):
		def dead_server():
			raise IOError("connection refused")

		self.reports.send(dead_server)
		self.reports.send(self.report("stopped"))
		drain(self.reports)

		self.assertEqual(self.sent, ["stopped"])

	def test_no_thread_is_left_waiting_between_two_playbacks(self):
		workers = []
		self.reports.send(lambda: workers.append(threading.current_thread()))
		drain(self.reports)
		workers[0].join(WAIT)
		self.assertFalse(workers[0].is_alive(), "the worker went on living with nothing to send")
		self.assertIsNot(workers[0], threading.current_thread())

		# ... and the next playback still gets its reports out
		self.reports.send(self.report("playing"))
		drain(self.reports)
		self.assertEqual(self.sent, ["playing"])


#===============================================================================
# THE PLAYER
#===============================================================================

def _player_class():
	handle = io.open(PLAYER, "rb")  # bytes, so a py2 parser does not trip over the encoding declaration
	try:
		tree = ast.parse(handle.read(), filename=PLAYER)
	finally:
		handle.close()
	classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "DP_Player"]
	if not classes:
		raise AssertionError("class DP_Player not found in DP_Player.py")
	return classes[0]


def _compile_player(namespace):
	"""HANDLERS of DP_Player as plain functions compiled against namespace,
	and the class attributes the real class sets to a literal."""
	found, attributes = {}, {}
	for node in _player_class().body:
		if isinstance(node, ast.FunctionDef) and node.name in HANDLERS:
			if sys.version_info >= (3, 8):
				module = ast.Module(body=[node], type_ignores=[])
			else:
				module = ast.Module(body=[node])
			exec(compile(module, PLAYER, "exec"), namespace)
			found[node.name] = namespace[node.name]
		elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
			try:
				attributes[node.targets[0].id] = ast.literal_eval(node.value)
			except ValueError:
				pass
	missing = [name for name in HANDLERS if name not in found]
	if missing:
		raise AssertionError("DP_Player has no %s" % ", ".join(missing))
	return found, attributes


class _InfoBarSeek(object):
	"""What InfoBarSeek does with a pause, as far as the player can tell
	(read in InfoBarGenerics of OpenATV 6.4, 7.6 and 8.0): every way in and
	out of a pause ends in setSeekState(), a service that cannot pause stays
	playing, and the listeners are told the state it settled on."""

	SEEK_STATE_PLAY = (0, 0, 0, ">")
	SEEK_STATE_PAUSE = (1, 0, 0, "||")
	canPause = True

	def __init__(self):
		self.seekstate = self.SEEK_STATE_PLAY
		self.lastseekstate = self.SEEK_STATE_PLAY
		self.onPlayStateChanged = []

	def setSeekState(self, state):
		if not self.canPause:
			state = self.SEEK_STATE_PLAY
		self.seekstate = state
		for listener in self.onPlayStateChanged:
			listener(self.seekstate)
		return True

	def pauseService(self):
		self.lastseekstate = self.seekstate
		self.setSeekState(self.SEEK_STATE_PAUSE)

	def resumeAtLastSpeed(self):
		"""The pause key with "last speed" picked for it in the image's seek
		settings: it does not go through unPauseService()."""
		self.setSeekState(self.lastseekstate)
		self.lastseekstate = self.SEEK_STATE_PLAY

	def hide(self):
		pass

	def doSeek(self, pts):
		pass

	def doSeekRelative(self, pts):
		pass


class _Timer(object):
	"""An eTimer that only remembers what was asked of it."""

	def __init__(self):
		self.callback = []
		self.started = []
		self.stopped = 0

	def start(self, ms, singleShot=False):
		self.started.append((ms, singleShot))

	def stop(self):
		self.stopped += 1


class _Anything(object):
	"""A widget, the navigation, the settings: whatever is asked of it."""

	value = False

	def __getattr__(self, name):
		return _Anything()

	def __call__(self, *args, **kwargs):
		return None


class _Wall(object):
	"""The wall clock, moved by the test."""

	def __init__(self):
		self.now = 1000.0

	def __call__(self):
		return self.now


class Outbox(object):
	"""Stands in for the queue: keeps what the player hands in, in order, and
	sends none of it until the test says so - as a busy worker would."""

	def __init__(self):
		self.handed = []  # ("close", playback) | ("send", work) | ("progress", playback, work)

	def send(self, work):
		self.handed.append(("send", work))

	def sendProgress(self, playback, work):
		self.handed.append(("progress", playback, work))
		return True

	def close(self, playback):
		self.handed.append(("close", playback))

	def kinds(self):
		return [entry[0] for entry in self.handed]

	def deliver(self):
		handed, self.handed = self.handed, []
		for entry in handed:
			if entry[0] != "close":
				entry[-1]()


class PlayerCase(unittest.TestCase):
	"""The player's own handlers, wired to the real library and the mock
	server: a transcoded title, 600 s in, the server's session-A."""

	def setUp(self):
		self.mock = MockPMS().start()
		self.addCleanup(self.mock.stop)
		for path in (TIMELINE, TEAR_DOWN, PING, RESUME_POINT, WATCHED):
			self.mock.add_xml(path, "<MediaContainer/>")
		self.lib = helpers.make_plex_instance(mock=self.mock)
		self.mock.reset_requests()

		self.reports = self.the_queue()
		self.pings = []
		self.wall = _Wall()
		namespace = {
			"sessionReports": self.reports,
			"fireAndForget": self.pings.append,
			"printl": lambda *args, **kwargs: None,
			"encodeThat": lambda text: text,
			"config": _Anything(),
			"eTimer": _Timer,
			"TIMELINE_INTERVAL_MS": 5000,
		}
		handlers, attributes = _compile_player(namespace)
		members = dict(attributes)
		members.update(handlers)
		members.update({
			"getPlayPosition": lambda player: (-1, 0),  # an HLS stream: the decoder has no position
			"__getitem__": lambda player, name: _Anything(),
			"close": lambda player, *args: None,
		})
		player = type("DP_Player", (_InfoBarSeek,), members)()
		namespace["DP_Player"] = type(player)
		player.onPlayStateChanged.append(player.onSeekStateChanged)  # as __init__ does, see TestTheWiring
		player.session = _Anything()
		player.plexInstance = self.lib
		player.server = self.mock.address
		player.id = MOVIE_ID
		player.playSessionID = "session-A"
		player.transcodingSession = "session-A"
		player.reportsPlayback = "playback-A"
		player.playbackType = "1"
		player.universalTranscoder = True
		player.multiUserServer = True
		player.calculateEndingTime = False
		player.resumeStamp = None
		player.videoData = {"duration": str(LENGTH * 1000)}
		player.timelineWatcher = _Timer()
		player.playbackClock = PlaybackClock(timeSource=self.wall)
		player.playbackClock.start(600)
		self.player = player

	def the_queue(self):
		return Outbox()

	def later(self, seconds):
		self.wall.now += seconds

	def said(self):
		"""What the server was told about playbacks, in the order it heard it."""
		heard = []
		for request in self.mock.requests:
			path, query = request["path"], request["query"]
			if path == TIMELINE:
				heard.append((query["state"][0], query["X-Plex-Session-Identifier"][0], int(query["time"][0]) // 1000))
			elif path == TEAR_DOWN:
				heard.append(("torn down", query["session"][0]))
			elif path == PING:
				heard.append(("ping", query["session"][0]))
			elif path == RESUME_POINT:
				heard.append(("resume point", query["key"][0], int(query["time"][0]) // 1000))
			elif path == WATCHED:
				heard.append(("watched", query["key"][0]))
		return heard

	def titles(self):
		"""The title each timeline report was about."""
		return [request["query"]["ratingKey"][0] for request in self.mock.requests_for(TIMELINE)]

	def the_player_moves_on_to_the_next_title(self):
		self.player.id = OTHER_ID
		self.player.playSessionID = "session-B"
		self.player.transcodingSession = "session-B"
		self.player.reportsPlayback = "playback-B"


class TestLeavingAPlayback(PlayerCase):

	def test_the_playback_is_closed_first_then_the_stop_then_the_tear_down(self):
		self.player.leavePlayerConfirmed(True)

		self.assertEqual(self.reports.handed[0], ("close", "playback-A"))
		self.assertEqual(self.reports.kinds(), ["close", "send", "send"])
		self.reports.deliver()
		self.assertEqual(self.said(), [("stopped", "session-A", 600), ("torn down", "session-A")])

	def test_what_the_reports_say_is_read_when_they_are_made(self):
		self.player.leavePlayerConfirmed(True)
		self.the_player_moves_on_to_the_next_title()
		self.reports.deliver()

		self.assertEqual(self.said(), [("stopped", "session-A", 600), ("torn down", "session-A")])
		self.assertEqual(self.titles(), [MOVIE_ID])

	def test_a_progress_report_is_about_the_playback_it_was_made_in(self):
		self.player.updateTimeline()
		self.assertEqual(self.reports.handed[0][:2], ("progress", "playback-A"))
		self.the_player_moves_on_to_the_next_title()
		self.reports.deliver()

		self.assertEqual(self.said(), [("playing", "session-A", 600)])
		self.assertEqual(self.titles(), [MOVIE_ID])

	def test_leaving_before_there_is_a_position_still_closes_the_playback(self):
		self.player.playbackClock.start(0)

		self.player.leavePlayerConfirmed(True)

		self.assertEqual(self.reports.handed[0], ("close", "playback-A"))
		self.reports.deliver()
		self.assertEqual(self.said(), [("torn down", "session-A")], "there is no position to store a resume point at")

	def test_a_server_from_before_the_timeline_gets_its_resume_point_through_the_queue(self):
		self.player.timelineWatcher = None

		self.player.leavePlayerConfirmed(True)

		self.assertEqual(self.reports.kinds(), ["close", "send", "send"])
		self.reports.deliver()
		self.assertEqual(self.said(), [("resume point", MOVIE_ID, 600), ("torn down", "session-A")])

	def test_and_near_the_end_it_is_marked_watched_through_the_queue(self):
		self.player.timelineWatcher = None
		self.player.playbackClock.start(5900)

		self.player.leavePlayerConfirmed(True)

		self.assertEqual(self.reports.kinds(), ["close", "send", "send"])
		self.reports.deliver()
		self.assertEqual(self.said(), [("watched", MOVIE_ID), ("torn down", "session-A")])

	def test_the_ping_of_the_transcoder_does_not_wait_in_the_queue(self):
		self.player.keepTranscoderAlive()

		self.assertEqual(self.reports.handed, [], "the ping was queued: on a slow server they pile up ahead of the stop report")
		self.assertEqual(len(self.pings), 1)
		self.pings[0]()
		self.assertEqual(self.said(), [("ping", "session-A")])


class TestTheReportsArriveInOrder(PlayerCase):
	"""The same handlers on the real queue, with a "playing" report that is
	slow to reach the server."""

	def the_queue(self):
		return SessionReports()

	def a_slow_playing_report(self):
		slow = Held(self.lib.doRequest, when=lambda url, *args, **kwargs: "state=playing" in url)
		self.lib.doRequest = slow
		self.addCleanup(slow.arrive.set)
		return slow

	def test_a_playing_report_on_its_way_reaches_the_server_before_the_stop(self):
		slow = self.a_slow_playing_report()
		stopLeft = threading.Event()

		def watched(url, *args, **kwargs):
			if "state=stopped" in url:
				stopLeft.set()
			return slow(url, *args, **kwargs)

		self.lib.doRequest = watched

		self.later(54)
		self.player.updateTimeline()  # the tick at 654 s
		self.assertTrue(slow.leaving.wait(WAIT))
		self.later(3)
		self.player.leavePlayerConfirmed(True)  # STOP at 657 s

		self.assertFalse(stopLeft.wait(GRACE), "the stop report left while the playing report was still on its way")
		slow.arrive.set()
		drain(self.reports)
		self.assertFalse(slow.gaveUp)
		self.assertEqual(self.said(), [
			("playing", "session-A", 654),
			("stopped", "session-A", 657),
			("torn down", "session-A"),
		])

	def test_a_playing_report_on_its_way_reaches_the_server_before_the_pause(self):
		slow = self.a_slow_playing_report()

		self.later(54)
		self.player.updateTimeline()  # the tick at 654 s
		self.assertTrue(slow.leaving.wait(WAIT))
		self.later(3)
		self.player.pauseService()  # PAUSE at 657 s

		slow.arrive.set()
		drain(self.reports)
		self.assertEqual(self.said(), [("playing", "session-A", 654), ("paused", "session-A", 657)])

	def test_a_report_waiting_behind_it_never_leaves(self):
		slow = self.a_slow_playing_report()
		self.player.updateTimeline()
		self.assertTrue(slow.leaving.wait(WAIT))
		self.later(5)
		self.player.updateTimeline()  # waits behind the slow one

		self.later(1)
		self.player.leavePlayerConfirmed(True)
		slow.arrive.set()
		drain(self.reports)

		self.assertEqual(self.said(), [
			("playing", "session-A", 600),
			("stopped", "session-A", 606),
			("torn down", "session-A"),
		])

	def test_a_tick_that_fires_after_leaving_is_not_reported(self):
		self.player.leavePlayerConfirmed(True)
		self.later(5)
		self.player.updateTimeline()
		drain(self.reports)

		self.assertEqual(self.said(), [("stopped", "session-A", 600), ("torn down", "session-A")])


class TestAPause(PlayerCase):

	def heard(self):
		self.reports.deliver()
		return self.said()

	def test_a_pause_is_reported_at_once_and_goes_on_being_reported(self):
		self.player.pauseService()

		self.assertEqual(self.heard(), [("paused", "session-A", 600)])
		self.assertEqual(self.player.timelineWatcher.stopped, 0, "the report timer was stopped: nothing is said for the rest of the pause")

		# two minutes into the pause: still there, still at the same second
		self.later(120)
		self.player.updateTimeline()
		self.assertEqual(self.heard()[-1], ("paused", "session-A", 600))

	def test_the_end_of_a_pause_is_reported_at_once(self):
		self.player.pauseService()
		self.later(120)

		self.player.unPauseService()

		self.assertEqual(self.heard()[-1], ("playing", "session-A", 600))
		self.later(30)
		self.player.updateTimeline()
		self.assertEqual(self.heard()[-1], ("playing", "session-A", 630))

	def test_a_pause_ended_without_unPauseService_restarts_the_clock_and_says_so(self):
		self.player.pauseService()
		self.later(120)

		self.player.resumeAtLastSpeed()

		self.assertEqual(self.heard()[-1], ("playing", "session-A", 600))
		self.later(30)
		self.player.updateTimeline()
		self.assertEqual(self.heard()[-1], ("playing", "session-A", 630))

	def test_a_pause_the_box_turns_down_is_not_reported(self):
		self.player.canPause = False

		self.player.pauseService()

		self.assertEqual(self.heard(), [])
		self.assertEqual(self.player.timelineWatcher.stopped, 0)
		self.later(30)
		self.player.updateTimeline()
		self.assertEqual(self.heard(), [("playing", "session-A", 630)])

	def test_a_seek_state_that_changes_nothing_sends_nothing(self):
		self.player.setSeekState(self.player.SEEK_STATE_PLAY)  # every service start does this
		self.player.onSeekStateChanged((0, 8, 0, ">> 8x"))     # winding by jumps

		self.assertEqual(self.reports.handed, [])
		self.assertEqual(self.player.timelineWatcher.started, [])
		self.later(30)
		self.assertEqual(self.player.getPlaybackPosition(), 630)

	def test_each_change_sets_the_report_timer_going_for_a_whole_interval(self):
		# bufferEmpty() stops that timer as well, and the end of a pause has
		# always started it again; and the report made at the change is not
		# followed by another one a moment later
		self.player.pauseService()
		self.assertEqual(self.player.timelineWatcher.started, [(5000, False)])

		self.player.unPauseService()
		self.assertEqual(self.player.timelineWatcher.started, [(5000, False), (5000, False)])
		self.assertEqual(self.reports.kinds(), ["progress", "progress"])

	def test_the_next_title_of_a_list_does_not_start_with_the_end_of_a_pause(self):
		# next/previous pressed while paused: the service of the new title
		# starts playing, and that must not go out as a report of the new
		# title before its own report timer is set up
		self.player.pauseService()
		self.player.handleProgress()  # as playNextEntry() does
		self.reports.deliver()
		self.the_player_moves_on_to_the_next_title()

		self.player.setSeekState(self.player.SEEK_STATE_PLAY)

		self.assertEqual(self.reports.handed, [])

	def test_what_counts_as_paused_is_what_the_reports_say(self):
		# winding by jumps hands over a made-up state; the pause is the one in
		# seekstate, which is what every report is filled in from
		self.player.pauseService()
		self.assertEqual(self.heard(), [("paused", "session-A", 600)])

		self.player.onSeekStateChanged((0, 8, 0, ">> 8x"))

		self.assertEqual(self.reports.handed, [])
		self.later(30)
		self.assertEqual(self.player.getPlaybackPosition(), 600)


class TestAFilePlayedDirectly(PlayerCase):
	"""The decoder has a position to offer - except when it says zero. Measured
	by the DreamFin fork on OpenATV 7.6 (GStreamer 1.28), a file over HTTP: for
	as long as a pause lasts getPlayPosition() answers (0, 0), a valid result,
	from the very first read after the pause; and it goes on answering that
	for the first moments after the pause ends."""

	LYING_AFTER_A_PAUSE = 2  # reads

	def setUp(self):
		PlayerCase.setUp(self)
		self.position = 600  # where the picture really is, in seconds
		self.stillLying = 0
		self.asked = 0
		type(self.player).getPlayPosition = lambda player: self.the_decoder()
		self.player.playbackType = "0"
		self.player.universalTranscoder = False

	def the_decoder(self):
		self.asked += 1
		if self.player.seekstate == self.player.SEEK_STATE_PAUSE:
			self.stillLying = self.LYING_AFTER_A_PAUSE
			return (0, 0)
		if self.stillLying:
			self.stillLying -= 1
			return (0, 0)
		return (0, self.position * 90000)

	def plays_for(self, seconds):
		self.later(seconds)
		self.position += seconds

	def heard(self):
		self.reports.deliver()
		return self.said()

	def test_the_decoder_is_believed_while_it_plays(self):
		# our clock was started at 600 and the wall says no time has passed:
		# what is reported is where the decoder says the picture is
		self.position = 642

		self.player.updateTimeline()

		self.assertEqual(self.heard(), [("playing", "session-A", 642)])
		self.assertEqual(self.player.playbackClock.tell(), 642)

	def test_one_second_in_is_a_position(self):
		self.position = 1

		self.player.updateTimeline()

		self.assertEqual(self.heard(), [("playing", "session-A", 1)])

	def test_a_pause_is_reported_where_it_was_made_not_at_zero(self):
		self.plays_for(54)
		self.player.updateTimeline()  # the tick at 654 s
		self.plays_for(3)

		self.player.pauseService()  # PAUSE at 657 s

		self.assertEqual(self.heard(), [("playing", "session-A", 654), ("paused", "session-A", 657)])

	def test_a_pause_made_after_winding_is_where_the_decoder_last_said(self):
		# wound forward since the last report: the picture has moved much
		# further than the wall clock, and our clock only knows the wall
		self.player.updateTimeline()  # the tick at 600 s
		self.later(2)
		self.position = 900

		self.player.pauseService()

		self.assertEqual(self.heard()[-1], ("paused", "session-A", 900))

	def test_a_long_pause_goes_on_being_reported_where_it_was_made(self):
		self.plays_for(57)
		self.player.pauseService()

		for tick in range(3):
			self.later(5)
			self.player.updateTimeline()

		self.assertEqual(self.heard(), [("paused", "session-A", 657)] * 4)
		self.assertEqual(self.player.playbackClock.tell(), 657, "the clock was dragged to the zero of the decoder")

	def test_a_stop_made_in_a_pause_sends_its_report_where_the_pause_was(self):
		self.plays_for(57)
		self.player.pauseService()
		self.later(60)

		self.player.leavePlayerConfirmed(True)

		self.assertEqual(self.heard(), [("paused", "session-A", 657), ("stopped", "session-A", 657)])

	def test_the_next_title_asked_for_in_a_pause_leaves_this_one_where_the_pause_was(self):
		self.plays_for(57)
		self.player.pauseService()
		self.later(60)

		self.player.handleProgress()  # as playNextEntry() does

		self.assertEqual(self.heard(), [("paused", "session-A", 657), ("stopped", "session-A", 657)])

	def test_the_end_of_a_pause_is_reported_where_the_pause_was_not_at_zero(self):
		self.plays_for(57)
		self.player.pauseService()
		self.later(120)

		self.player.unPauseService()  # the decoder still says zero ...
		self.plays_for(3)
		self.player.updateTimeline()  # ... and here too

		self.assertEqual(self.heard()[1:], [("playing", "session-A", 657), ("playing", "session-A", 660)])
		self.assertEqual((self.asked, self.stillLying), (4, 0), "this test has stopped looking at the zeros of the decoder")

	def test_and_the_decoder_is_believed_again_once_it_has_a_position(self):
		self.plays_for(57)
		self.player.pauseService()
		self.player.unPauseService()
		self.player.updateTimeline()
		self.reports.deliver()
		self.mock.reset_requests()

		# the picture went back to the key frame before the pause, as the
		# image's own player does, and has played four seconds from there
		self.later(4)
		self.position = 655
		self.player.updateTimeline()

		self.assertEqual(self.heard(), [("playing", "session-A", 655)])
		self.assertEqual(self.player.playbackClock.tell(), 655)

	def test_a_jump_made_in_a_pause_moves_what_is_reported(self):
		self.plays_for(57)
		self.player.pauseService()

		self.player.doSeekRelative(30 * 90000)
		self.player.updateTimeline()

		self.assertEqual(self.heard()[-1], ("paused", "session-A", 687))

	def test_a_title_started_at_its_resume_point_is_not_reported_at_zero_before_the_jump(self):
		# resumed at minute 40: the service starts at the beginning and the
		# jump comes a moment later. The clock starts at the resume point
		self.player.playbackClock.start(2400)
		self.position = 0

		self.player.updateTimeline()
		self.later(2)
		self.player.leavePlayerConfirmed(True)  # stopped before the jump has run

		self.assertEqual(self.heard(), [("playing", "session-A", 2400), ("stopped", "session-A", 2402)])

	def test_the_first_second_of_a_title_is_reported_at_zero(self):
		self.player.playbackClock.start(0)
		self.position = 0

		self.player.updateTimeline()

		self.assertEqual(self.heard(), [("playing", "session-A", 0)])

	def test_and_leaving_in_that_first_second_still_stores_no_resume_point(self):
		self.player.playbackClock.start(0)
		self.position = 0

		self.player.leavePlayerConfirmed(True)

		self.assertEqual(self.reports.handed[0], ("close", "playback-A"))
		self.assertEqual(self.heard(), [], "a stop report at zero would cost the title the resume point it had")


class TestEveryPlaybackHasItsOwnKey(PlayerCase):
	"""The queue refuses the progress of a playback that has been closed, so
	what it tells playbacks apart by must never come back. The server's
	session id does: an extra started after a title carries the id of that
	title, playLibraryMedia() only mints one when there is none."""

	def the_queue(self):
		return SessionReports()

	def the_player_is_given(self, itemId, session, resumeAt=0):
		self.player.playerData = {0: {
			"videoData": {"title": "a title", "summary": "", "duration": str(LENGTH * 1000)},
			"resumeStamp": resumeAt * 1000,
			"server": self.mock.address,
			"id": itemId,
			"multiUserServer": True,
			"playSessionID": session,
			"playUrl": "http://%s/video.m3u8" % self.mock.address,
			"transcodingSession": session,
			"playbackType": "1",
			"connectionType": "0",
			"universalTranscoder": True,
			"localAuth": False,
		}}
		self.player.currentIndex = 0
		self.player.setPlayerData()

	def test_the_player_gives_every_playback_a_new_key(self):
		self.the_player_is_given(MOVIE_ID, "session-A")
		first = self.player.reportsPlayback
		self.the_player_is_given(OTHER_ID, "session-A")

		self.assertIsNotNone(first)
		self.assertNotEqual(self.player.reportsPlayback, first)
		self.assertNotEqual(first, "session-A", "the key is the server's session id, which an extra shares with the title before it")

	def test_an_extra_with_the_session_of_the_title_before_it_is_still_reported(self):
		self.the_player_is_given(MOVIE_ID, "session-A")
		self.player.updateTimeline()
		drain(self.reports)  # or leaving may find it still waiting, and drop it
		self.player.leavePlayerConfirmed(True)

		self.the_player_is_given(OTHER_ID, "session-A")  # the extra: same session, see the class
		self.player.playbackClock.start(30)
		self.player.updateTimeline()
		drain(self.reports)

		self.assertEqual(self.said(), [
			("playing", "session-A", 600),
			("stopped", "session-A", 600),
			("torn down", "session-A"),
			("playing", "session-A", 30),
		])
		self.assertEqual(self.titles(), [MOVIE_ID, MOVIE_ID, OTHER_ID])


class TestTheWiring(unittest.TestCase):
	"""What the compiled handlers cannot show: __init__ is not run by these
	tests, and a report sent past the queue would simply not be looked at.
	The source is read instead."""

	@classmethod
	def setUpClass(cls):
		cls.player = _player_class()

	@staticmethod
	def _is_method_call(node, owner, names):
		return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in names \
				and (owner is None or (isinstance(node.func.value, ast.Name) and node.func.value.id == owner))

	def methods(self):
		return [node for node in self.player.body if isinstance(node, ast.FunctionDef)]

	def queued(self):
		"""The lambdas handed to the queue, with the method they are in."""
		found = []
		for method in self.methods():
			for node in ast.walk(method):
				if self._is_method_call(node, "sessionReports", ("send", "sendProgress")):
					found.extend((method.name, arg) for arg in node.args if isinstance(arg, ast.Lambda))
		return found

	def test_the_player_listens_to_the_seek_state_once_the_seek_bar_exists(self):
		init = [node for node in self.methods() if node.name == "__init__"][0]
		listens = [node.lineno for node in ast.walk(init)
				if self._is_method_call(node, None, ("append",))
				and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "onPlayStateChanged"
				and isinstance(node.args[0], ast.Attribute) and node.args[0].attr == "onSeekStateChanged"]
		mixins = [node.lineno for node in ast.walk(init) if self._is_method_call(node, "x", ("__init__",))]

		self.assertEqual(len(listens), 1, "__init__ must hook onSeekStateChanged into onPlayStateChanged, once")
		self.assertTrue(mixins, "the loop that initialises the InfoBar mixins is gone: check this test")
		self.assertGreater(listens[0], max(mixins), "InfoBarSeek.__init__ creates the list: hook in after it")

	def test_every_report_of_a_playback_goes_through_the_queue(self):
		inTheQueue = {}
		for name, work in self.queued():
			for node in ast.walk(work):
				if self._is_method_call(node, None, ("doRequest",)):
					inTheQueue[node.lineno] = name

		pastTheQueue = {}
		for method in self.methods():
			for node in ast.walk(method):
				if self._is_method_call(node, None, ("doRequest",)) and node.lineno not in inTheQueue:
					pastTheQueue[node.lineno] = method.name

		self.assertEqual(sorted(set(pastTheQueue.values())), sorted(NOT_A_REPORT),
				"a request to the server is sent past the queue, so nothing keeps it in order: %r" % (pastTheQueue,))
		self.assertEqual(sorted(set(inTheQueue.values())), ["handleProgress", "stopTranscoding", "updateTimeline"])
		self.assertEqual(len(inTheQueue), 5, "stopped, resume point, watched, tear down and the timeline tick")

	def test_a_queued_report_reads_nothing_from_the_player_when_it_runs(self):
		queued = self.queued()
		self.assertTrue(queued)
		for name, work in queued:
			names = [node.id for node in ast.walk(work) if isinstance(node, ast.Name)]
			self.assertNotIn("self", names,
					"%s(), line %d: the report reads the player when it RUNS - by then it may be on the next title" % (name, work.lineno))

	def test_the_playback_is_closed_before_anything_can_leave_handleProgress(self):
		handle = [node for node in self.methods() if node.name == "handleProgress"][0]
		closes = [node.lineno for node in ast.walk(handle) if self._is_method_call(node, "sessionReports", ("close",))]
		tries = [node.lineno for node in handle.body if node.__class__.__name__ in ("Try", "TryExcept", "TryFinally")]
		returns = [node.lineno for node in ast.walk(handle) if isinstance(node, ast.Return)]

		self.assertEqual(len(closes), 1)
		self.assertTrue(tries and returns, "handleProgress() has changed shape: check this test")
		self.assertLess(closes[0], min(tries + returns), "there are ways out of handleProgress() that send no stop report")


if __name__ == "__main__":
	unittest.main()
