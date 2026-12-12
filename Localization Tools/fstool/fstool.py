"""Farland Symphony localization tool: .scr dialogues and .dat strings <-> JSON.

usage:
  python fstool.py scr export  [--src DIR] [--out DIR]
  python fstool.py scr compile [--src DIR] [--json DIR] [--out DIR]
  python fstool.py dat export  [--src DIR_OR_FILE] [--out DIR]
  python fstool.py dat compile [--src DIR] [--json DIR_OR_FILE] [--out DIR] [--dat-field-capacities]

Defaults are relative to "Farland Symphony": Script/Data -> Export/Script|Dat.
"""
import argparse
import json
import os
import struct
import sys
import tempfile
from pathlib import Path

GAME_DIR = Path(__file__).resolve().parents[2] / "Farland Symphony"

# 12 Turkish characters fit the free Shift-JIS single-byte range 0xA0-0xAB.
TURKISH_CHAR_ORDER = "çıüöşğÇİÜÖŞĞ"
TURKISH_GLYPH_BYTES = dict(
    zip(TURKISH_CHAR_ORDER, (bytes((v,)) for v in range(0xA0, 0xAC)))
)
TURKISH_BYTE_CHARS = {b[0]: c for c, b in TURKISH_GLYPH_BYTES.items()}

SCR_OPCODE = b"\x07\x84\x03\x01"
SCR_QUOTE_PAIRS = ((b"\x81\x67", b"\x81\x68"), (b"\x81\x69", b"\x81\x6a"))
SHIFT_JIS_FIXES = {
    b"\x81\x60": b"~",
    b"\x81\x65": b"'",
    b"\x81\x66": b"'",
    b"\x81\xf4": b"~",
    b"\x81\x63": b"...",
    b"\x81\x40": b" ",
}
FONT_DATS = {"fnt12x12.dat", "fnt16x16.dat", "fnt18x18.dat", "fnt20x20.dat"}
DAT_TEXT_MIN_LEN = 3
ITEM_RECORD_SIZE = 416
ITEM_TEXT_LIMITS = {0: 31, 160: 126}
DAT_TEXT_FIELDS = {
    "item.dat": (416, {0: 31, 160: 255}),
    "magic.dat": (300, {0: 15, 44: 255}),
    "object.dat": (276, {0: 31, 32: 15}),
    "tech.dat": (260, {0: 255}),
}
DAT_DESCRIPTION_FIELDS = {("item.dat", 160), ("magic.dat", 44), ("tech.dat", 0)}
TEXT_LINE_WIDTH = 42
DAT_DESCRIPTION_WIDTHS = {("item.dat", 160): 36}
SCR_SPEAKER_MAX_BYTES = 15


def encode_game_text(value, encoding="cp932"):
    encoded = bytearray()
    for character in value:
        replacement = TURKISH_GLYPH_BYTES.get(character)
        if replacement is not None:
            encoded.extend(replacement)
            continue
        try:
            encoded.extend(character.encode(encoding))
        except UnicodeEncodeError:
            encoded.extend(character.encode("latin1", errors="replace"))
    return bytes(encoded)


def wrap_game_text(value, encoding, separator, width=TEXT_LINE_WIDTH):
    encoded = encode_game_text(value, encoding)
    if len(encoded) <= width:
        return encoded
    lines = []
    line = bytearray()
    for word in value.split(" "):
        if not word:
            continue
        characters = [encode_game_text(character, encoding) for character in word]
        word_length = sum(map(len, characters))
        if line and len(line) + 1 + word_length > width:
            lines.append(bytes(line))
            line.clear()
        elif line:
            line.extend(b" ")
        for character in characters:
            if len(line) + len(character) > width:
                lines.append(bytes(line))
                line.clear()
            line.extend(character)
    if line:
        lines.append(bytes(line))
    if separator is None:
        return b"".join(line.ljust(width, b" ") for line in lines[:-1]) + (
            lines[-1] if lines else b""
        )
    return separator.join(lines)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)


# --------------------------------------------------------------------- SCR

class ScrSourceMismatchError(ValueError):
    pass


def scr_text_bounds(payload):
    starts = [(payload.find(opening), closing) for opening, closing in SCR_QUOTE_PAIRS]
    starts = [(pos, closing) for pos, closing in starts if pos != -1]
    if not starts:
        return None
    start, closing = min(starts, key=lambda item: item[0])
    end = payload.rfind(closing, start + 2)
    if end == -1:
        end = len(payload)
        if end == start + 2:
            return None
    if end < start + 2:
        return None
    return start, end


