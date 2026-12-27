# -*- coding: utf-8 -*-
"""A server set to open by itself does so when the plugin opens, and only then.

Seen on a receiver by the DreamFin fork, which shares this menu (2026-12-15):
with a server whose "autostart" is on, going into System and back out with
EXIT armed the automatic entry again. The next OK on the main menu then
opened that server, whatever the cursor was on - System, About, another
server. The code here was the same, and so was what a receiver did with this
plugin (OpenATV 7.6.0, 2026-12-16).

DP_MainMenu cannot be imported offline (it pulls half of enigma2's Screens),
so these tests compile the real methods out of the source and run them on a
small stand-in for the screen, driven the way the remote drives it. They
check what the user would get - which entry an OK opens - and not how the
fix is written.
"""
from __future__ import absolute_import

import ast
import os
import sys
import unittest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
MAIN_MENU = os.path.join(SRC, "DP_MainMenu.py")

MENU_SERVER, MENU_MAIN, MENU_SYSTEM = 1, 2, 7

SWALLOWED = []  # warnings and errors the code under test logged


def _printl(string, parent=None, dmode="U", *args, **kwargs):
	if dmode in ("W", "E"):
		SWALLOWED.append(str(string))


class _Value(object):
	def __init__(self, value):
		self.value = value


class _ServerConfig(object):
	def __init__(self, name, autostart, state=True):
		self.name = _Value(name)
		self.autostart = _Value(autostart)
		self.state = _Value(state)


class _Entries(list):
	pass


class _Config(object):
	class plugins(object):
		class dreamplex(object):
			Entries = _Entries()


class _Plugin(object):
	MENU_SERVER = MENU_SERVER
	MENU_MAIN = MENU_MAIN
	MENU_SYSTEM = MENU_SYSTEM


class _Menu(object):
	"""The listbox of the main menu: a list and a cursor."""
	def __init__(self):
		self.list = []
		self.index = 0

	def setList(self, entries):
		self.list = list(entries)
		if self.index >= len(self.list):
			self.index = max(0, len(self.list) - 1)

	def getCurrent(self):
		return self.list[self.index] if self.list else None

	def top(self):
		self.index = 0

	def setIndex(self, index):
		self.index = index

	def moveTo(self, label):
		for index, entry in enumerate(self.list):
			if entry[0] == label:
				self.index = index
				return
		raise AssertionError("%r is not on screen: %r" % (label, [entry[0] for entry in self.list]))


class _Session(object):
	def __init__(self):
		self.opened = []

	def open(self, screen, *args, **kwargs):
		self.opened.append(screen)


class _Backend(object):
	def __init__(self, session, serverConfig):
		self.serverConfig = serverConfig


class _Singleton(object):
	def getPlexInstance(self, instance=None):
		return instance


def _class_node(path, name):
	with open(path, "rb") as handle:
		tree = ast.parse(handle.read(), filename=path)
	for node in tree.body:
		if isinstance(node, ast.ClassDef) and node.name == name:
			return node
	raise AssertionError("class %s not found in %s" % (name, os.path.basename(path)))


def _compile_methods(path, cls, namespace):
	methods = {}
	for node in cls.body:
		if not isinstance(node, ast.FunctionDef):
			continue
		if sys.version_info >= (3, 8):
			module = ast.Module(body=[node], type_ignores=[])
		else:
			module = ast.Module(body=[node])
		scope = dict(namespace)
		exec(compile(module, path, "exec"), scope)
		methods[node.name] = scope[node.name]
	return methods


NAMESPACE = {
	"printl": _printl,
	"_": lambda text: text,
	"config": _Config,
	"Plugin": _Plugin,
	"Singleton": _Singleton,
	"PlexLibrary": _Backend,
	"DPS_Settings": "DPS_Settings",
	"DPS_Server": "DPS_Server",
	"DPS_SystemCheck": "DPS_SystemCheck",
	"DPS_About": "DPS_About",
	"DPS_Syncer": "DPS_Syncer",
}

# the methods of the real screen the remote reaches here; the rest of the
# screen (skin, mini TV, the server check and its Wake On Lan) is stood in for
REAL = ("okbuttonClick", "cancel", "getServerList", "getSettingsMenu", "checkSelectionOverride", "refreshMenu")


