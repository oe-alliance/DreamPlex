# -*- coding: utf-8 -*-
"""Whether the box has GStreamer's video sink, and what its absence does to
the error of the 4097 service.

Written by the DreamFin fork (8f8afd4) and ported as it is: gstVideoSinkMissing()
and isMissingVideoSinkError() are shared code. What the player does with the
answer is in test_plugin_error.py.
"""
from __future__ import absolute_import

import os
import shutil
import tempfile
import unittest

try:
	from tests import helpers
except ImportError:  # direct invocation from the tests directory
	import helpers

helpers.setup_environment()

from src.__common__ import gstVideoSinkMissing, isMissingVideoSinkError  # noqa: E402

# what GStreamer says when nothing takes the video, as servicemp3 words it
NO_H265_PLUGIN = "GStreamer plugin H.265 (Main Profile) decoder not available!\n"


class TestGstVideoSink(unittest.TestCase):
	"""A box whose GStreamer has no video sink shows nothing through the 4097
	service, and its error blames the codec (two Zgemma H8.2H with OpenATV
	8.0.1 images of December 2026, which no longer ship the sink)."""

	GSTREAMER = "/usr/lib/gstreamer-1.0/"
	# what such a box still has there: demuxers, parsers and audio decoders
	WITHOUT_A_SINK = ("libgstplayback.so", "libgsthls.so", "libgstmpegtsdemux.so", "libgstvideoparsersbad.so",
			"libgstfaad.so", "libgstflac.so", "libgstopus.so", "libgstivorbisdec.so", "libgstamrnb.so")

	def setUp(self):
		self.root = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.root)

	def a_box_with(self, names, where=GSTREAMER):
		os.makedirs(self.root + where)
		for name in names:
			open(self.root + where + name, "wb").close()

	def test_a_box_without_the_sink(self):
		self.a_box_with(self.WITHOUT_A_SINK)
		self.assertTrue(gstVideoSinkMissing(self.root))

	def test_a_box_with_the_sink(self):
		self.a_box_with(self.WITHOUT_A_SINK + ("libgstdvbaudiosink.so", "libgstdvbvideosink.so"))
		self.assertFalse(gstVideoSinkMissing(self.root))

	def test_the_audio_sink_alone_shows_no_video(self):
		self.a_box_with(self.WITHOUT_A_SINK + ("libgstdvbaudiosink.so",))
		self.assertTrue(gstVideoSinkMissing(self.root))

	def test_a_box_whose_plugins_live_in_lib64(self):
		self.a_box_with(self.WITHOUT_A_SINK + ("libgstdvbvideosink.so",), where="/usr/lib64/gstreamer-1.0/")
		self.assertFalse(gstVideoSinkMissing(self.root))

	def test_a_box_whose_plugins_live_in_lib64_without_the_sink(self):
		self.a_box_with(self.WITHOUT_A_SINK, where="/usr/lib64/gstreamer-1.0/")
		self.assertTrue(gstVideoSinkMissing(self.root))

	def test_a_box_without_gstreamer_tells_nothing(self):
		self.assertFalse(gstVideoSinkMissing(self.root))

	def test_the_missing_plugin_report_on_a_box_without_the_sink(self):
		self.a_box_with(self.WITHOUT_A_SINK)
		self.assertTrue(isMissingVideoSinkError(NO_H265_PLUGIN, self.root))

	def test_the_report_names_whatever_codec_the_video_has(self):
		"""The same box, an H.264 stream: the report is about the format that
		arrives, and the sink is missing for all of them."""
		self.a_box_with(self.WITHOUT_A_SINK)
		self.assertTrue(isMissingVideoSinkError("GStreamer plugin H.264 (High Profile) decoder not available!\n", self.root))

	def test_the_missing_plugin_report_on_a_box_with_the_sink(self):
		"""Here the report means what it says: the box lacks that decoder."""
		self.a_box_with(self.WITHOUT_A_SINK + ("libgstdvbvideosink.so",))
		self.assertFalse(isMissingVideoSinkError(NO_H265_PLUGIN, self.root))

	def test_another_error_on_a_box_without_the_sink(self):
		"""The other errors of the 4097 service are not about a missing plugin."""
		self.a_box_with(self.WITHOUT_A_SINK)
		self.assertFalse(isMissingVideoSinkError("failed to create GStreamer pipeline!\n", self.root))
		self.assertFalse(isMissingVideoSinkError("", self.root))
		self.assertFalse(isMissingVideoSinkError(None, self.root))


if __name__ == "__main__":
	unittest.main()