def extract_dialogues(scr_path, output_json):
    data = Path(scr_path).read_bytes()
    dialogues = []
    offset = 0

    while True:
        pos = data.find(SCR_OPCODE, offset)
        if pos == -1:
            break

        length_offset = pos + 4
        if length_offset + 4 > len(data):
            break
        (block_len,) = struct.unpack("<I", data[length_offset:length_offset + 4])
        payload_start = length_offset + 4
        payload_end = payload_start + block_len

        if payload_end <= len(data):
            payload = data[payload_start:payload_end]
            bounds = scr_text_bounds(payload)
            if bounds is not None:
                start_quote, end_quote = bounds
                header_part = payload[:start_quote]
                text_bytes = payload[start_quote + 2:end_quote]
                header_tokens = [t for t in header_part.split(b"\x81\x40") if t]

                voice_id = header_tokens[0].decode("cp932", errors="ignore") if header_tokens else ""
                # 3+ tokens: token 1 is an expression code (e.g. #驚き2), token 2 is the speaker.
                if len(header_tokens) >= 3:
                    speaker = header_tokens[2].decode("cp932", errors="ignore")
                elif len(header_tokens) == 2:
                    speaker = header_tokens[1].decode("cp932", errors="ignore")
                else:
                    speaker = ""

                for src, tgt in SHIFT_JIS_FIXES.items():
                    text_bytes = text_bytes.replace(src, tgt)

                dialogues.append({
                    "id": len(dialogues) + 1,
                    "opcode_offset": hex(pos),
                    "text_offset": hex(payload_start + start_quote + 2),
                    "original_length": len(text_bytes),
                    "voice": voice_id,
                    "speaker": speaker,
                    "speaker_translation": "",
                    "original": text_bytes.decode("latin1", errors="ignore"),
                    "translation": "",
                })

        offset = pos + 4

    output_json = Path(output_json)
    if output_json.exists():
        existing = json.loads(output_json.read_text(encoding="utf-8"))
        extracted = {int(entry["opcode_offset"], 16): entry for entry in dialogues}
        existing_by_offset = {}
        for entry in existing:
            pos = int(entry["opcode_offset"], 16)
            match = extracted.get(pos)
            if (pos in existing_by_offset or match is None
                    or entry.get("original") != match["original"]
                    or int(entry["text_offset"], 16) != int(match["text_offset"], 16)):
                raise ScrSourceMismatchError(
                    f"{output_json}: dialogue at 0x{pos:x} does not match {scr_path}; "
                    "use the original script used for export"
                )
            existing_by_offset[pos] = entry

        next_id = max((entry["id"] for entry in existing), default=0) + 1
        for index, entry in enumerate(dialogues):
            pos = int(entry["opcode_offset"], 16)
            if pos in existing_by_offset:
                dialogues[index] = existing_by_offset[pos]
            else:
                entry["id"] = next_id
                next_id += 1
        if dialogues == existing:
            print(f"[SCR EXPORT] {len(dialogues)} dialogues (unchanged) -> {output_json}")
            return

    output_json.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=output_json.parent, delete=False) as out:
            temporary = Path(out.name)
            json.dump(dialogues, out, ensure_ascii=False, indent=2)
        os.replace(temporary, output_json)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    print(f"[SCR EXPORT] {len(dialogues)} dialogues -> {output_json}")


