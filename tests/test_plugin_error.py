# -*- coding: utf-8 -*-
"""What the player tells the user when the 4097 service reports an error.

Written by the DreamFin fork (8f8afd4), where it was found, and ported as it is:
the handlers are shared code.

Two Zgemma H8.2H with OpenATV 8.0.1 images of December 2026 answered every
playback with "Your Box can't decode this video stream! GStreamer plugin H.265
(Main Profile) decoder not available!". The boxes decode H.265; their images
no longer ship GStreamer's video sink (gstreamer1.0-plugin-dvbmediasink), so
nothing took the video, GStreamer reported a missing plugin for the video's
format, and the player passed that on - sending everyone to look at the codec.

DP_Player cannot be imported offline (it pulls half of enigma2's Screens), so
these tests compile its real handlers out of the source and run them on a
stand-in for the screen, with the real check of __common__ looking at a box
built in a temp directory. They check what the user reads. The stand-in printl
keeps the warnings, because the handlers catch Exception: a test must not pass
because the code under test blew up quietly.
"""
from __future__ import absolute_import

import ast
import os
import shutil
import sys
import tempfile
import unittest

try:
	from tests import helpers
except ImportError:  # direct invocation from the tests directory
	import helpers

helpers.setup_environment()

from src.__common__ import isMissingVideoSinkError  # noqa: E402

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
PLAYER = os.path.join(SRC, "DP_Player.py")

HANDLERS = ("__evPluginError", "__evEOF", "notifyPluginError")
PACKAGE = "gstreamer1.0-plugin-dvbmediasink"
# what GStreamer says when nothing takes the video, as servicemp3 words it
NO_H265_PLUGIN = "GStreamer plugin H.265 (Main Profile) decoder not available!\n"
S_USER = 0x10000


def _compile_handlers(namespace):
	"""The handlers of DP_Player as plain functions, compiled from the source
	against the stand-in globals in namespace, and the class attributes the
	real class sets to a literal - a handler that reads one the class does not
	have must fail here as it would on the box."""
	with open(PLAYER, "rb") as handle:
		tree = ast.parse(handle.read(), filename=PLAYER)
	classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "DP_Player"]
	if not classes:
		raise AssertionError("class DP_Player not found in DP_Player.py")
	found, attributes = {}, {}
	for node in classes[0].body:
		if isinstance(node, ast.FunctionDef) and node.name in HANDLERS:
			if sys.version_info >= (3, 8):
				module = ast.Module(body=[node], type_ignores=[])
			else:
				module = ast.Module(body=[node])
			scope = dict(namespace)
			exec(compile(module, PLAYER, "exec"), scope)
			found[node.name] = scope[node.name]
		elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
			try:
				attributes[node.targets[0].id] = ast.literal_eval(node.value)
			except ValueError:
				pass
	missing = [name for name in HANDLERS if name not in found]
	if missing:
		raise AssertionError("DP_Player has no %s" % ", ".join(missing))
	return found, attributes


class _MessageBox(object):
	TYPE_INFO = "info"


class _Info(object):

	def __init__(self, error):
		self.error = error

	def getInfoString(self, what):
		if what != S_USER + 12:
			raise AssertionError("the service's error is its info string sUser + 12")
		return self.error


class _Service(object):

	def __init__(self, error):
		self.error = error

	def info(self):
		return _Info(self.error)


class _PluginErrorTest(unittest.TestCase):
	"""A box in a temp directory, and the player's handlers on top of it."""

	PLUGINS = ("libgstplayback.so", "libgsthls.so", "libgstmpegtsdemux.so", "libgstfaad.so")

	def setUp(self):
		self.root = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.root)
		os.makedirs(self.root + "/usr/lib/gstreamer-1.0")
		for name in self.PLUGINS:
			open(self.root + "/usr/lib/gstreamer-1.0/" + name, "wb").close()
		self.shown = []  # (text, timeout) of every message box queued
		self.swallowed = []  # warnings from the handlers' "except Exception"
		test = self

		class _Notifications(object):

			@staticmethod
			def AddNotification(screen, text, type=None, timeout=None):
				test.assertIs(screen, _MessageBox)
				test.assertEqual(type, _MessageBox.TYPE_INFO)
				test.shown.append((text, timeout))

		def _printl(string, parent=None, dmode="U", *args, **kwargs):
			if dmode in ("W", "E") and str(string).startswith("exception"):
				test.swallowed.append(str(string))

		class _ServiceInformation(object):
			sUser = S_USER

		handlers, attributes = _compile_handlers({
			"Notifications": _Notifications,
			"MessageBox": _MessageBox,
			"iServiceInformation": _ServiceInformation,
			"printl": _printl,
			"_": lambda text: text,
			"isMissingVideoSinkError": lambda message: isMissingVideoSinkError(message, self.root),
		})
		self.handlers = handlers
		self.player = type("_Player", (object,), dict(attributes, notifyPluginError=handlers["notifyPluginError"]))()

	def the_service_reports(self, error):
		service = _Service(error)

		class _Nav(object):

			def getCurrentService(self):
				return service

		class _Session(object):
			nav = _Nav()

		self.player.session = _Session()

	def plugin_error(self):
		self.handlers["__evPluginError"](self.player)
		self.assertEqual(self.swallowed, [], "the handler swallowed an exception")

	def end_of_file(self):
		self.handlers["__evEOF"](self.player)
		self.assertEqual(self.swallowed, [], "the handler swallowed an exception")

	def the_one_message(self):
		self.assertEqual(len(self.shown), 1, "expected one message box, got %r" % (self.shown,))
		return self.shown[0]