def _make_menu(servers, allowOverride=True):
	"""The main menu as it stands once the plugin is open."""
	_Config.plugins.dreamplex.Entries = _Entries(servers)
	methods = _compile_methods(MAIN_MENU, _class_node(MAIN_MENU, "DPS_MainMenu"), NAMESPACE)

	attributes = dict((name, methods[name]) for name in REAL)
	entered = []
	left = []

	def checkServerState(self):
		entered.append(self.g_serverConfig.name.value)

	def setTitle(self, title):
		self.title = title

	def getitem(self, key):
		return self.widgets[key]

	def exit(self):
		left.append(True)

	attributes.update(checkServerState=checkServerState, setTitle=setTitle, __getitem__=getitem, exit=exit)
	screen = type("MainMenuStandIn", (object,), attributes)()
	screen.widgets = {"menu": _Menu()}
	screen.session = _Session()
	screen.entered = entered
	screen.left = left
	screen.g_horizontal_menu = False
	screen.selectionOverride = None
	screen.selectedEntry = None
	screen.nextExitIsQuit = True
	screen.wolTimer = None
	screen.allowOverride = allowOverride

	# what finishLayout does with the list, and the onShown that follows it
	screen.getServerList(screen.allowOverride)
	screen["menu"].setList(screen.mainMenuList)
	screen.menu_main_list = screen["menu"].list
	screen.checkSelectionOverride()
	return screen


class MainMenuTestCase(unittest.TestCase):
	def setUp(self):
		del SWALLOWED[:]

	def tearDown(self):
		self.assertEqual(SWALLOWED, [], "the code under test logged a warning or an error")


class TestOpeningThePlugin(MainMenuTestCase):
	def test_a_server_set_to_open_by_itself_is_entered(self):
		screen = _make_menu([_ServerConfig("Home", False), _ServerConfig("Cabin", True)])
		self.assertEqual(screen.entered, ["Cabin"])

	def test_once_and_not_again_when_the_menu_shows_up_later(self):
		screen = _make_menu([_ServerConfig("Cabin", True)])
		# back from the server: the menu is shown again
		screen.checkSelectionOverride()
		self.assertEqual(screen.entered, ["Cabin"])

	def test_no_server_is_entered_when_none_asks_for_it(self):
		screen = _make_menu([_ServerConfig("Home", False), _ServerConfig("Cabin", False)])
		self.assertEqual(screen.entered, [])

	def test_a_server_switched_off_is_not_entered(self):
		screen = _make_menu([_ServerConfig("Cabin", True, state=False)])
		self.assertEqual(screen.entered, [])
		self.assertEqual([entry[0] for entry in screen["menu"].list], ["System", "LiveTv", "About"])

	def test_a_menu_opened_without_the_automatic_entry_enters_nothing(self):
		screen = _make_menu([_ServerConfig("Cabin", True)], allowOverride=False)
		self.assertEqual(screen.entered, [])


class TestBackFromTheSystemMenu(MainMenuTestCase):
	def _into_system_and_out(self, screen):
		screen["menu"].moveTo("System")
		screen.okbuttonClick()
		self.assertEqual([entry[0] for entry in screen["menu"].list], ["Settings", "Server", "Systemcheck", "Backdrops"])
		screen.cancel()
		self.assertEqual(screen.left, [], "EXIT in the System menu closed the plugin")
		self.assertEqual([entry[0] for entry in screen["menu"].list], ["Home", "Cabin", "System", "LiveTv", "About"])

	def _menu(self):
		screen = _make_menu([_ServerConfig("Home", False), _ServerConfig("Cabin", True)])
		del screen.entered[:]  # the entry at opening, and the user came back out
		return screen

	def test_ok_opens_what_the_cursor_is_on(self):
		screen = self._menu()
		self._into_system_and_out(screen)
		screen["menu"].moveTo("About")
		screen.okbuttonClick()
		self.assertEqual(screen.entered, [], "OK on About opened a server")
		self.assertEqual(screen.session.opened, ["DPS_About"])

	def test_ok_on_another_server_opens_that_one(self):
		screen = self._menu()
		self._into_system_and_out(screen)
		screen["menu"].moveTo("Home")
		screen.okbuttonClick()
		self.assertEqual(screen.entered, ["Home"])

	def test_ok_on_system_opens_the_system_menu_again(self):
		screen = self._menu()
		self._into_system_and_out(screen)
		screen["menu"].moveTo("System")
		screen.okbuttonClick()
		self.assertEqual(screen.entered, [])
		self.assertEqual([entry[0] for entry in screen["menu"].list], ["Settings", "Server", "Systemcheck", "Backdrops"])

	def test_the_menu_showing_up_again_enters_no_server(self):
		# a screen opened from the main menu closes: onShown fires again
		screen = self._menu()
		self._into_system_and_out(screen)
		screen.checkSelectionOverride()
		self.assertEqual(screen.entered, [])

	def test_the_next_exit_closes_the_plugin(self):
		screen = self._menu()
		self._into_system_and_out(screen)
		screen.cancel()
		self.assertEqual(screen.left, [True])
		self.assertEqual(screen.entered, [])


if __name__ == "__main__":
	unittest.main()
