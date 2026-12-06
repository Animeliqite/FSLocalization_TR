import contextlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path

import fstool


class ScrDialogueExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "scene.scr"
        self.output = self.root / "scene_dialogues.json"

    @staticmethod
    def block(payload):
        return fstool.SCR_OPCODE + struct.pack("<I", len(payload)) + payload

    def export(self):
        with contextlib.redirect_stdout(io.StringIO()):
            fstool.extract_dialogues(self.source, self.output)
        return json.loads(self.output.read_text(encoding="utf-8"))

    def test_preserves_existing_entries_and_extracts_thoughts(self):
        normal = self.block(b"#001\x81@Adi\x81@\x81gHello\x81h")
        thought = self.block(b"#002\x81@Adi\x81@\x81iWhy?\x81j")
        self.source.write_bytes(normal + thought)
        old = {
            "id": 42, "opcode_offset": "0x0", "text_offset": "0x15",
            "original_length": 5, "voice": "#001", "speaker": "Adi",
            "speaker_translation": "Adi translated", "original": "Hello",
            "translation": "Merhaba", "custom": "kept",
        }
        self.output.write_text(json.dumps([old]), encoding="utf-8")
        rows = self.export()
        self.assertEqual(rows[0], old)
        self.assertEqual(rows[1]["id"], 43)
        self.assertEqual(rows[1]["original"], "Why?")
        self.assertEqual(rows[1]["speaker"], "Adi")
        before = self.output.read_bytes()
        self.export()
        self.assertEqual(self.output.read_bytes(), before)

        rows[1]["translation"] = "Neden?"
        self.output.write_text(json.dumps(rows), encoding="utf-8")
        rebuilt = self.root / "rebuilt.scr"
        with contextlib.redirect_stdout(io.StringIO()):
            fstool.rebuild_scr(self.source, self.output, rebuilt)
        result = rebuilt.read_bytes()
        self.assertIn(b"\x81gMerhaba\x81h", result)
        self.assertIn(b"\x81iNeden?\x81j", result)
        self.assertIn(b"Adi translated", result)

    def test_unclosed_dialogue_preserves_missing_closing_marker(self):
        payload = b"#001\x81@Adi\x81@\x81gHello"
        self.source.write_bytes(self.block(payload))
        rows = self.export()
        self.assertEqual(rows[0]["original"], "Hello")
        rows[0]["translation"] = "Merhaba"
        self.output.write_text(json.dumps(rows), encoding="utf-8")
        rebuilt = self.root / "rebuilt.scr"
        with contextlib.redirect_stdout(io.StringIO()):
            fstool.rebuild_scr(self.source, self.output, rebuilt)
        self.assertEqual(rebuilt.read_bytes(), self.block(payload[:-5] + b"Merhaba"))

    def test_existing_id_is_kept_when_new_dialogue_precedes_it(self):
        thought = self.block(b"\x81iThought\x81j")
        normal = self.block(b"\x81gHello\x81h")
        self.source.write_bytes(thought + normal)
        old = {
            "id": 1, "opcode_offset": hex(len(thought)),
            "text_offset": hex(len(thought) + 10),
            "original": "Hello", "translation": "Merhaba",
        }
        self.output.write_text(json.dumps([old]), encoding="utf-8")
        rows = self.export()
        self.assertEqual(rows[0]["id"], 2)
        self.assertEqual(rows[1], old)

    def test_mismatched_source_does_not_overwrite_translations(self):
        self.source.write_bytes(self.block(b"\x81gOther\x81h"))
        original = json.dumps([{
            "id": 1, "opcode_offset": "0x0", "text_offset": "0xa",
            "original": "Hello", "translation": "Merhaba",
        }]).encode("utf-8")
        self.output.write_bytes(original)
        with self.assertRaises(fstool.ScrSourceMismatchError):
            self.export()
        self.assertEqual(self.output.read_bytes(), original)


