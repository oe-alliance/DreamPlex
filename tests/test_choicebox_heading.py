# -*- coding: utf-8 -*-
"""The subtitle and audio dialogs head their own window where the image lets them.

OpenATV up to 7.2 heads a ChoiceBox with its own "Choice Box" unless it is
handed a windowTitle, and puts the first line of the title underneath. The
Spanish catalogue of those images words "Choice Box" as "Elige receptor", so
the subtitle dialog came up headed "Elige receptor" ("pick a receiver"). From
7.6 on the first line of the title is the heading and a windowTitle is
passed over.

Found by the DreamFin fork, which shares the view, by reading the public
Screens/ChoiceBox.py of 6.4, 7.0, 7.2, 7.6, 8.0 and master.

The view asks the image before passing the argument, so that a ChoiceBox
that knows no windowTitle does not answer TEXT with a TypeError:
choiceBoxHeading(text) is {"windowTitle": text} only when the constructor of
THIS image names that argument, and {} otherwise.

DP_View cannot be imported here (it pulls in the player and
InfoBarGenerics), so the helper is compiled from the source and handed
stand-ins for the image's ChoiceBox.
"""

import ast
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

HELPER = "choiceBoxHeading"

# dialog -> the heading it asks for
HEADINGS = {
	"displaySubtitleMenu": "Subtitles",
	"displayAudioMenu": "Audio tracks",
}

# the catalogues that translate the dialogs (see test_dialog_titles_translated)
TRANSLATED = ("cs", "de", "es", "fr")


def literalOf(node):
	if hasattr(ast, "Constant") and isinstance(node, ast.Constant):
		return node.value
	if hasattr(ast, "Str") and isinstance(node, ast.Str):
		return node.s
	return None


def viewClass():
	handle = io.open(VIEW, "rb")
	try:
		tree = ast.parse(handle.read(), filename=VIEW)
	finally:
		handle.close()
	found = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "DP_View"]
	assert found, "class DP_View not found"
	return found[0]


def method(name):
	found = [n for n in viewClass().body if isinstance(n, ast.FunctionDef) and n.name == name]
	assert len(found) == 1, "%s: found %d times in DP_View" % (name, len(found))
	return found[0]


def headingWith(choiceBox):
	"""The helper of the real source, run against this stand-in ChoiceBox."""
	module = ast.Module(body=[method(HELPER)])
	module.type_ignores = []
	namespace = {"ChoiceBox": choiceBox}
	exec(compile(module, VIEW, "exec"), namespace)
	return namespace[HELPER](object(), "Subtitles")


class _UpTo72(object):
	# Screens/ChoiceBox.py of OpenATV 6.4 - 7.2, as far as the arguments go
	def __init__(self, session, title="", list=None, keys=None, selection=0, skin_name=None,
			text="", reorderConfig="", var="", menu_path="", windowTitle=None, allow_cancel=True,
			titlebartext="Choice Box"):
		pass


class _From76(_UpTo72):
	# the 7.6+ wrapper keeps the argument and passes it over
	def __init__(self, session, title="", list=None, keys=None, selection=0, skin_name=None,
			text="", reorderConfig="", var="", windowTitle=None, allow_cancel=True,
			titlebartext="Choice Box"):
		pass


class _WithoutIt(object):
	def __init__(self, session, title="", list=None, keys=None, selection=0, skin_name=None):
		pass


class _OnlyALocalOfThatName(object):
	def __init__(self, session, title=""):
		windowTitle = title  # a local variable, not something a caller can pass
		self.heading = windowTitle


class _TakesAnything(object):
	def __init__(self, *args, **kwargs):
		pass


class _NoConstructorOfItsOwn(object):
	pass


class TestTheHelperAsksTheImage(unittest.TestCase):
	def test_an_image_that_takes_a_window_title_gets_it(self):
		self.assertEqual(headingWith(_UpTo72), {"windowTitle": "Subtitles"})
		self.assertEqual(headingWith(_From76), {"windowTitle": "Subtitles"})

	def test_an_image_that_does_not_know_it_gets_nothing(self):
		self.assertEqual(headingWith(_WithoutIt), {})

	def test_a_local_variable_of_that_name_is_not_an_argument(self):
		self.assertEqual(headingWith(_OnlyALocalOfThatName), {})

	def test_a_constructor_that_cannot_be_read_gets_nothing(self):
		# nothing says the argument is known, so it is not risked
		self.assertEqual(headingWith(_TakesAnything), {})
		self.assertEqual(headingWith(_NoConstructorOfItsOwn), {})
		self.assertEqual(headingWith(None), {})

	def test_what_comes_back_can_be_spread_into_the_call(self):
		opened = []

		def openWithCallback(callback, screen, **kwargs):
			opened.append(kwargs)

		openWithCallback(None, _UpTo72, title="t", list=[], selection=0, **headingWith(_UpTo72))
		openWithCallback(None, _WithoutIt, title="t", list=[], selection=0, **headingWith(_WithoutIt))

		self.assertEqual(opened[0].get("windowTitle"), "Subtitles")
		self.assertNotIn("windowTitle", opened[1])


class TestTheTwoDialogsAskForTheirHeading(unittest.TestCase):
	def headingAskedFor(self, dialog):
		"""The literal inside **self.choiceBoxHeading(_("...")) of the
		ChoiceBox this dialog opens, or None."""
		for node in ast.walk(method(dialog)):
			if not (isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "openWithCallback"):
				continue
			if not any(getattr(arg, "id", None) == "ChoiceBox" for arg in node.args):
				continue
			# the heading comes in as **: a keyword without a name on Python 3,
			# Call.kwargs on Python 2.7
			spread = [keyword.value for keyword in node.keywords if keyword.arg is None]
			if getattr(node, "kwargs", None) is not None:
				spread.append(node.kwargs)
			for call in spread:
				if not (isinstance(call, ast.Call) and getattr(call.func, "attr", None) == HELPER
						and len(call.args) == 1):
					continue
				inner = call.args[0]
				if isinstance(inner, ast.Call) and getattr(inner.func, "id", None) == "_" and len(inner.args) == 1:
					return literalOf(inner.args[0])
		return None

	def test_each_dialog_hands_its_heading_through_the_helper(self):
		for dialog, heading in sorted(HEADINGS.items()):
			self.assertEqual(
				self.headingAskedFor(dialog), heading,
				"%s does not open its ChoiceBox with **self.%s(_(%r))" % (dialog, HELPER, heading))

	def test_no_dialog_passes_the_argument_on_its_own(self):
		# a bare windowTitle= is the TypeError this helper exists to avoid
		handle = io.open(VIEW, "r", encoding="utf-8")
		try:
			source = handle.read()
		finally:
			handle.close()
		self.assertNotIn("windowTitle=", source.replace(" ", ""))

	def test_the_headings_are_in_the_catalogues(self):
		missing = []
		for language in TRANSLATED:
			packed = po_catalogue.parse_po(os.path.join(PO_DIR, language + ".po"))
			for heading in sorted(HEADINGS.values()):
				if not packed.get(heading.encode("utf-8")):
					missing.append("%s.po: %s" % (language, heading))

		self.assertEqual(missing, [], "headings that would come out in English: %s" % ", ".join(missing))


if __name__ == "__main__":
	unittest.main()
