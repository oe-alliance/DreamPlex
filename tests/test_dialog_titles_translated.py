# -*- coding: utf-8 -*-
"""The titles of the subtitle and audio dialogs must still be in the catalogues.

Both titles are long msgids - a heading, a blank line and a note - and a long
msgid is a brittle key: reword the note in the source and every catalogue
that is not reworded with it silently stops matching. gettext then hands the
English text back, with no error anywhere. That is how the subtitle dialog
came to be in English for German users (the catalogue still held the wording
from before "direct local or transcoding", with a typo nobody could see any
more), and how both dialogs were in English for Czech users (that catalogue
only ever held the bare headings).

Reported by the DreamFin fork, which shares the view and the catalogues.

What is checked is what the build would pack: the catalogues are read with
tests/po_catalogue.py, so an entry the .mo would drop (fuzzy, empty) does
not count as a translation here either.

Left alone on purpose, and said out loud so nobody takes it for covered:

- da.po: the file holds SPANISH text (and its header says "Language: fr").
  Pointing one more msgid at a Spanish sentence would not translate anything
  into Danish; the catalogue as a whole is a separate question.
- en.po, en_GB.po: the source text is already the translation.
"""

import ast
import glob
import io
import os
import unittest

try:
	from tests import po_catalogue
except ImportError:  # direct invocation from the tests directory
	import po_catalogue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIEW = os.path.join(ROOT, "src", "DP_View.py")
PO_DIR = os.path.join(ROOT, "po")

HEADINGS = ("Subtitle Functions", "Audio Functions")

# the languages that do translate these dialogs
TRANSLATED = ("cs", "de", "es", "fr")

# every catalogue has to be in exactly one of the two lists, so that a new
# language cannot slip past this file unnoticed
NOT_CHECKED = ("da", "en", "en_GB")


def literalOf(node):
	if hasattr(ast, "Constant") and isinstance(node, ast.Constant):
		value = node.value
		return value if isinstance(value, (type(u""), str)) else None
	if hasattr(ast, "Str") and isinstance(node, ast.Str):
		return node.s
	return None


def asText(value):
	return value.decode("utf-8") if isinstance(value, bytes) else value


def dialogTitlesInTheSource():
	"""The msgids of the view that start with one of the two headings."""
	handle = io.open(VIEW, "rb")
	try:
		tree = ast.parse(handle.read(), filename=VIEW)
	finally:
		handle.close()

	titles = []
	for node in ast.walk(tree):
		if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_" and len(node.args) == 1):
			continue
		text = literalOf(node.args[0])
		if text is not None and asText(text).split(u"\n")[0] in HEADINGS:
			titles.append(asText(text))
	return sorted(titles)


def catalogue(language):
	"""{msgid: msgstr} as the build packs it, both as text."""
	packed = po_catalogue.parse_po(os.path.join(PO_DIR, language + ".po"))
	return dict((asText(key), asText(value)) for key, value in packed.items())


class TestDialogTitlesAreTranslated(unittest.TestCase):
	def setUp(self):
		self.titles = dialogTitlesInTheSource()

	def test_the_source_has_the_two_titles(self):
		# if the scan stops finding them, everything below passes on nothing
		self.assertEqual(
			sorted(title.split(u"\n")[0] for title in self.titles), sorted(HEADINGS),
			"expected one title per dialog in DP_View.py, found %r" % (self.titles,))
		for title in self.titles:
			self.assertIn(u"\n\n", title, "the title lost its note: %r" % (title,))

	def test_every_catalogue_is_accounted_for(self):
		found = sorted(os.path.basename(path)[:-3] for path in glob.glob(os.path.join(PO_DIR, "*.po")))
		self.assertEqual(
			found, sorted(TRANSLATED + NOT_CHECKED),
			"a catalogue was added or removed: decide whether it translates the dialog titles")

	def test_the_titles_are_in_every_catalogue_that_translates_them(self):
		missing = []
		for language in TRANSLATED:
			entries = catalogue(language)
			for title in self.titles:
				if not entries.get(title):
					missing.append("%s.po: %s" % (language, title.split(u"\n")[0]))

		self.assertEqual(
			missing, [],
			"these dialog titles come out in English, the catalogue does not hold the wording "
			"of the source: %s" % ", ".join(missing))

	def test_the_translation_keeps_the_shape_of_the_title(self):
		# heading, blank line, note: the dialog shows the first line apart
		for language in TRANSLATED:
			entries = catalogue(language)
			for title in self.titles:
				translation = entries.get(title)
				if not translation:
					continue  # reported by the test above
				parts = translation.split(u"\n\n")
				self.assertEqual(
					len(parts), 2,
					"%s.po: the translation of %r is not 'heading, blank line, note'"
					% (language, title.split(u"\n")[0]))
				self.assertTrue(parts[0].strip() and parts[1].strip())

	def test_no_old_wording_is_left_behind(self):
		# an entry that starts like one of the titles and is not one of them
		# is a wording the source no longer uses: dead weight that reads, to
		# whoever opens the file, as if the dialog were translated
		stale = []
		for language in TRANSLATED:
			for msgid in catalogue(language):
				if msgid.split(u"\n")[0] in HEADINGS and msgid not in self.titles:
					stale.append("%s.po: %r" % (language, msgid[:60]))

		self.assertEqual(stale, [], "old wordings of the dialog titles: %s" % "; ".join(stale))

	def test_the_typo_is_gone(self):
		for path in glob.glob(os.path.join(PO_DIR, "*.po")):
			handle = io.open(path, "r", encoding="utf-8")
			try:
				self.assertNotIn(u"Sbutitle", handle.read(), os.path.basename(path))
			finally:
				handle.close()


if __name__ == "__main__":
	unittest.main()
