import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import savetool


def sample_save():
    data = bytearray(savetool.SAVE_SIZE)
    struct.pack_into("<I", data, 8, 1)
    data[savetool.COUNT_OFFSET] = 2
    for index, name in enumerate((b"Adi", b"Saia")):
        base = savetool.RECORDS_OFFSET + index * savetool.RECORD_SIZE
        data[base + 8:base + 8 + len(name)] = name
        struct.pack_into("<hhh", data, base + 0x28, 5, 7, 9)
    return data


class SaveToolTests(unittest.TestCase):
    def test_edit_changes_only_selected_fields_and_character(self):
        data = sample_save()
        original = data[:]
        savetool.edit(data, 1, {"level": 12, "max-hp": 80, "int": 30})
        base = savetool.RECORDS_OFFSET + savetool.RECORD_SIZE
        self.assertEqual(struct.unpack_from("<hhh", data, base + 0x28), (12, 80, 80))
        self.assertEqual(savetool.read_short(data, base + 0x3C), 30)
        allowed = {base + offset + byte for offset in (0x28, 0x2A, 0x2C, 0x3C) for byte in (0, 1)}
        self.assertTrue(all(a == b or i in allowed for i, (a, b) in enumerate(zip(data, original))))

    def test_invalid_changes_leave_data_unchanged(self):
        data = sample_save()
        original = data[:]
        for index, changes in ((2, {"level": 2}), (0, {"level": 0}), (0, {"max-hp": 1000}),
                               (0, {"str": 50, "int": 100}), (0, {})):
            with self.assertRaises(ValueError):
                savetool.edit(data, index, changes)
            self.assertEqual(data, original)

    def test_rejects_bad_size_header_and_count(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "save.sav"
            bad_header = sample_save()
            struct.pack_into("<I", bad_header, 8, 0)
            bad_count = sample_save()
            bad_count[savetool.COUNT_OFFSET] = 9
            for data in (bytearray(3), bad_header, bad_count):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    savetool.read_save(path)

    def test_existing_output_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.sav"
            output = Path(directory) / "existing.sav"
            source.write_bytes(sample_save())
            output.write_bytes(b"keep")
            result = subprocess.run(
                [sys.executable, savetool.__file__, "edit", str(source), str(output),
                 "--character", "0", "--level", "10"],
                capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_bytes(), b"keep")
            self.assertEqual(source.read_bytes(), sample_save())


if __name__ == "__main__":
    unittest.main()
