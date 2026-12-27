# -*- coding: utf-8 -*-
"""A server whose section list cannot be had gets a message, not a crash.

getAllSections() gave ([], {}) when there was nothing to list: the pair the
view loaders give, which is not what its callers take. A pair counts as true,
so the server menu put it on the screen as if it were a list of two rows, the
first of them an empty list. The images from 7.2 on rebuild it as rows, and the
listbox reads the first field of a row without asking whether there is one.
Seen on an SF8008 on 2026-12-17: entering a server that answers 401 took the
whole of enigma2 down on OpenATV 7.6.0, and so did a plex.tv that does not
answer on 7.6.0 and 8.0.1. 6.4 hands the pair over as it is, and the screen
stayed empty, without a word.

Behind the message the menu is empty, and the remote still works on it: the
keys are pressed here too, on both kinds of menu. The sync asks for the same
list, and must not call a server it could not read a job well done.
"""
from __future__ import absolute_import

import unittest

try:
	from tests import helpers
	from tests.plexmock import MockPMS
except ImportError:  # direct invocation from the tests directory
	import helpers
	from plexmock import MockPMS

helpers.setup_environment()

import src.DP_ServerMenu as server_menu
from src.__init__ import _
from src.DP_Syncer import BackgroundMediaSyncer, THREAD_FINISHED

NO_DATA = _("No data in this section!")
SECTIONS = "/library/sections"


class _List(server_menu.DPS_List):
	"""The list source of the images, as far as the menu uses it, with the
	rows a listbox can take."""

	def __init__(self):
		self.list, self.index = [], 0

	def setList(self, rows):
		assert isinstance(rows, list), "not a list: %r" % (rows,)
		for row in rows:
			assert isinstance(row, tuple) and row, "not a row: %r" % (row,)
		self.list, self.index = rows, 0

	def count(self):
		return len(self.list)

	def getIndex(self):
		return self.index

	def setIndex(self, index):
		self.index = max(0, min(index, len(self.list) - 1))

	def top(self):
		self.setIndex(0)

	def getCurrent(self):
		return self.list[self.index] if self.list else None

	def pageUp(self):
		self.setIndex(self.index - 10)

	def pageDown(self):
		self.setIndex(self.index + 10)


class _Widget(object):
	"""Any of the labels and pictures around the list."""
	text = ""

	def setText(self, text):
		self.text = text

	def show(self, *args):
		pass

	hide = setForegroundColorNum = setPixmapNum = show


class _Session(object):

	def __init__(self):
		self.messages = []

	def open(self, screen, *args):
		assert screen is server_menu.MessageBox, screen
		self.messages.append(args[0])


class _Menu(server_menu.DPS_ServerMenu):
	"""The real server menu, without the __init__ of the image's screen."""

	def __init__(self, plex, horizontal):
		self.widgets, self.session, self.closed = {"menu": _List()}, _Session(), False
		self.plexInstance = plex
		self.g_horizontal_menu = horizontal
		if horizontal:
			self.setHorMenuElements(depth=2)
			self.translateNames()
		self.getInitialData()

	def __contains__(self, name):
		return name in self.widgets

	def __getitem__(self, name):
		return self.widgets.setdefault(name, _Widget())

	def __setitem__(self, name, widget):
		self.widgets[name] = _Widget()

	def startBusy(self):
		pass

	stopBusy = startBusy

	def close(self, *args):
		self.closed = True

	def press(self, *keys):
		for key in keys:
			assert not self.closed, "%s on a closed screen" % key
			{"ok": self.okbuttonClick, "exit": self.cancel}.get(key, getattr(self, key, None))()

	def letter(self, letter):
		self.onNumberKeyLastChar = letter
		self.filter()

	@property
	def rows(self):
		return [row[0] for row in self["menu"].list]


def _run_at_once(work, onDone):
	"""runInThread() without the thread. Only what fails in work() is handed
	over as an error: what fails on the screen fails the test."""
	try:
		result, error = work(), None
	except Exception as e:
		result, error = None, e
	onDone(result, error)


class _Case(unittest.TestCase):

	def setUp(self):
		self.mock = MockPMS().start()
		self.addCleanup(self.mock.stop)
		self.addCleanup(setattr, server_menu, "runInThread", server_menu.runInThread)
		server_menu.runInThread = _run_at_once

	def plex(self, **kwargs):
		return helpers.make_plex_instance(self.mock, **kwargs)

	def plex_tv(self, token="token", tree=False):
		"""A server of plex.tv, which answers with this tree or not at all."""
		plex = self.plex()
		plex.serverConfig_connectionType, plex.serverConfig_myplexToken = "2", token
		plex.getXmlTreeFromPlex = lambda *args, **kwargs: tree
		return plex

	def summarize(self, name):
		option = getattr(helpers.get_config().plugins.dreamplex, name)
		self.addCleanup(setattr, option, "value", option.value)
		option.value = True


