import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pactool


def sample_archive():
    members = [
        (b"first.bmp", b"IEL1" + struct.pack("<I", 3) + b"\x07abc"),
        (b"other.dat", b"unchanged"),
        (b"second.BMP", b"second bitmap"),
        (b"last.bmp", b"last bitmap"),
    ]
    offset = pactool.HEADER_SIZE + len(members) * pactool.ENTRY_SIZE - 4
    table = bytearray()
    for name, payload in members:
        table.extend(name.ljust(16, b"\x00"))
        table.extend(struct.pack("<I", offset))
        offset += len(payload)
    return pactool.MAGIC + struct.pack("<I", len(members)) + table + b"".join(
        payload for _, payload in members
    )


class PacToolTests(unittest.TestCase):
    def run_tool(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, pactool.__file__, *map(str, args)],
            cwd=cwd, capture_output=True, text=True,
        )

    def test_bulk_dump_and_encode_preserves_other_members(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pac"
            original = sample_archive()
            source.write_bytes(original)
            dumped = root / "bitmaps"
            result = self.run_tool("dump", source, "--output-dir", dumped)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual({p.name for p in dumped.iterdir()},
                             {"first.bmp", "second.BMP", "last.bmp"})
            self.assertEqual((dumped / "first.bmp").read_bytes(), b"abc")
            (dumped / "first.bmp").write_bytes(b"longer replacement")
            (dumped / "last.bmp").write_bytes(b"x")
            (dumped / "second.BMP").unlink()
            (dumped / "unmatched.bmp").write_bytes(b"ignored")
            (dumped / "other.dat").write_bytes(b"ignored")
            output = root / "output.pac"
            result = self.run_tool("encode", source, output, dumped)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(source.read_bytes(), original)
            data = output.read_bytes()
            entries = pactool.read_entries(data)
            self.assertEqual([pactool.member_payload(data, entries, i) for i in range(4)],
                             [b"longer replacement", b"unchanged", b"second bitmap", b"x"])

    def test_omitted_paths_use_current_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pac"
            source.write_bytes(sample_archive())
            result = self.run_tool("dump", source, cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            (root / "last.bmp").write_bytes(b"edited")
            output = root / "output.pac"
            result = self.run_tool("encode", source, output, cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = output.read_bytes()
            self.assertEqual(pactool.member_payload(data, pactool.read_entries(data), 3), b"edited")

    def test_bulk_dump_skips_existing_files_unless_replacement_requested(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pac"
            source.write_bytes(sample_archive())
            output = root / "bitmaps"
            output.mkdir()
            existing = output / "first.bmp"
            existing.write_bytes(b"keep")
            result = self.run_tool("dump", source, "--output-dir", output)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("[DUMP SKIP]", result.stdout)
            self.assertEqual(existing.read_bytes(), b"keep")
            self.assertEqual((output / "last.bmp").read_bytes(), b"last bitmap")
            result = self.run_tool(
                "dump", source, "--replace_existing_bmps", "--output-dir", output,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(existing.read_bytes(), b"abc")

    def test_no_matching_replacements_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pac"
            source.write_bytes(sample_archive())
            replacements = root / "empty"
            replacements.mkdir()
            output = root / "output.pac"
            result = self.run_tool("encode", source, output, replacements)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("no matching bitmap replacements", result.stderr)
            self.assertFalse(output.exists())

    def test_single_member_commands_still_work(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.pac"
            source.write_bytes(sample_archive())
            dumped = root / "other.dat"
            result = self.run_tool("dump", source, "other.dat", dumped)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(dumped.read_bytes(), b"unchanged")
            dumped.write_bytes(b"replacement")
            output = root / "output.pac"
            result = self.run_tool("encode", source, output, dumped)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = output.read_bytes()
            self.assertEqual(pactool.member_payload(data, pactool.read_entries(data), 1), b"replacement")


if __name__ == "__main__":
    unittest.main()