class TestOnABoxWithoutAVideoSink(_PluginErrorTest):
	"""The two H8.2H: GStreamer is there, its video sink is not."""

	def test_the_message_names_the_missing_package(self):
		self.the_service_reports(NO_H265_PLUGIN)

		self.plugin_error()

		text, timeout = self.the_one_message()
		self.assertIn(PACKAGE, text)

	def test_the_message_does_not_blame_the_codec(self):
		self.the_service_reports(NO_H265_PLUGIN)

		self.plugin_error()

		text, timeout = self.the_one_message()
		self.assertNotIn("H.265", text)
		self.assertNotIn("decode", text)

	def test_the_message_stays_long_enough_to_take_the_name_down(self):
		self.the_service_reports(NO_H265_PLUGIN)

		self.plugin_error()

		text, timeout = self.the_one_message()
		self.assertGreaterEqual(timeout, 30)

	def test_the_end_of_the_stream_says_the_same(self):
		"""The service keeps its error until the end, and the player shows it
		there once more."""
		self.the_service_reports(NO_H265_PLUGIN)

		self.end_of_file()

		text, timeout = self.the_one_message()
		self.assertIn(PACKAGE, text)
		self.assertNotIn("H.265", text)

	def test_the_message_comes_once_however_often_the_service_raises_it(self):
		"""servicemp3 raises its error again after every seek - the resume is
		one - and keeps it until the end of the stream."""
		self.the_service_reports(NO_H265_PLUGIN)

		self.plugin_error()
		self.plugin_error()  # after the resume seek
		self.end_of_file()

		text, timeout = self.the_one_message()
		self.assertIn(PACKAGE, text)

	def test_another_error_is_passed_on_as_it_is(self):
		self.the_service_reports("failed to create GStreamer pipeline!\n")

		self.plugin_error()

		text, timeout = self.the_one_message()
		self.assertIn("failed to create GStreamer pipeline!", text)
		self.assertNotIn(PACKAGE, text)


class TestOnABoxWithItsVideoSink(_PluginErrorTest):
	"""Every other box: a missing plugin report means what it says."""

	PLUGINS = _PluginErrorTest.PLUGINS + ("libgstdvbaudiosink.so", "libgstdvbvideosink.so")

	def test_a_missing_decoder_is_passed_on_as_it_is(self):
		self.the_service_reports(NO_H265_PLUGIN)

		self.plugin_error()

		text, timeout = self.the_one_message()
		self.assertIn("GStreamer plugin H.265 (Main Profile) decoder not available!", text)
		self.assertNotIn(PACKAGE, text)
		self.assertEqual(timeout, 10)

	def test_the_end_of_the_stream_passes_it_on_too(self):
		self.the_service_reports(NO_H265_PLUGIN)

		self.end_of_file()

		text, timeout = self.the_one_message()
		self.assertIn("GStreamer plugin H.265 (Main Profile) decoder not available!", text)
		self.assertNotIn(PACKAGE, text)

	def test_a_missing_decoder_is_passed_on_every_time_as_before(self):
		"""Only the hint about the package is held back: what the player did
		with every other error stays as it was."""
		self.the_service_reports(NO_H265_PLUGIN)

		self.plugin_error()
		self.plugin_error()

		self.assertEqual(len(self.shown), 2)

	def test_a_stream_that_ends_without_an_error_says_nothing(self):
		self.the_service_reports("")

		self.end_of_file()

		self.assertEqual(self.shown, [])


if __name__ == "__main__":
	unittest.main()
