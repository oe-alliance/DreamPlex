# -*- coding: utf-8 -*-
"""The rows of a server's settings screen follow its values, whatever the key.

Some rows are there only for one value of another: the MAC address of Wake on
Lan, the name of a server reached by DNS, the quality of a transcoded playback.
Left and right rebuilt the list; OK did not. Seen on a receiver by the DreamFin
fork, which shares this screen (OpenATV 7.6.0, 2026-12-17): OK on "Use Wake on
Lan" flipped the value and left the rows of the old one, until left or right
was pressed. The code here was the same, and so was what a receiver did with
this plugin (7.6.0, the same day).

What the images do on OK, as that fork read it in their ConfigList: in 7.6.0 a
yes/no is flipped and a choice is picked from a menu, and the one thing called
is the on_change given to ConfigListScreen (7.2 and 8.0.1 have the same
methods; they were not read further). 6.4 does nothing with OK on either.

The screen cannot be opened offline, so these tests compile its real methods
out of the source and run them on a small stand-in.
"""
from __future__ import absolute_import

import ast
import os
import unittest

try:
	from tests import helpers
except ImportError:  # direct invocation from the tests directory
	import helpers

helpers.setup_environment()

from Components.config import ConfigBoolean, ConfigSelection

SERVER = os.path.join(helpers.REPO_ROOT, "src", "DP_Server.py")


def _server_config_class():
	with open(SERVER, "rb") as handle:
		tree = ast.parse(handle.read(), filename=SERVER)
	found = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "DPS_ServerConfig"]
	assert len(found) == 1
	return found[0]


def _real(*names):
	"""The real methods of DPS_ServerConfig, without its enigma2 base classes."""
	module = ast.parse("")
	module.body = [node for node in _server_config_class().body if isinstance(node, ast.FunctionDef) and node.name in names]
	assert len(module.body) == len(names), "a method was renamed or is gone: %r" % (names,)
	scope = {"printl": lambda *args, **kwargs: None, "_": lambda text: text, "config": helpers.get_config(),
		"getConfigListEntry": lambda *row: row, "ConfigBoolean": ConfigBoolean, "ConfigSelection": ConfigSelection}
	exec(compile(module, SERVER, "exec"), scope)
	return scope


class _List(object):
	"""The widget: a list, a cursor, and how often it was filled."""

	def __init__(self):
		self.list, self.index, self.filled = [], 0, 0
		self.l = self

	def setList(self, rows):
		self.filled += 1

	def getCurrent(self):
		return self.list[self.index] if self.list else None


def _screen(**settings):
	names = ("createSetup", "addIpSettings", "addMyPlexSettings", "settingChanged")
	scope = _real(*names)

	class _Screen(object):
		setKeyNames = lambda self: None
		__getitem__ = lambda self, key: self.widgets[key]

		def rows(self):
			return [row[1] for row in self["config"].list]

		def press_ok(self, setting, value):
			"""OK as the images do it: the value changes, then on_change."""
			self["config"].index = self.rows().index(setting)
			setting.value = value
			self.settingChanged()

	for name in names:
		setattr(_Screen, name, scope[name])

	screen = _Screen()
	screen.widgets = {"config": _List()}
	screen.current = helpers.make_server_config(**settings)
	return screen


class TestOkRebuildsTheList(unittest.TestCase):

	def setUp(self):
		self.screen = _screen(wol=False)
		self.screen.createSetup()
		self.current = self.screen.current

	def test_the_image_is_given_the_method_to_call(self):
		init = [node for node in _server_config_class().body if isinstance(node, ast.FunctionDef) and node.name == "__init__"][0]
		calls = [node for node in ast.walk(init) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
			and node.func.attr == "__init__" and getattr(node.func.value, "id", "") == "ConfigListScreen"]
		self.assertEqual(len(calls), 1)
		given = dict((keyword.arg, keyword.value) for keyword in calls[0].keywords)
		self.assertEqual(getattr(given.get("on_change"), "attr", None), "settingChanged")
		self.assertEqual(given["on_change"].value.id, "self")

	def test_wake_on_lan(self):
		rows = (self.current.wol_mac, self.current.wol_delay)
		for row in rows:
			self.assertNotIn(row, self.screen.rows())
		self.screen.press_ok(self.current.wol, True)
		for row in rows:
			self.assertIn(row, self.screen.rows())
		self.screen.press_ok(self.current.wol, False)
		for row in rows:
			self.assertNotIn(row, self.screen.rows())

	def test_a_connection_type_picked_from_the_menu_of_ok(self):
		self.assertIn(self.current.ip, self.screen.rows())
		self.screen.press_ok(self.current.connectionType, "1")
		self.assertIn(self.current.dns, self.screen.rows())
		self.assertNotIn(self.current.ip, self.screen.rows())
		self.screen.press_ok(self.current.connectionType, "2")
		self.assertIn(self.current.myplexToken, self.screen.rows())
		self.assertNotIn(self.current.dns, self.screen.rows())

	def test_a_playback_type_picked_from_the_menu_of_ok(self):
		self.screen.press_ok(self.current.playbackType, "1")
		self.assertIn(self.current.transcodeVideoCodec, self.screen.rows())
		self.screen.press_ok(self.current.playbackType, "2")
		self.assertNotIn(self.current.transcodeVideoCodec, self.screen.rows())
		self.assertIn(self.current.useForcedSubtitles, self.screen.rows())


class TestItLeavesTheListAlone(unittest.TestCase):

	def test_when_a_text_or_a_number_changes(self):
		screen = _screen(connectionType="1", localAuth=True)
		screen.createSetup()
		current, filled = screen.current, screen["config"].filled
		for setting, value in ((current.name, "a"), (current.dns, "b"), (current.port, 32401), (current.myplexPassword, "c")):
			screen.press_ok(setting, value)
		self.assertEqual(screen["config"].filled, filled)

	def test_while_the_pin_has_not_been_given(self):
		"""The list is empty until then, and OK must not be what fills it."""
		screen = _screen(protectSettings=True)
		screen.settingChanged()
		self.assertEqual((screen.rows(), screen["config"].filled), ([], 0))


if __name__ == "__main__":
	unittest.main()
