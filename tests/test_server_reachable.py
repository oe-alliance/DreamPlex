# -*- coding: utf-8 -*-
"""Whether a server is reachable is asked of that server, and of nobody else.

A server set up by name ("DNS") was "online" when https://www.google.com
answered: a request to a third party every time the server was entered, a
server at home out of reach whenever the internet was down, and a server that
was switched off called online. The DreamFin fork, which shares this menu, saw
the fault on a receiver (OpenATV 7.6.0, 2026-12-17), and a server that was
switched off passed the check with this plugin too.

The library looks the name up once, when the server is entered, and keeps the
address it found - or, if the name is not known, the one in the IP setting.
That address is the one its requests go to, so it is the one to ask.
"""
from __future__ import absolute_import

import ast
import os
import socket
import threading
import unittest

try:
	from tests import helpers
	from tests.plexmock import MockPMS
except ImportError:  # direct invocation from the tests directory
	import helpers
	from plexmock import MockPMS

helpers.setup_environment()

import src.__common__ as common

MAIN_MENU = os.path.join(helpers.REPO_ROOT, "src", "DP_MainMenu.py")


def _closed_port():
	"""A port nobody listens on: taken, and given back."""
	sock = socket.socket()
	sock.bind(("127.0.0.1", 0))
	port = sock.getsockname()[1]
	sock.close()
	return port


class TestAskingAnAddress(unittest.TestCase):

	def test_accepting_the_connection_is_enough_and_nothing_is_sent(self):
		listener = socket.socket()
		self.addCleanup(listener.close)
		listener.bind(("127.0.0.1", 0))
		listener.listen(1)
		received, done = [], threading.Event()

		def serve():
			conn = listener.accept()[0]
			conn.settimeout(5)
			received.append(conn.recv(1024))
			conn.close()
			done.set()

		thread = threading.Thread(target=serve)
		thread.daemon = True
		thread.start()
		self.assertIs(common.testPlexConnectivity("127.0.0.1", listener.getsockname()[1]), True)
		self.assertTrue(done.wait(10))
		self.assertEqual(received, [b""])

	def test_nobody_listens(self):
		self.assertIs(common.testPlexConnectivity("127.0.0.1", _closed_port()), False)

	def test_a_port_the_settings_allow_and_the_network_does_not(self):
		# the limit of the setting is 65555. An offline server, not a crash
		self.assertIs(common.testPlexConnectivity("127.0.0.1", 65555), False)


class TestEnteringAServer(unittest.TestCase):
	"""The real checkServerState() of the main menu and the real library
	behind it, on a stand-in for the screen."""

	def setUp(self):
		self.looked_up = []
		self.known = {}
		real = socket.gethostbyname

		def gethostbyname(name):
			self.looked_up.append(name)
			if name not in self.known:
				raise socket.gaierror(-2, "Name or service not known")
			return self.known[name]

		socket.gethostbyname = gethostbyname
		self.addCleanup(setattr, socket, "gethostbyname", real)

	def enter(self, connectionType, port, check, library=True):
		"""Returns what the user gets: the server's menu, or a dialog."""
		with open(MAIN_MENU, "rb") as handle:
			tree = ast.parse(handle.read(), filename=MAIN_MENU)
		menu = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "DPS_MainMenu"][0]
		module = ast.parse("")
		module.body = [node for node in menu.body if isinstance(node, ast.FunctionDef) and node.name == "checkServerState"]
		self.assertEqual(len(module.body), 1)

		# a check of any other kind has no name here, and ends in a NameError
		scope = {"printl": lambda *args, **kwargs: None, "testPlexConnectivity": check, "DPS_ServerMenu": "DPS_ServerMenu"}
		exec(compile(module, MAIN_MENU, "exec"), scope)

		serverConfig = helpers.make_server_config(host="192.0.2.7", port=port)
		serverConfig.connectionType.value = connectionType
		serverConfig.dns.value = "plex.example"
		shown = []

		class Screen(object):
			checkServerState = scope["checkServerState"]
			g_serverConfig = serverConfig
			plexInstance = None

			class session(object):
				@staticmethod
				def open(screen, config):
					shown.append(screen)

			def showOfflineMessage(self):
				shown.append("offline")

			def showWakeMessage(self):
				shown.append("wake")

		screen = Screen()
		if library:
			from src.DP_PlexLibrary import PlexLibrary
			screen.plexInstance = PlexLibrary(None, serverConfig)
		screen.checkServerState()
		self.library = screen.plexInstance
		return shown

	def stand_in(self, online):
		self.asked = []

		def check(ip, port):
			self.asked.append((ip, port))
			return online
		return check

	def test_one_set_up_by_name_is_asked_itself(self):
		self.known["plex.example"] = "192.0.2.9"
		self.assertEqual(self.enter("1", 32400, self.stand_in(True)), ["DPS_ServerMenu"])
		self.assertEqual(self.asked, [("192.0.2.9", 32400)])
		self.assertEqual(self.looked_up, ["plex.example"])

	def test_at_the_address_the_requests_will_go_to(self):
		for known in ({"plex.example": "192.0.2.9"}, {}):  # with {} the library falls back to the IP setting
			self.known = known
			self.enter("1", 32400, self.stand_in(True))
			self.assertEqual(["%s:%d" % address for address in self.asked], [self.library.getCurrentServer()])

	def test_and_when_it_is_off_the_dialog_says_so(self):
		self.known["plex.example"] = "192.0.2.9"
		self.assertEqual(self.enter("1", 32400, self.stand_in(False)), ["offline"])

	def test_with_the_real_check_against_a_server_and_against_none(self):
		self.known["plex.example"] = "127.0.0.1"
		mock = MockPMS().start()
		self.addCleanup(mock.stop)
		self.assertEqual(self.enter("1", mock.port, common.testPlexConnectivity), ["DPS_ServerMenu"])
		self.assertEqual(self.enter("1", _closed_port(), common.testPlexConnectivity), ["offline"])

	def test_one_set_up_by_ip_is_asked_as_before(self):
		self.assertEqual(self.enter("0", 32400, self.stand_in(True)), ["DPS_ServerMenu"])
		self.assertEqual(self.asked, [("192.0.2.7", 32400)])
		self.assertEqual(self.looked_up, [])

	def test_one_set_up_by_plex_tv_is_not_asked_as_before(self):
		self.assertEqual(self.enter("2", 32400, self.stand_in(False), library=False), ["DPS_ServerMenu"])
		self.assertEqual(self.asked, [])


if __name__ == "__main__":
	unittest.main()
