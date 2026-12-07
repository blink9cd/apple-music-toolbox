"""The real album-tag reader: mutagen present, absent, and a tag that cannot be read.

The tags are written by mutagen itself into placeholder files under a temporary
directory, so the reader is exercised against real ID3 bytes and no real music.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from hypothesis import given
from hypothesis import strategies as st
from mutagen.id3 import ID3, TALB, TIT2

_HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(_HERE), str(_HERE.parent)]

import _tag_refresh_fuzz_profile  # noqa: E402, F401 - loads the deterministic profile before any @given
import tag_refresh as amr  # noqa: E402 - import follows the sys.path bootstrap above
import cli_fixtures as cf  # noqa: E402 - import follows the sys.path bootstrap above


def _syncsafe(value: int) -> bytes:
    """Encode *value* as a 4-byte ID3v2.4 syncsafe integer."""
    return bytes(
        (
            (value >> 21) & 0x7F,
            (value >> 14) & 0x7F,
            (value >> 7) & 0x7F,
            value & 0x7F,
        )
    )


def _id3v24_frame(frame_id: bytes, body: bytes) -> bytes:
    """Wrap *body* in one ID3v2.4 frame header."""
    return frame_id + _syncsafe(len(body)) + b"\x00\x00" + body


def _id3v24_tag(frames: bytes) -> bytes:
    """Wrap *frames* in an ID3v2.4 tag header."""
    return b"ID3\x04\x00\x00" + _syncsafe(len(frames)) + frames


class TagReaderTest(cf.CliCase):
    """What the reader returns for each kind of file."""

    def tagged(self, name: str, *frames: object) -> Path:
        """An empty file given an ID3 tag holding *frames*."""
        path = self.touch(name, b"")
        tags = ID3()
        for frame in frames:
            tags.add(frame)
        tags.save(path)
        return path

    def reader(self) -> amr.refresh_core.TagReader:
        """The real reader; mutagen is installed wherever this suite runs."""
        found = amr.load_tag_reader()
        assert found is not None, "mutagen imports here"
        return found

    def test_the_album_tag_is_read(self) -> None:
        path = self.tagged("a.mp3", TALB(encoding=3, text=["Invented Album"]))
        self.assertEqual(self.reader()(path), "Invented Album")

    def test_the_first_of_several_album_values_is_read(self) -> None:
        path = self.tagged("a.mp3", TALB(encoding=3, text=["One", "Two"]))
        self.assertEqual(self.reader()(path), "One")

    def test_a_tag_with_no_album_frame_reads_none(self) -> None:
        path = self.tagged("a.mp3", TIT2(encoding=3, text=["A Title"]))
        self.assertIsNone(self.reader()(path))

    def test_an_album_frame_with_no_text_reads_none(self) -> None:
        path = self.tagged("a.mp3", TALB(encoding=3, text=[]))
        self.assertIsNone(self.reader()(path))

    def test_a_placeholder_with_no_tag_reads_none(self) -> None:
        self.assertIsNone(self.reader()(self.touch("a.mp3", b"")))

    def test_a_missing_file_reads_none(self) -> None:
        self.assertIsNone(self.reader()(self.root / "gone.mp3"))

    def test_a_folder_reads_none(self) -> None:
        self.assertIsNone(self.reader()(self.root))

    def test_a_truncated_rva2_frame_reads_none(self) -> None:
        # Regression: mutagen raises uncaught struct.error on a truncated RVA2 body.
        crafted = _id3v24_tag(_id3v24_frame(b"RVA2", b"main\x00\x01A"))
        self.assertIsNone(self.reader()(self.touch("rva2.mp3", crafted)))

    def test_deeply_nested_chap_frames_read_none(self) -> None:
        # Regression: 400 nested CHAP frames trigger RecursionError inside mutagen.
        body = b""
        for _ in range(400):
            body = _id3v24_frame(b"CHAP", b"c\x00" + b"\x00" * 16 + body)
        self.assertIsNone(self.reader()(self.touch("chap.mp3", _id3v24_tag(body))))

    def test_a_non_list_album_frame_reads_none(self) -> None:
        class _OddFrame:
            text = 42

        result = amr.read_album_tag_from(
            self.root / "odd.mp3", lambda _path: {"TALB": _OddFrame()}
        )
        self.assertIsNone(result)

    @given(st.binary(max_size=256))
    def test_fuzz_read_album_tag_from(self, payload: bytes) -> None:
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / "fuzz.mp3"
            path.write_bytes(payload)
            result = amr.read_album_tag_from(path, ID3)
        self.assertTrue(result is None or isinstance(result, str))

    def test_no_mutagen_means_no_reader(self) -> None:
        with mock.patch.dict(sys.modules, {"mutagen": None, "mutagen.id3": None}):
            self.assertIsNone(amr.load_tag_reader())


if __name__ == "__main__":
    unittest.main()
