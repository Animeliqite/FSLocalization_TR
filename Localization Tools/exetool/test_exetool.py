import contextlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

import exetool


class MapLabelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.original = exetool.project_root() / "Farland Symphony" / "Fsym-e - Original Backup.exe"
        self.json = self.root / "strings.json"
        self.output = self.root / "patched.exe"

    def compile(self, rows):
        self.json.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            return exetool.encode(self.original, self.json, self.output)

    def test_map_labels_are_padded_by_encoded_byte_length(self):
        rows = [
            {"offset": 0x8D498, "maxBytes": 31, "text": "Dağ Geçidi 1 "},
            {"offset": 0x8D4B8, "maxBytes": 31, "text": "Barnia"},
            {"offset": 0x8D688, "maxBytes": 31, "text": "Dağ Geçidi 1 "},
        ]
        self.assertEqual(self.compile(rows), 0)
        result = self.output.read_bytes()
        self.assertEqual(result[0x8D498:0x8D4A7], b"Da\xa5 Ge\xa0idi 1  \0")
        self.assertEqual(result[0x8D4B8:0x8D4BF], b"Barnia\0")
        self.assertEqual(result[0x8D688:0x8D696], b"Da\xa5 Ge\xa0idi 1 \0")

    def test_map_label_that_cannot_fit_padding_is_rejected(self):
        rows = [{"offset": 0x8D498, "maxBytes": 31, "text": "A" * 31}]
        self.assertEqual(self.compile(rows), 1)
        self.assertFalse(self.output.exists())

    def test_item_markers_remain_english_while_none_display_is_translated(self):
        rows = [
            {"offset": 0x66720, "maxBytes": 7, "text": "Boş Alan"},
            {"offset": 0x66728, "maxBytes": 7, "text": "Hiçbiri"},
        ]
        self.assertEqual(self.compile(rows), 0)
        result = self.output.read_bytes()
        pe = exetool.PeImage(result)
        reserve_va = pe.offset_to_va(0x66720)
        none_va = pe.offset_to_va(0x66728)
        self.assertEqual(result[0x66720:0x6672D], b"Reserve\0None\0")
        self.assertEqual(struct.unpack_from("<I", result, 0x129BF)[0], none_va)
        self.assertEqual(struct.unpack_from("<I", result, 0x129D1)[0], reserve_va)
        display_va = struct.unpack_from("<I", result, 0x3410A)[0]
        self.assertNotEqual(display_va, none_va)
        display_offset = next(
            raw + display_va - pe.image_base - va
            for _, va, size, raw in pe.sections
            if va <= display_va - pe.image_base < va + size
        )
        self.assertEqual(result[display_offset:display_offset + 8], b"Hi\xa0biri\0")

    def test_rejects_unexpected_item_marker_comparison(self):
        source = bytearray(self.original.read_bytes())
        source[0x129BF] ^= 1
        self.original = self.root / "different.exe"
        self.original.write_bytes(source)
        rows = [{"offset": 0x66728, "maxBytes": 7, "text": "Hiçbiri"}]
        self.assertEqual(self.compile(rows), 1)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