def rebuild_scr(original_scr_path, json_path, output_scr_path, encoding="cp932"):
    data = Path(original_scr_path).read_bytes()
    with open(json_path, "r", encoding="utf-8") as f:
        dialogues = json.load(f)

    new_data = bytearray()
    last_pos = 0
    code_ranges = []
    payload_ranges = []
    size_changes = []
    diag_map = {int(d["opcode_offset"], 16): d for d in dialogues}
    invalid_offsets = [pos for pos in diag_map if data[pos:pos + 4] != SCR_OPCODE]
    if invalid_offsets:
        raise ScrSourceMismatchError(
            f"{json_path}: {len(invalid_offsets)} dialogue offsets do not match "
            f"{original_scr_path}; use the original script used for export"
        )

    offset = 0
    while True:
        pos = data.find(SCR_OPCODE, offset)
        if pos == -1:
            code_ranges.append((last_pos, len(data)))
            new_data.extend(data[last_pos:])
            break

        code_ranges.append((last_pos, pos))
        new_data.extend(data[last_pos:pos])

        length_offset = pos + 4
        (block_len,) = struct.unpack("<I", data[length_offset:length_offset + 4])
        payload_start = length_offset + 4
        payload_end = payload_start + block_len
        payload = data[payload_start:payload_end]
        payload_ranges.append((payload_start, payload_end))

        if pos in diag_map:
            entry = diag_map[pos]
            bounds = scr_text_bounds(payload)
            if bounds is None:
                raise ValueError(f"dialogue at 0x{pos:x} has invalid text markers")
            start_quote, end_quote = bounds

            header_part = payload[:start_quote]
            separator = b"\x81\x40"
            header_tokens = [t for t in header_part.split(separator) if t]
            speaker_idx = 2 if len(header_tokens) >= 3 else (1 if len(header_tokens) == 2 else -1)
            original_speaker = (
                header_tokens[speaker_idx].decode("cp932", errors="ignore")
                if speaker_idx != -1 else ""
            )

            target_speaker = entry.get("speaker_translation", "").strip()
            if not target_speaker and entry.get("speaker", "") != original_speaker:
                target_speaker = entry.get("speaker", "").strip()

            if target_speaker and speaker_idx != -1:
                encoded_speaker = encode_game_text(target_speaker, encoding)
                if len(encoded_speaker) > SCR_SPEAKER_MAX_BYTES:
                    print(f"[SPEAKER TOO LONG] {json_path} offset=0x{pos:x}: "
                          f"{len(encoded_speaker)} bytes (max {SCR_SPEAKER_MAX_BYTES}); "
                          "keeping original speaker")
                else:
                    if len(header_tokens) >= 3:
                        header_part = (header_tokens[0] + separator + header_tokens[1]
                                       + separator + encoded_speaker + separator)
                    else:
                        header_part = header_tokens[0] + separator + encoded_speaker + separator

            target_text = entry.get("translation", "")
            if target_text.strip():
                # The engine's newline is the literal two-byte sequence "\n"; a real LF renders as "*".
                if "\n" in target_text or "\\n" in target_text:
                    target_text = target_text.replace("\r\n", "\\n").replace("\n", "\\n")
                    encoded_text = encode_game_text(target_text, encoding)
                else:
                    encoded_text = wrap_game_text(target_text, encoding, b"\\n")
                new_payload = (header_part + payload[start_quote:start_quote + 2]
                               + encoded_text + payload[end_quote:])
            else:
                new_payload = header_part + payload[start_quote:]
        else:
            new_payload = payload

        new_data.extend(SCR_OPCODE)
        new_data.extend(struct.pack("<I", len(new_payload)))
        new_data.extend(new_payload)
        if len(new_payload) != block_len:
            size_changes.append((payload_end, len(new_payload) - block_len))

        last_pos = payload_end
        offset = pos + 4

    def relocated(position):
        return position + sum(change for end, change in size_changes if end <= position)

    for start, end in code_ranges:
        for opcode in (b"\x02\x0f\x00", b"\x02\x12\x00", b"\x02\x13\x00"):
            pos = data.find(opcode, start, end)
            while pos != -1 and pos + 7 <= end:
                target = struct.unpack_from("<I", data, pos + 3)[0]
                if target < len(data) and not any(first <= target < last for first, last in payload_ranges):
                    struct.pack_into("<I", new_data, relocated(pos) + 3, relocated(target))
                pos = data.find(opcode, pos + 7, end)

    out = Path(output_scr_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(new_data)
    print(f"[SCR COMPILE] -> {out}")


def scr_export(src, out):
    paths = sorted(src.glob("*.scr"))
    if not paths:
        print(f"No .scr files in {src}")
    for p in paths:
        extract_dialogues(p, out / f"{p.stem}_dialogues.json")


def scr_compile(src, json_dir, out):
    json_paths = sorted(json_dir.glob("*_dialogues.json"))
    if not json_paths:
        print(f"No dialogue JSON files in {json_dir}")
    for jp in json_paths:
        name = jp.stem[:-len("_dialogues")]
        original = src / f"{name}.scr"
        if not original.is_file():
            print(f"[SKIP] missing source script: {original}")
            continue
        try:
            rebuild_scr(original, jp, out / f"{name}.scr")
        except ScrSourceMismatchError as exc:
            print(f"[SCR SKIP] {exc}")


# --------------------------------------------------------------------- DAT

def decode_game_text(raw):
    return "".join(
        TURKISH_BYTE_CHARS.get(b) or bytes((b,)).decode("cp1254", errors="replace")
        for b in raw
    )


def is_text_byte(value):
    return value in TURKISH_BYTE_CHARS or 0x20 <= value <= 0x7E


def extract_dat_strings(data):
    """Find NUL-terminated text runs inside the fixed-size records of a .dat."""
    strings = []
    index = 0
    while index < len(data):
        if not is_text_byte(data[index]):
            index += 1
            continue
        start = index
        while index < len(data) and is_text_byte(data[index]):
            index += 1
        if index >= len(data) or data[index] != 0x00:
            continue
        raw = data[start:index]
        if len(raw) >= DAT_TEXT_MIN_LEN and any(
            65 <= b <= 90 or 97 <= b <= 122 for b in raw
        ):
            strings.append((start, len(raw), decode_game_text(raw)))
        index += 1
    return strings


def dat_export(src, out):
    if src.is_dir():
        paths = sorted(p for p in src.glob("*.dat") if p.name.lower() not in FONT_DATS)
    else:
        paths = [src]
    if not paths:
        print(f"No .dat files in {src}")
    for p in paths:
        rows = extract_dat_strings(p.read_bytes())
        entries = [
            {
                "id": i,
                "offset": offset,
                "max_length": length,
                "original": text,
                "translation": "",
            }
            for i, (offset, length, text) in enumerate(rows, start=1)
        ]
        write_json(out / f"{p.stem}.json", entries)
        print(f"[DAT EXPORT] {p.name}: {len(entries)} strings")


def dat_translation_limit(raw, entry, seen_offsets, record_size, fields):
    offset = entry["offset"]
    original_length = entry["max_length"]
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError("invalid text offset")
    if not isinstance(original_length, int) or isinstance(original_length, bool) or original_length < 0:
        raise ValueError("invalid original length")
    if len(raw) % record_size:
        raise ValueError(f"file is not a whole number of {record_size}-byte records")
    limit = fields.get(offset % record_size)
    if limit is None or offset + record_size - offset % record_size > len(raw):
        raise ValueError("offset is not a supported text field")
    if offset in seen_offsets:
        raise ValueError("duplicate text field offset")
    seen_offsets.add(offset)
    if original_length > limit:
        raise ValueError("original length exceeds the supported text field limit")
    end = offset + original_length
    if raw[end] != 0 or decode_game_text(raw[offset:end]) != entry.get("original"):
        raise ValueError("original text does not match the source DAT")
    return limit


def is_item_marker(value):
    return value == b"None" or value.startswith(b"Reser")


def item_description_lines(encoded, width=TEXT_LINE_WIDTH):
    return sum(max(1, (len(line) + width - 1) // width)
               for line in encoded.split(b"\\n"))


def dat_compile(src, json_dir, out, item_field_capacities=False, dat_field_capacities=False):
    if json_dir.is_file():
        json_paths = [json_dir]
    elif json_dir.is_dir():
        json_paths = sorted(json_dir.glob("*.json"))
    else:
        raise FileNotFoundError(f"DAT JSON path does not exist: {json_dir}")
    errors = 0
    for jp in json_paths:
        original = src / f"{jp.stem}.dat"
        if not original.is_file():
            continue
        raw = bytearray(original.read_bytes())
        entries = json.loads(jp.read_text(encoding="utf-8"))
        file_errors = 0
        name = original.name.lower()
        item_fields = (item_field_capacities or dat_field_capacities) and name == "item.dat"
        field_layout = DAT_TEXT_FIELDS.get(name) if dat_field_capacities else None
        if item_fields and not dat_field_capacities:
            field_layout = (ITEM_RECORD_SIZE, ITEM_TEXT_LIMITS)
        seen_offsets = set()
        skipped_markers = 0
        clipped_descriptions = 0

        for e in entries:
            translation = e.get("translation", "")
            if not translation.strip():
                continue
            offset, limit = e["offset"], e["max_length"]
            encoded = encode_game_text(translation, "cp1254")
            layout = DAT_TEXT_FIELDS.get(name)
            is_description = (
                layout is not None and isinstance(offset, int)
                and (name, offset % layout[0]) in DAT_DESCRIPTION_FIELDS
            )
            if is_description and b"\\n" not in encoded and b"\n" not in encoded and b"\r" not in encoded:
                width = DAT_DESCRIPTION_WIDTHS.get((name, offset % layout[0]), TEXT_LINE_WIDTH)
                encoded = wrap_game_text(translation, "cp1254", None, width)
            if field_layout:
                try:
                    record_size, fields = field_layout
                    limit = dat_translation_limit(raw, e, seen_offsets, record_size, fields)
                    if b"\x00" in encoded:
                        raise ValueError("translation contains a NUL byte")
                    if b"\n" in encoded or b"\r" in encoded:
                        raise ValueError("use the literal sequence \\n for line breaks")
                    if item_fields and not dat_field_capacities and is_description and item_description_lines(encoded, DAT_DESCRIPTION_WIDTHS.get((name, offset % record_size), TEXT_LINE_WIDTH)) > 3:
                        raise ValueError("description exceeds the three-line display")
                    if dat_field_capacities and is_description and item_description_lines(encoded, DAT_DESCRIPTION_WIDTHS.get((name, offset % record_size), TEXT_LINE_WIDTH)) > 3:
                        clipped_descriptions += 1
                    if item_fields and offset % record_size == 0:
                        original_bytes = bytes(raw[offset:offset + e["max_length"]])
                        if is_item_marker(original_bytes) and encoded != original_bytes:
                            skipped_markers += 1
                            continue
                        if not is_item_marker(original_bytes) and is_item_marker(encoded):
                            raise ValueError("translation would create a reserved item marker")
                    if len(encoded) <= limit and len(encoded) > e["max_length"] and any(
                        raw[offset + e["max_length"]:offset + len(encoded) + 1]
                    ):
                        raise ValueError("extended field space is not empty")
                except ValueError as exc:
                    print(f"[DAT ERROR] {jp.name} id={e['id']} offset={offset}: {exc}")
                    file_errors += 1
                    continue
            if len(encoded) > limit:
                print(f"[TOO LONG] {jp.name} id={e['id']} offset=0x{offset:X}: "
                      f"{len(encoded)} > {limit} bytes: {translation!r}")
                file_errors += 1
                continue
            write_length = max(e["max_length"], len(encoded)) if field_layout else limit
            raw[offset:offset + write_length] = encoded.ljust(write_length, b"\x00")

        errors += file_errors
        if skipped_markers:
            print(f"[DAT RESERVED] {jp.name}: preserved {skipped_markers} special item "
                  "name(s); their translations were not applied")
        if clipped_descriptions:
            print(f"[DAT CLIPPED] {jp.name}: {clipped_descriptions} description(s) may "
                  "exceed the three-line display")
        if file_errors:
            print(f"[DAT SKIP] {jp.name}: {file_errors} overflowing string(s); not written")
            continue
        dest = out / original.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
        print(f"[DAT COMPILE] -> {dest}")
    return errors


# --------------------------------------------------------------------- CLI

def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("kind", choices=["scr", "dat"])
    parser.add_argument("action", choices=["export", "compile"])
    parser.add_argument("--src", type=Path, help="original .scr/.dat folder (or a single .dat for dat export)")
    parser.add_argument("--json", type=Path, help="translated JSON folder, or a JSON file for dat compile")
    parser.add_argument("--out", type=Path, help="output folder")
    parser.add_argument("--item-field-capacities", action="store_true",
                        help="use existing item.dat field capacity when compiling DAT JSON")
    parser.add_argument("--dat-field-capacities", action="store_true",
                        help="use existing item, magic, object and tech DAT field capacities")
    args = parser.parse_args()
    if (args.item_field_capacities or args.dat_field_capacities) and (args.kind != "dat" or args.action != "compile"):
        parser.error("field-capacity options require dat compile")
    if args.item_field_capacities and args.dat_field_capacities:
        parser.error("choose only one field-capacity option")

    sub = "Script" if args.kind == "scr" else "Data"
    export_dir = GAME_DIR / "Export" / ("Script" if args.kind == "scr" else "Dat")
    src = args.src or GAME_DIR / sub

    if args.action == "export":
        (scr_export if args.kind == "scr" else dat_export)(src, args.out or export_dir)
        return 0

    json_dir = args.json or export_dir
    out = args.out or export_dir
    if args.kind == "scr":
        scr_compile(src, json_dir, out)
        return 0
    return 1 if dat_compile(src, json_dir, out, args.item_field_capacities,
                            args.dat_field_capacities) else 0


if __name__ == "__main__":
    sys.exit(main())
