"""Farland Symphony localization tool: .scr dialogues and .dat strings <-> JSON.

usage:
  python fstool.py scr export  [--src DIR] [--out DIR]
  python fstool.py scr compile [--src DIR] [--json DIR] [--out DIR]
  python fstool.py dat export  [--src DIR_OR_FILE] [--out DIR]
  python fstool.py dat compile [--src DIR] [--json DIR] [--out DIR]

Defaults are relative to "Farland Symphony": Script/Data -> Export/Script|Dat.
"""
import argparse
import json
import struct
import sys
from pathlib import Path

GAME_DIR = Path(__file__).resolve().parents[2] / "Farland Symphony"

# 12 Turkish characters fit the free Shift-JIS single-byte range 0xA0-0xAB.
TURKISH_CHAR_ORDER = "çıüöşğÇİÜÖŞĞ"
TURKISH_GLYPH_BYTES = dict(
    zip(TURKISH_CHAR_ORDER, (bytes((v,)) for v in range(0xA0, 0xAC)))
)
TURKISH_BYTE_CHARS = {b[0]: c for c, b in TURKISH_GLYPH_BYTES.items()}

SCR_OPCODE = b"\x07\x84\x03\x01"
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


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)


# --------------------------------------------------------------------- SCR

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
            start_quote = payload.find(b"\x81\x67")
            end_quote = payload.rfind(b"\x81\x68")

            if start_quote != -1 and end_quote != -1 and end_quote > start_quote:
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

    write_json(output_json, dialogues)
    print(f"[SCR EXPORT] {len(dialogues)} dialogues -> {output_json}")


def rebuild_scr(original_scr_path, json_path, output_scr_path, encoding="cp932"):
    data = Path(original_scr_path).read_bytes()
    with open(json_path, "r", encoding="utf-8") as f:
        dialogues = json.load(f)

    new_data = bytearray()
    last_pos = 0
    diag_map = {int(d["opcode_offset"], 16): d for d in dialogues}

    offset = 0
    while True:
        pos = data.find(SCR_OPCODE, offset)
        if pos == -1:
            new_data.extend(data[last_pos:])
            break

        new_data.extend(data[last_pos:pos])

        length_offset = pos + 4
        (block_len,) = struct.unpack("<I", data[length_offset:length_offset + 4])
        payload_start = length_offset + 4
        payload_end = payload_start + block_len
        payload = data[payload_start:payload_end]

        if pos in diag_map:
            entry = diag_map[pos]
            start_quote = payload.find(b"\x81\x67")
            end_quote = payload.rfind(b"\x81\x68")
            if start_quote == -1 or end_quote == -1:
                raise ValueError(f"dialogue at 0x{pos:x} has invalid text markers")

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
                if len(header_tokens) >= 3:
                    header_part = (header_tokens[0] + separator + header_tokens[1]
                                   + separator + encoded_speaker + separator)
                else:
                    header_part = header_tokens[0] + separator + encoded_speaker + separator

            target_text = entry.get("translation", "")
            if target_text.strip():
                target_text = target_text.replace("\r\n", "\\n").replace("\n", "\\n")
                # The engine's newline is the literal two-byte sequence "\n"; a real LF renders as "*".
                new_payload = (header_part + b"\x81\x67"
                               + encode_game_text(target_text, encoding) + payload[end_quote:])
            else:
                new_payload = header_part + payload[start_quote:]
        else:
            new_payload = payload

        new_data.extend(SCR_OPCODE)
        new_data.extend(struct.pack("<I", len(new_payload)))
        new_data.extend(new_payload)

        last_pos = payload_end
        offset = pos + 4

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
        rebuild_scr(original, jp, out / f"{name}.scr")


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


def dat_compile(src, json_dir, out):
    json_paths = sorted(json_dir.glob("*.json"))
    errors = 0
    for jp in json_paths:
        original = src / f"{jp.stem}.dat"
        if not original.is_file():
            continue
        raw = bytearray(original.read_bytes())
        entries = json.loads(jp.read_text(encoding="utf-8"))
        file_errors = 0

        for e in entries:
            translation = e.get("translation", "")
            if not translation.strip():
                continue
            offset, limit = e["offset"], e["max_length"]
            encoded = encode_game_text(translation, "cp1254")
            if len(encoded) > limit:
                print(f"[TOO LONG] {jp.name} id={e['id']} offset=0x{offset:X}: "
                      f"{len(encoded)} > {limit} bytes: {translation!r}")
                file_errors += 1
                continue
            raw[offset:offset + limit] = encoded.ljust(limit, b"\x00")

        errors += file_errors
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
    parser.add_argument("--json", type=Path, help="folder with translated JSON (compile)")
    parser.add_argument("--out", type=Path, help="output folder")
    args = parser.parse_args()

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
    return 1 if dat_compile(src, json_dir, out) else 0


if __name__ == "__main__":
    sys.exit(main())
