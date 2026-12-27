# -*- coding: utf-8 -*-
"""A view that never touched the blue button plays in the configured mode.

The library view keeps the playback mode it hands to the player in
self.playbackMode. Until the blue button was pressed that was the class
default, the placeholder "default", and PlexLibrary.setPlaybackType() matched
no branch for it: the library object - one per server, shared by every view -
simply kept the mode of whatever had played before. So after one title played
with the blue button on "Streamed", the next view said "playback mode
'Transcoded'" on its blue button (the configured mode) and played Streamed.

Seen on the receiver on 2026-12-13: a run meant to be transcoded came out as
direct play (206 answers on the wire, transcoder pings answered 404). The
DreamFin fork, which shares the view, fixed its side in July (there the
configured mode never took effect at all).

Two halves, both checked here:

- the view: initPlaybackMode() leaves self.playbackMode at the configured
  mode, so the player is always told a real mode;
- the library: anything that is not a mode ("default" from a caller that
  never chose) means the configured mode, never "whatever was left behind" -
  and never a silent drop to Streamed for a server set to Transcoded.

DP_View cannot be imported here (it pulls in the player and InfoBarGenerics),
so its two methods are compiled from the source, as test_letter_filter does.
"""

import ast
import io
import os
import unittest

try:
	from tests import helpers
except ImportError:  # direct invocation from the tests directory
	import helpers

helpers.setup_environment()

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
VIEW = os.path.join(SRC, "DP_View.py")

STREAMED, TRANSCODED, DIRECT_LOCAL = "0", "1", "2"


def _printl(*args, **kwargs):
	pass


def _translate(text):
	return text


def literalOf(node):
	if hasattr(ast, "Constant") and isinstance(node, ast.Constant):
		return node.value
	if hasattr(ast, "Str") and isinstance(node, ast.Str):
		return node.s
	return None


def loadView():
	"""(class-level default of playbackMode, {name: function}) from the source."""
	handle = io.open(VIEW, "rb")
	try:
		tree = ast.parse(handle.read(), filename=VIEW)
	finally:
		handle.close()

	found = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "DP_View"]
	assert found, "class DP_View not found"
	cls = found[0]

	classDefault = []
	methods = {}
	for node in cls.body:
		if isinstance(node, ast.Assign) and len(node.targets) == 1 \
				and getattr(node.targets[0], "id", None) == "playbackMode":
			classDefault.append(literalOf(node.value))
		if isinstance(node, ast.FunctionDef) and node.name in ("initPlaybackMode", "togglePlaybackMode"):
			module = ast.Module(body=[node])
			module.type_ignores = []
			namespace = {"printl": _printl, "_": _translate}
			exec(compile(module, VIEW, "exec"), namespace)
			methods[node.name] = namespace[node.name]

	assert len(classDefault) == 1, "expected one class-level playbackMode, found %r" % (classDefault,)
	assert sorted(methods) == ["initPlaybackMode", "togglePlaybackMode"], sorted(methods)
	return classDefault[0], methods


CLASS_DEFAULT, VIEW_METHODS = loadView()


class _Value(object):
	def __init__(self, value):
		self.value = value


class _ServerConfig(object):
	def __init__(self, playbackType):
		self.playbackType = _Value(playbackType)


class _Label(object):
	def __init__(self):
		self.text = None

	def setText(self, text):
		self.text = text


class _View(object):
	"""Stand-in for the screen: only what the two methods touch."""

	playbackMode = CLASS_DEFAULT

	def __init__(self, configured):
		self.serverConfig = _ServerConfig(configured)
		self.widgets = {"btn_blueText": _Label()}

	def __getitem__(self, name):
		return self.widgets[name]

	def initPlaybackMode(self):
		return VIEW_METHODS["initPlaybackMode"](self)

	def togglePlaybackMode(self):
		return VIEW_METHODS["togglePlaybackMode"](self)

	def modeForThePlayer(self):
		# DP_Player.playMedia(): plex.setPlaybackType(str(self.playbackMode))
		return str(self.playbackMode)


