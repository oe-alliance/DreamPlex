# -*- coding: utf-8 -*-
"""The settings of a server that ask for a pin stay closed without it.

"Use Settings Protection" asks for the pin over a screen whose list is still
empty. EXIT on that question left the screen open, and left or right, which
rebuild the list, then brought up every setting, to be read, changed and saved:
the plex.tv token and the protection itself among them. OK with nothing typed
ended in an exception instead. Both seen on a receiver (OpenATV 7.6.0,
2026-12-17).

What the images hand over is read from their own InputBox (6.4, 7.2 and 7.6):
None on EXIT, the text as it is on OK.

The screen cannot be opened offline, so these tests compile its real methods
out of the source and run them on a small stand-in, with the keys of the
remote reaching it only while it is open.
"""
from __future__ import absolute_import

import ast
import os
import unittest

try:
	from tests import helpers
except ImportError:  # direct invocation from the tests directory
	import helpers

SERVER = os.path.join(helpers.REPO_ROOT, "src", "DP_Server.py")


class _ConfigListScreen(object):
	"""What the image does with a key on a list without rows: nothing."""

	def keyLeft(self):
		pass

	keyRight = keyLeft


class _MessageBox(object):
	TYPE_INFO = 1


class _Input(object):
	PIN = 1


class _Session(object):

	def __init__(self):
		self.pin_callback, self.messages = None, []

	def openWithCallback(self, callback, screen, **kwargs):
		assert screen == "InputBox"
		self.pin_callback = callback

	def open(self, screen, text, *args):
		self.messages.append(text)


def _open_settings(protected=True, pin=1234):
	"""The settings screen of a server, as it is once it is on the screen."""
	with open(SERVER, "rb") as handle:
		tree = ast.parse(handle.read(), filename=SERVER)
	cls = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "DPS_ServerConfig"][0]
	names = ("checkForPinUsage", "askForPin", "keyLeft", "keyRight")
	module = ast.parse("")
	module.body = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in names]
	assert len(module.body) == len(names), "a method was renamed or is gone"
	scope = {"printl": lambda *args, **kwargs: None, "_": lambda text: text, "ConfigListScreen": _ConfigListScreen,
		"InputBox": "InputBox", "MessageBox": _MessageBox, "Input": _Input}
	exec(compile(module, SERVER, "exec"), scope)

	class _Screen(_ConfigListScreen):
		authenticated = False
		is_open = True
		settings_shown = False

		def createSetup(self):
			self.settings_shown = True

		def close(self):
			self.is_open = False

		def press(self, key):
			if self.is_open:
				getattr(self, key)()

	for name in names:
		setattr(_Screen, name, scope[name])

	screen = _Screen()
	screen.session = _Session()
	screen.current = helpers.make_server_config(protectSettings=protected, settingsPin=pin)
	screen.checkForPinUsage()
	return screen


class TestWithoutThePin(unittest.TestCase):

	def refused(self, answer):
		screen = _open_settings()
		self.assertFalse(screen.settings_shown)
		screen.session.pin_callback(answer)
		for key in ("keyLeft", "keyRight"):
			screen.press(key)
		self.assertFalse(screen.settings_shown, "the settings are on the screen")
		self.assertFalse(screen.is_open, "the screen stays open without the pin")
		self.assertFalse(screen.authenticated)
		return screen.session.messages

	def test_exit_leaves_and_says_nothing(self):
		self.assertEqual(self.refused(None), [])

	def test_a_wrong_pin_says_so(self):
		self.assertEqual(len(self.refused("4321")), 1)

	def test_nothing_typed_or_letters_are_a_wrong_pin(self):
		for answer in ("", " ", "abcd", "12a4"):
			self.assertEqual(len(self.refused(answer)), 1, repr(answer))


class TestWithThePin(unittest.TestCase):

	def test_the_right_one_shows_the_settings(self):
		# a pin is kept as a number, so one that begins with 0 loses it
		for pin, answer in ((1234, "1234"), (12, "0012"), (0, "0000")):
			screen = _open_settings(pin=pin)
			screen.session.pin_callback(answer)
			self.assertTrue(screen.settings_shown and screen.is_open and screen.authenticated, answer)
			self.assertEqual(screen.session.messages, [])

	def test_a_server_without_protection_does_not_ask(self):
		screen = _open_settings(protected=False)
		self.assertIsNone(screen.session.pin_callback)
		self.assertTrue(screen.settings_shown and screen.is_open)


if __name__ == "__main__":
	unittest.main()