class TestTheList(_Case):

	def failed(self, plex):
		self.assertEqual(plex.getAllSections(), [])
		return plex.getLastErrorMessage()

	def test_an_error_of_the_server(self):
		for status in (401, 500):
			self.mock.add_error(SECTIONS, status)
			self.assertIn("HTTP response error: %d" % status, self.failed(self.plex()))

	def test_a_server_without_sections_or_with_an_answer_that_is_not_one(self):
		self.mock.add_xml(SECTIONS, '<MediaContainer size="0"/>')
		self.assertEqual(self.failed(self.plex()), NO_DATA)
		self.mock.add_raw(SECTIONS, "text/html", "<html><p>hello")
		self.assertEqual(self.failed(self.plex()), NO_DATA)

	def test_an_old_error_is_not_the_reason_of_a_new_one(self):
		plex = self.plex()
		self.mock.add_error(SECTIONS, 401)
		self.failed(plex)
		self.mock.add_xml(SECTIONS, '<MediaContainer size="0"/>')
		self.assertEqual(self.failed(plex), NO_DATA)

	def test_plex_tv(self):
		self.assertIn("Token error", self.failed(self.plex_tv(token="ERROR")))
		self.assertEqual(self.failed(self.plex_tv()), NO_DATA)


class TestTheMenu(_Case):

	def menus(self, plex):
		for horizontal in (False, True):
			yield _Menu(plex(), horizontal)

	def test_the_reason_is_shown(self):
		self.mock.add_error(SECTIONS, 401)
		for menu in self.menus(self.plex):
			self.assertEqual(menu.session.messages, ["\nHTTP response error: 401 Unauthorized"])
			self.assertEqual(menu.rows, [])
		for menu in self.menus(self.plex_tv):
			self.assertEqual(menu.session.messages, ["\n" + NO_DATA])

	def test_every_key_on_the_empty_menu_and_exit_leaves_it(self):
		self.mock.add_error(SECTIONS, 401)
		for menu in self.menus(self.plex):
			for keys in (("up", "down", "left", "right"), ("ok",), ("up", "down", "left", "right")):
				menu.press(*keys)
			menu.letter("M")
			menu.letter(" ")
			self.assertFalse(menu.closed)
			menu.press("exit")
			self.assertTrue(menu.closed)
			self.assertEqual(len(menu.session.messages), 1)

	def test_a_level_that_does_not_come_leaves_the_one_before(self):
		self.summarize("summerizeSections")
		self.mock.add_error(SECTIONS, 500)

		def plex():
			made = self.plex()
			helpers.get_config().plugins.dreamplex.summerizeSections.value = True  # the helper puts it off
			return made

		for menu in self.menus(plex):
			kinds = menu.rows
			self.assertEqual(kinds[0], _("Movies"))
			menu.press("ok", "ok")
			self.assertEqual(menu.session.messages, ["\nHTTP response error: 500 Internal Server Error"] * 2)
			self.assertEqual(menu.rows, kinds)
			menu.press("exit")  # one is enough, however many tries there were
			self.assertTrue(menu.closed)

	def test_one_that_answers_is_as_before(self):
		self.mock.add_xml(SECTIONS, helpers.fixture("sections.xml"))
		for menu in self.menus(self.plex):
			self.assertEqual(menu.session.messages, [])
			self.assertEqual(menu.rows, ["On Deck", "New", "Movies", "TV Shows", "Music"])
			menu.letter("T")
			self.assertEqual(menu.rows, ["TV Shows"])
			menu.letter(" ")
			self.assertEqual(len(menu.rows), 5)


class TestTheSync(_Case):

	def sync(self):
		class Queue(list):
			push = list.append
			send = lambda self, value: None

		syncer = BackgroundMediaSyncer.__new__(BackgroundMediaSyncer)
		syncer.plexInstance = self.plex()
		syncer.serverConfig = syncer.plexInstance.g_serverConfig
		syncer.messages, syncer.messagePump = Queue(), Queue()
		syncer.prepareMediaVariants = lambda: None
		syncer.syncMedia()
		self.assertFalse(syncer.running)
		kind, text = syncer.messages[-1]
		self.assertEqual(kind, THREAD_FINISHED)
		return text

	def test_a_server_it_could_not_read_is_not_a_success(self):
		self.mock.add_error(SECTIONS, 401)
		self.assertIn("HTTP response error: 401", self.sync())

	def test_one_that_answers_is(self):
		self.mock.add_xml(SECTIONS, helpers.fixture("sections.xml"))
		self.assertEqual(self.sync(), _("We did it :-)"))


if __name__ == "__main__":
	unittest.main()