class ScrSourceValidationTests(unittest.TestCase):
    def test_keeps_original_speaker_when_translation_exceeds_15_encoded_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = b"#001\x81@Guard#Captain\x81@\x81gHello\x81h"
            source = root / "scene.scr"
            source.write_bytes(fstool.SCR_OPCODE + struct.pack("<I", len(payload)) + payload)
            dialogues = root / "dialogues.json"
            dialogues.write_text(json.dumps([{
                "opcode_offset": "0x0",
                "speaker": "Guard#Captain",
                "speaker_translation": "Gardiyan#Kaptanı",
                "translation": "Merhaba",
            }]), encoding="utf-8")
            output = root / "output.scr"
            log = io.StringIO()
            with contextlib.redirect_stdout(log):
                fstool.rebuild_scr(source, dialogues, output)
            result = output.read_bytes()
            size = struct.unpack_from("<I", result, 4)[0]
            rebuilt_payload = result[8:8 + size]
            self.assertTrue(rebuilt_payload.startswith(b"#001\x81@Guard#Captain\x81@"))
            self.assertIn(b"\x81gMerhaba\x81h", rebuilt_payload)
            self.assertIn("16 bytes (max 15)", log.getvalue())

    def test_accepts_speaker_translation_at_15_encoded_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = b"#001\x81@Guard#Captain\x81@\x81gHello\x81h"
            source = root / "scene.scr"
            source.write_bytes(fstool.SCR_OPCODE + struct.pack("<I", len(payload)) + payload)
            dialogues = root / "dialogues.json"
            dialogues.write_text(json.dumps([{
                "opcode_offset": "0x0",
                "speaker": "Guard#Captain",
                "speaker_translation": "Gardiyan#Kaptan",
            }]), encoding="utf-8")
            output = root / "output.scr"
            with contextlib.redirect_stdout(io.StringIO()):
                fstool.rebuild_scr(source, dialogues, output)
            result = output.read_bytes()
            size = struct.unpack_from("<I", result, 4)[0]
            rebuilt_payload = result[8:8 + size]
            self.assertTrue(rebuilt_payload.startswith(
                b"#001\x81@Gardiyan#Kaptan\x81@"
            ))

    def test_wraps_unformatted_translation_and_preserves_explicit_breaks(self):
        examples = [
            ("ç" * 40 + " iki", b"\xa0" * 40 + b"\\niki"),
            ("A" * 42 + " B", b"A" * 42 + b"\\nB"),
            ("A" * 43, b"A" * 42 + b"\\nA"),
            ("A" * 43 + "\\nB", b"A" * 43 + b"\\nB"),
            ("A" * 43 + "\nB", b"A" * 43 + b"\\nB"),
            ("日" * 22, "日".encode("cp932") * 21 + b"\\n" + "日".encode("cp932")),
        ]
        for translation, expected in examples:
            with self.subTest(translation=translation), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                source = root / "scene.scr"
                payload = b"\x81\x67Hello\x81\x68"
                source.write_bytes(fstool.SCR_OPCODE + struct.pack("<I", len(payload)) + payload)
                dialogues = root / "dialogues.json"
                dialogues.write_text(json.dumps([{
                    "opcode_offset": "0x0", "translation": translation
                }]), encoding="utf-8")
                output = root / "output.scr"
                with contextlib.redirect_stdout(io.StringIO()):
                    fstool.rebuild_scr(source, dialogues, output)
                self.assertEqual(output.read_bytes(), fstool.SCR_OPCODE
                                 + struct.pack("<I", len(expected) + 4)
                                 + b"\x81\x67" + expected + b"\x81\x68")

    def test_relocates_conditional_jump_past_translated_dialogue(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = b"\x81\x67Hello\x81\x68"
            dialogue = fstool.SCR_OPCODE + struct.pack("<I", len(payload)) + payload
            original_target = 7 + len(dialogue)
            source = root / "scene.scr"
            source.write_bytes(b"\x02\x12\x00" + struct.pack("<I", original_target)
                               + dialogue + b"\x07\x5d\x00\x01")
            dialogues = root / "dialogues.json"
            dialogues.write_text(json.dumps([{
                "opcode_offset": "0x7", "translation": "Longer translation"
            }]), encoding="utf-8")
            output = root / "output.scr"
            with contextlib.redirect_stdout(io.StringIO()):
                fstool.rebuild_scr(source, dialogues, output)
            result = output.read_bytes()
            target = struct.unpack_from("<I", result, 3)[0]
            self.assertEqual(target, original_target + len("Longer translation") - len("Hello"))
            self.assertEqual(result[target:target + 4], b"\x07\x5d\x00\x01")

    def test_relocates_jump_after_automatic_wrap(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = b"\x81\x67Hello\x81\x68"
            dialogue = fstool.SCR_OPCODE + struct.pack("<I", len(payload)) + payload
            original_target = 7 + len(dialogue)
            source = root / "scene.scr"
            source.write_bytes(b"\x02\x12\x00" + struct.pack("<I", original_target)
                               + dialogue + b"\x07\x5d\x00\x01")
            dialogues = root / "dialogues.json"
            dialogues.write_text(json.dumps([{
                "opcode_offset": "0x7", "translation": "A" * 42 + " B"
            }]), encoding="utf-8")
            output = root / "output.scr"
            with contextlib.redirect_stdout(io.StringIO()):
                fstool.rebuild_scr(source, dialogues, output)
            result = output.read_bytes()
            target = struct.unpack_from("<I", result, 3)[0]
            self.assertEqual(target, original_target + len(b"A" * 42 + b"\\nB") - 5)
            self.assertEqual(result[target:target + 4], b"\x07\x5d\x00\x01")

    def test_relocates_forward_and_backward_script_jumps(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            payload = b"\x81\x67Hello\x81\x68"
            dialogue = fstool.SCR_OPCODE + struct.pack("<I", len(payload)) + payload
            original_target = 7 + len(dialogue)
            source_data = (b"\x02\x13\x00" + struct.pack("<I", original_target)
                           + dialogue + b"\x02\x0f\x00" + struct.pack("<I", 0))
            source = root / "scene.scr"
            source.write_bytes(source_data)
            dialogues = root / "dialogues.json"
            dialogues.write_text(json.dumps([{
                "opcode_offset": "0x7", "translation": "Longer translation"
            }]), encoding="utf-8")
            output = root / "output.scr"
            with contextlib.redirect_stdout(io.StringIO()):
                fstool.rebuild_scr(source, dialogues, output)
            result = output.read_bytes()
            target = struct.unpack_from("<I", result, 3)[0]
            self.assertEqual(target, original_target + len("Longer translation") - len("Hello"))
            self.assertEqual(result[target:target + 3], b"\x02\x0f\x00")
            self.assertEqual(struct.unpack_from("<I", result, target + 3)[0], 0)

    def test_rejects_mismatched_dialogue_offset_without_writing_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "scene.scr"
            source.write_bytes(b"not a matching script")
            dialogues = root / "dialogues.json"
            dialogues.write_text(json.dumps([{"opcode_offset": "0x0"}]), encoding="utf-8")
            output = root / "output.scr"
            with self.assertRaisesRegex(ValueError, "dialogue offsets do not match"):
                fstool.rebuild_scr(source, dialogues, output)
            self.assertFalse(output.exists())

    def test_batch_skips_mismatched_script_and_compiles_next(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            dialogues = root / "json"
            output = root / "out"
            source.mkdir()
            dialogues.mkdir()
            output.mkdir()
            (source / "a.scr").write_bytes(b"not a matching script")
            (source / "b.scr").write_bytes(b"valid script")
            (dialogues / "a_dialogues.json").write_text(
                json.dumps([{"opcode_offset": "0x0"}]), encoding="utf-8"
            )
            (dialogues / "b_dialogues.json").write_text("[]", encoding="utf-8")
            (output / "a.scr").write_bytes(b"existing output")
            log = io.StringIO()
            with contextlib.redirect_stdout(log):
                fstool.scr_compile(source, dialogues, output)
            self.assertIn("[SCR SKIP]", log.getvalue())
            self.assertEqual((output / "a.scr").read_bytes(), b"existing output")
            self.assertEqual((output / "b.scr").read_bytes(), b"valid script")


class ItemFieldCapacityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.src = self.root / "src"
        self.json_dir = self.root / "json"
        self.out = self.root / "out"
        self.src.mkdir()
        self.json_dir.mkdir()
        self.record = bytearray(416)
        self.record[:5] = b"Herb\0"
        self.record[32:36] = b"\x08\0\0\0"
        self.record[160:165] = b"Heal\0"

    def compile(self, entries, enabled=True):
        (self.src / "item.dat").write_bytes(self.record)
        (self.json_dir / "item.json").write_text(json.dumps(entries), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            errors = fstool.dat_compile(
                self.src, self.json_dir, self.out, item_field_capacities=enabled
            )
        output = self.out / "item.dat"
        return errors, output.read_bytes() if output.exists() else None

    def entry(self, offset, original, translation):
        return {
            "id": 1,
            "offset": offset,
            "max_length": len(original),
            "original": original,
            "translation": translation,
        }

    def test_expands_name_and_description_without_touching_other_bytes(self):
        entries = [
            self.entry(0, "Herb", "N" * 31),
            self.entry(160, "Heal", "D" * 126),
        ]
        errors, output = self.compile(entries)
        self.assertEqual(errors, 0)
        self.assertEqual(len(output), len(self.record))
        self.assertEqual(output[:32], b"N" * 31 + b"\0")
        self.assertEqual(output[32:160], self.record[32:160])
        self.assertEqual(output[160:287], b"D" * 126 + b"\0")
        self.assertEqual(output[287:], self.record[287:])

    def test_rejects_strings_past_each_limit(self):
        for offset, original, translation in [
            (0, "Herb", "N" * 32),
            (160, "Heal", "D" * 127),
        ]:
            with self.subTest(offset=offset):
                errors, output = self.compile([self.entry(offset, original, translation)])
                self.assertEqual(errors, 1)
                self.assertIsNone(output)

    def test_default_preserves_original_length_limit(self):
        errors, output = self.compile([self.entry(0, "Herb", "Herbal")], enabled=False)
        self.assertEqual(errors, 1)
        self.assertIsNone(output)

    def test_description_wraps_with_padding_before_capacity_checks(self):
        translation = "ç" * 38 + " uzun sözcük"
        errors, output = self.compile([self.entry(160, "Heal", translation)])
        self.assertEqual(errors, 0)
        expected = b"\xa0" * 38 + b" " * 4 + fstool.encode_game_text("uzun sözcük", "cp1254")
        self.assertEqual(output[160:160 + len(expected)], expected)
        self.assertEqual(output[160 + len(expected)], 0)

        errors, output = self.compile([self.entry(160, "Heal", translation)], enabled=False)
        self.assertEqual(errors, 1)

    def test_padding_can_exceed_field_limit(self):
        translation = ("A" * 40 + " ") * 3 + "BB"
        errors, output = self.compile([self.entry(160, "Heal", translation)])
        self.assertEqual(errors, 1)
        self.assertIsNone(output)

    def test_names_are_not_wrapped(self):
        errors, output = self.compile([self.entry(0, "Herb", "A" * 20 + " " + "B" * 10)])
        self.assertEqual(errors, 0)
        self.assertEqual(output[:31], b"A" * 20 + b" " + b"B" * 10)

    def test_rejects_mismatched_original_and_occupied_padding(self):
        errors, output = self.compile([self.entry(0, "Other", "Longer")])
        self.assertEqual(errors, 1)
        self.assertIsNone(output)
        self.record[6] = 1
        errors, output = self.compile([self.entry(0, "Herb", "Longer")])
        self.assertEqual(errors, 1)
        self.assertIsNone(output)

    def test_rejects_invalid_record_offsets_and_embedded_nul(self):
        for entry in [
            self.entry(1, "erb", "Name"),
            self.entry(0, "Herb", "New\0name"),
        ]:
            with self.subTest(entry=entry):
                errors, output = self.compile([entry])
                self.assertEqual(errors, 1)
                self.assertIsNone(output)

    def test_single_json_file_and_encoded_turkish_bytes(self):
        (self.src / "item.dat").write_bytes(self.record)
        json_path = self.json_dir / "item.json"
        json_path.write_text(
            json.dumps([self.entry(0, "Herb", "ç" * 31)]), encoding="utf-8"
        )
        with contextlib.redirect_stdout(io.StringIO()):
            errors = fstool.dat_compile(
                self.src, json_path, self.out, item_field_capacities=True
            )
        self.assertEqual(errors, 0)
        self.assertEqual((self.out / "item.dat").read_bytes()[:32], b"\xa0" * 31 + b"\0")

    def test_other_dat_files_keep_original_limit(self):
        (self.src / "magic.dat").write_bytes(self.record)
        (self.json_dir / "magic.json").write_text(
            json.dumps([self.entry(0, "Herb", "Herbal")]), encoding="utf-8"
        )
        with contextlib.redirect_stdout(io.StringIO()):
            errors = fstool.dat_compile(
                self.src, self.json_dir, self.out, item_field_capacities=True
            )
        self.assertEqual(errors, 1)
        self.assertFalse((self.out / "magic.dat").exists())

    def test_preserves_reserved_names_and_reports_skipped_translations(self):
        for original in ("None", "Reserve", "Reserved placeholder"):
            with self.subTest(original=original):
                self.record[:32] = b"\0" * 32
                self.record[:len(original)] = original.encode("ascii")
                (self.src / "item.dat").write_bytes(self.record)
                (self.json_dir / "item.json").write_text(
                    json.dumps([self.entry(0, original, "Other")]), encoding="utf-8"
                )
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    errors = fstool.dat_compile(
                        self.src, self.json_dir, self.out, item_field_capacities=True
                    )
                self.assertEqual(errors, 0)
                self.assertEqual((self.out / "item.dat").read_bytes(), self.record)
                self.assertIn("[DAT RESERVED]", output.getvalue())

    def test_rejects_creating_reserved_names(self):
        for translation in ("None", "Reserve", "Reserved"):
            with self.subTest(translation=translation):
                errors, output = self.compile([self.entry(0, "Herb", translation)])
                self.assertEqual(errors, 1)
                self.assertIsNone(output)

    def test_description_line_breaks_respect_three_line_display(self):
        examples = [
            ("A" * 40 + "\\n" + "B" * 40 + "\\n" + "C" * 40, 0),
            ("A" * 40 + "\\n" + "B" * 40 + "\\n" + "C" * 41, 0),
            ("A" * 10 + "\\n" + "B" * 10 + "\\n" + "C" * 90, 1),
            ("A" * 10 + "\n" + "B" * 10, 1),
        ]
        for translation, expected_errors in examples:
            with self.subTest(translation=translation):
                output_path = self.out / "item.dat"
                if output_path.exists():
                    output_path.unlink()
                errors, output = self.compile([self.entry(160, "Heal", translation)])
                self.assertEqual(errors, expected_errors)
                self.assertEqual(output is None, bool(expected_errors))


class DatFieldCapacityTests(unittest.TestCase):
    def test_magic_and_tech_descriptions_are_padded(self):
        for name, size, offset in [("magic", 300, 44), ("tech", 260, 0)]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "src").mkdir()
                (root / "json").mkdir()
                raw = bytearray(size)
                raw[offset:offset + 5] = b"Text\0"
                (root / "src" / f"{name}.dat").write_bytes(raw)
                entry = {"id": 1, "offset": offset, "max_length": 4,
                         "original": "Text", "translation": "A" * 40 + " word"}
                (root / "json" / f"{name}.json").write_text(json.dumps([entry]), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    errors = fstool.dat_compile(
                        root / "src", root / "json", root / "out", dat_field_capacities=True
                    )
                self.assertEqual(errors, 0)
                result = (root / "out" / f"{name}.dat").read_bytes()
                self.assertEqual(result[offset:offset + 47], b"A" * 40 + b"  word\0")

    def test_existing_fields_accept_longer_translations_and_preserve_records(self):
        examples = [
            ("magic", 300, 44, 255),
            ("object", 276, 0, 31),
            ("object", 276, 32, 15),
            ("tech", 260, 0, 255),
            ("item", 416, 160, 255),
        ]
        for name, size, offset, limit in examples:
            with self.subTest(name=name, offset=offset), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                src, translations, output = root / "src", root / "json", root / "out"
                src.mkdir()
                translations.mkdir()
                raw = bytearray(size)
                raw[offset:offset + 5] = b"Text\0"
                if offset + limit + 1 < size:
                    raw[offset + limit + 1] = 9
                (src / f"{name}.dat").write_bytes(raw)
                entry = {"id": 1, "offset": offset, "max_length": 4,
                         "original": "Text", "translation": "X" * limit}
                (translations / f"{name}.json").write_text(json.dumps([entry]), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    errors = fstool.dat_compile(src, translations, output, dat_field_capacities=True)
                self.assertEqual(errors, 0)
                result = (output / f"{name}.dat").read_bytes()
                self.assertEqual(result[:offset], raw[:offset])
                self.assertEqual(result[offset:offset + limit + 1], b"X" * limit + b"\0")
                self.assertEqual(result[offset + limit + 1:], raw[offset + limit + 1:])
                entry["translation"] += "X"
                (translations / f"{name}.json").write_text(json.dumps([entry]), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    errors = fstool.dat_compile(src, translations, root / "overflow", dat_field_capacities=True)
                self.assertEqual(errors, 1)
                self.assertFalse((root / "overflow" / f"{name}.dat").exists())

    def test_magic_name_limit_respects_sixteen_byte_destination(self):
        self.assertEqual(fstool.DAT_TEXT_FIELDS["magic.dat"][1][0], 15)

    def test_invalid_inputs_are_not_written(self):
        cases = [
            ("mismatch", 44, "Wrong", "Longer", False),
            ("occupied", 44, "Text", "Longer", True),
            ("invalid offset", 45, "ext", "Longer", False),
            ("nul", 44, "Text", "New\0value", False),
        ]
        for label, offset, original, translation, occupied in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "src").mkdir()
                (root / "json").mkdir()
                data = bytearray(300)
                data[44:49] = b"Text\0"
                if occupied:
                    data[50] = 1
                (root / "src" / "magic.dat").write_bytes(data)
                entry = {"id": 1, "offset": offset, "max_length": len(original),
                         "original": original, "translation": translation}
                (root / "json" / "magic.json").write_text(json.dumps([entry]), encoding="utf-8")
                with contextlib.redirect_stdout(io.StringIO()):
                    errors = fstool.dat_compile(
                        root / "src", root / "json", root / "out", dat_field_capacities=True
                    )
                self.assertEqual(errors, 1)
                self.assertFalse((root / "out" / "magic.dat").exists())

    def test_long_description_reports_possible_clipping(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src").mkdir()
            (root / "json").mkdir()
            data = bytearray(260)
            data[:5] = b"Text\0"
            (root / "src" / "tech.dat").write_bytes(data)
            entry = {"id": 1, "offset": 0, "max_length": 4,
                     "original": "Text", "translation": "X" * 127}
            (root / "json" / "tech.json").write_text(json.dumps([entry]), encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                errors = fstool.dat_compile(
                    root / "src", root / "json", root / "out", dat_field_capacities=True
                )
            self.assertEqual(errors, 0)
            self.assertIn("[DAT CLIPPED]", output.getvalue())


if __name__ == "__main__":
    unittest.main()
