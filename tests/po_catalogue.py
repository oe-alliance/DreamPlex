# -*- coding: utf-8 -*-
"""Reads a .po catalogue as the build packs it into the .mo.

For the tests that ask whether a string is translated. An entry that never
reaches the .mo is not a translation, so it is not returned here either:
like msgfmt by default, this drops the entries marked fuzzy and the ones
with an empty msgstr.

parse_po() and its helper are the ones the jrodzar/DreamPlex fork uses in
its package builder to write the .mo files, copied as they are. That builder
is not part of this tree, where the catalogues are compiled with msgfmt.
"""

import io
import re

_UNESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


def _po_unescape(value):
	return re.sub(r'\\([nrt"\\])', lambda m: _UNESCAPES[m.group(1)], value)


def parse_po(path):
	"""Parse a po file into {key_bytes: value_bytes} for the mo writer."""
	catalog = {}
	entry = None

	def flush(current):
		if current is None or current.get("msgid") is None:
			return
		if current.get("fuzzy") and current["msgid"] != "":
			return  # like msgfmt: fuzzy entries are dropped

		msgstrs = current["msgstr"]
		if not any(msgstrs.values()):
			return  # untranslated

		key = current["msgid"]
		if current.get("msgid_plural") is not None:
			key = key + "\x00" + current["msgid_plural"]
			value = "\x00".join(msgstrs[i] for i in sorted(msgstrs))
		else:
			value = msgstrs.get(0, "")

		if current.get("msgctxt") is not None:
			key = current["msgctxt"] + "\x04" + key

		catalog[key.encode("utf-8")] = value.encode("utf-8")

	fd = io.open(path, "r", encoding="utf-8")
	try:
		lines = fd.read().splitlines()
	finally:
		fd.close()

	section = None
	for rawLine in lines + [""]:
		line = rawLine.strip()

		if not line:
			flush(entry)
			entry = None
			section = None
			continue

		if line.startswith("#"):
			if line.startswith("#,") and "fuzzy" in line:
				if entry is None:
					entry = {"msgid": None, "msgstr": {}, "fuzzy": True}
				else:
					entry["fuzzy"] = True
			continue

		match = re.match(r'^(msgctxt|msgid_plural|msgid|msgstr(?:\[(\d+)\])?)\s+"(.*)"$', line)
		if match:
			keyword, plural_index, text = match.group(1), match.group(2), _po_unescape(match.group(3))

			if keyword == "msgid":
				if entry is not None and entry.get("msgid") is not None:
					flush(entry)
					entry = None
				if entry is None:
					entry = {"msgid": None, "msgstr": {}, "fuzzy": False}
				entry["msgid"] = text
				section = ("msgid",)
			elif keyword == "msgctxt":
				if entry is not None and entry.get("msgid") is not None:
					flush(entry)
					entry = None
				if entry is None:
					entry = {"msgid": None, "msgstr": {}, "fuzzy": False}
				entry["msgctxt"] = text
				section = ("msgctxt",)
			elif keyword == "msgid_plural":
				entry["msgid_plural"] = text
				section = ("msgid_plural",)
			else:  # msgstr / msgstr[N]
				index = int(plural_index) if plural_index is not None else 0
				entry["msgstr"][index] = text
				section = ("msgstr", index)
			continue

		if line.startswith('"') and line.endswith('"') and entry is not None and section:
			text = _po_unescape(line[1:-1])
			if section[0] == "msgid":
				entry["msgid"] += text
			elif section[0] == "msgctxt":
				entry["msgctxt"] += text
			elif section[0] == "msgid_plural":
				entry["msgid_plural"] += text
			else:
				entry["msgstr"][section[1]] += text

	return catalog