class TestTheViewHandsOverARealMode(unittest.TestCase):
	def test_the_class_default_is_still_the_placeholder(self):
		# if this changes, the tests below stop proving anything about a
		# view that never called initPlaybackMode()
		self.assertEqual(CLASS_DEFAULT, "default")

	def test_a_fresh_view_hands_over_the_configured_mode(self):
		for configured in (STREAMED, TRANSCODED, DIRECT_LOCAL):
			view = _View(configured)
			view.initPlaybackMode()
			self.assertEqual(
				view.modeForThePlayer(), configured,
				"a view configured as %s tells the player %r" % (configured, view.modeForThePlayer()))

	def test_the_blue_button_still_walks_the_three_modes(self):
		view = _View(TRANSCODED)
		view.initPlaybackMode()

		seen = []
		for _ in range(3):
			view.togglePlaybackMode()
			seen.append((view.modeForThePlayer(), view["btn_blueText"].text))

		self.assertEqual(seen, [
			(DIRECT_LOCAL, "playback mode 'Direct Local'"),
			(STREAMED, "playback mode 'Streamed'"),
			(TRANSCODED, "playback mode 'Transcoded'"),
		])


class TestTheLibraryReadsThePlaceholderAsTheConfiguredMode(unittest.TestCase):
	def modeOf(self, plex):
		return (plex.g_stream, plex.g_transcode)

	EXPECTED = {
		STREAMED: ("1", "false"),
		TRANSCODED: ("1", "true"),
		DIRECT_LOCAL: ("0", "false"),
	}

	def test_a_new_library_starts_in_the_configured_mode(self):
		for configured in (STREAMED, TRANSCODED, DIRECT_LOCAL):
			plex = helpers.make_plex_instance(playbackType=configured)
			self.assertEqual(self.modeOf(plex), self.EXPECTED[configured])

	def test_the_placeholder_brings_the_configured_mode_back(self):
		# every pair (configured, left behind by the previous title)
		for configured in (STREAMED, TRANSCODED, DIRECT_LOCAL):
			for leftBehind in (STREAMED, TRANSCODED, DIRECT_LOCAL):
				if leftBehind == configured:
					continue
				plex = helpers.make_plex_instance(playbackType=configured)
				plex.setPlaybackType(leftBehind)
				self.assertEqual(self.modeOf(plex), self.EXPECTED[leftBehind])

				plex.setPlaybackType("default")

				self.assertEqual(
					self.modeOf(plex), self.EXPECTED[configured],
					"configured %s, previous title played as %s: 'default' left %r"
					% (configured, leftBehind, self.modeOf(plex)))

	def test_a_server_set_to_transcoded_never_drops_to_streamed(self):
		plex = helpers.make_plex_instance(playbackType=TRANSCODED)
		plex.setPlaybackType(STREAMED)

		for notAMode in ("default", "", "None", "7"):
			plex.setPlaybackType(notAMode)
			self.assertEqual(plex.g_transcode, "true", "%r left the server streaming" % (notAMode,))
			plex.setPlaybackType(STREAMED)  # leave something behind for the next one

	def test_a_real_mode_is_still_obeyed(self):
		plex = helpers.make_plex_instance(playbackType=TRANSCODED)
		for mode in (STREAMED, DIRECT_LOCAL, TRANSCODED):
			plex.setPlaybackType(mode)
			self.assertEqual(self.modeOf(plex), self.EXPECTED[mode])

	def test_a_broken_configured_value_does_not_loop(self):
		plex = helpers.make_plex_instance(playbackType=TRANSCODED)
		plex.serverConfig_playbackType = "9"  # cannot happen through the settings screen

		plex.setPlaybackType("default")  # must return, and change nothing

		self.assertEqual(self.modeOf(plex), self.EXPECTED[TRANSCODED])


if __name__ == "__main__":
	unittest.main()
