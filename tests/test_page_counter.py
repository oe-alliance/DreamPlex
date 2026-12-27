# -*- coding: utf-8 -*-
"""The page counter of the library views ("Page 2/2").

Seen on a real box with the DreamFin fork, which shares these lines (SF8008,
OpenATV 7.2 and 8.0.1, 2026-12-16): a list of 24 titles, 12 rows per page, said
"3/2" from the eighth row of its last page on.
handleNavigationData divided with / and rounded up: on Python 2 that is a
whole number, on Python 3 it keeps the decimals, so the lower half of every
page counted as the next one - and a last page more than half full added a
page to the total.

DP_View cannot be imported offline, so the real method is compiled out of the
source and run on a small stand-in for the screen. What a page is comes from
walking the list here, row by row, not from a formula like the one under test.
"""
from __future__ import absolute_import

import ast
import math
import os
import sys
import unittest

VIEW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "DP_View.py")


def _method(name):
	"""DP_View.<name> as a plain function, compiled from the source."""
	with open(VIEW, "rb") as handle:
		tree = ast.parse(handle.read(), filename=VIEW)
	for cls in tree.body:
		if not (isinstance(cls, ast.ClassDef) and cls.name == "DP_View"):
			continue
		for node in cls.body:
			if isinstance(node, ast.FunctionDef) and node.name == name:
				if sys.version_info >= (3, 8):
					module = ast.Module(body=[node], type_ignores=[])
				else:
					module = ast.Module(body=[node])
				# math is for the old code: without it that fails on the missing
				# name, on both Pythons, and not on the pages it counts
				scope = {"printl": lambda *args, **kwargs: None, "math": math}
				exec(compile(module, VIEW, "exec"), scope)
				return scope[name]
	raise AssertionError("DP_View.%s not found" % name)


class _List(object):

	def __init__(self, total, index):
		self.total, self.index = total, index

	def count(self):
		return self.total

	def getIndex(self):
		return self.index


class _Label(object):
	text = None

	def setText(self, text):
		self.text = text


class _Screen(dict):

	def __init__(self, total, index, itemsPerPage):
		dict.__init__(self, listview=_List(total, index), total=_Label(), pagination=_Label())
		self.itemsPerPage = itemsPerPage


def _pages(total, itemsPerPage):
	"""The page each row is on, counted by filling one page after another."""
	page, rows, onPage = 1, 0, []
	for _ in range(total):
		if rows == itemsPerPage:
			page, rows = page + 1, 0
		rows += 1
		onPage.append(page)
	return onPage


class TestPageCounter(unittest.TestCase):

	def shown(self, total, index, itemsPerPage=12):
		screen = _Screen(total, index, itemsPerPage)
		_method("handleNavigationData")(screen)
		return screen["pagination"].text

	def test_the_list_seen_on_the_box(self):
		"""24 titles, 12 per page: the cursor on the 20th said 3/2."""
		self.assertEqual(self.shown(24, 0), "1/2")
		self.assertEqual(self.shown(24, 8), "1/2")
		self.assertEqual(self.shown(24, 11), "1/2")
		self.assertEqual(self.shown(24, 12), "2/2")
		self.assertEqual(self.shown(24, 19), "2/2")
		self.assertEqual(self.shown(24, 23), "2/2")

	def test_a_last_page_more_than_half_full_adds_no_page(self):
		self.assertEqual(self.shown(31, 0), "1/3")
		self.assertEqual(self.shown(31, 30), "3/3")

	def test_a_single_title(self):
		self.assertEqual(self.shown(1, 0), "1/1")

	def test_every_row_of_every_list(self):
		"""Lists of 1 to 60 titles at the page sizes the skins use (12 and
		15), and at one they do not."""
		method = _method("handleNavigationData")
		wrong = []
		for itemsPerPage in (12, 15, 7):
			for total in range(1, 61):
				onPage = _pages(total, itemsPerPage)
				for index, page in enumerate(onPage):
					screen = _Screen(total, index, itemsPerPage)
					method(screen)
					if screen["pagination"].text != "%d/%d" % (page, onPage[-1]) or screen["total"].text != str(total):
						wrong.append((total, index, itemsPerPage, screen["pagination"].text))
		self.assertEqual(wrong, [])


if __name__ == "__main__":
	unittest.main()
