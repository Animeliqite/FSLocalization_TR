import json
import struct
from pathlib import Path

# Shift-JIS ANK aralığı 0xA0 ile başlıyor.
# 12 Türkçe karakter 0xA0 - 0xAB bayt aralığına tam oturur:
TURKISH_CHAR_ORDER = "çıüöşğÇİÜÖŞĞ"
TURKISH_SLOT_BYTES = tuple(range(0xA0, 0xAC))  # 0xA0, 0xA1, ..., 0xAB

TURKISH_GLYPH_BYTES = dict(
    zip(TURKISH_CHAR_ORDER, (bytes((val,)) for val in TURKISH_SLOT_BYTES))
)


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


def rebuild_scr(original_scr_path, json_path, output_scr_path, encoding="cp932"):
    with open(original_scr_path, "rb") as f:
        data = f.read()

    with open(json_path, "r", encoding="utf-8") as f:
        dialogues = json.load(f)

    opcode = b"\x07\x84\x03\x01"
    new_data = bytearray()
    last_pos = 0
    diag_map = {int(d["opcode_offset"], 16): d for d in dialogues}

    offset = 0
    while True:
        pos = data.find(opcode, offset)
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

            if start_quote != -1 and end_quote != -1:
                header_part = payload[:start_quote]
                separator = b"\x81\x40"
                header_tokens = [t for t in header_part.split(separator) if t]

                speaker_idx = (
                    2 if len(header_tokens) >= 3 else (1 if len(header_tokens) == 2 else -1)
                )

                original_speaker = (
                    header_tokens[speaker_idx].decode("cp932", errors="ignore")
                    if speaker_idx != -1
                    else ""
                )

                target_speaker = entry.get("speaker_translation", "").strip()
                if not target_speaker and entry.get("speaker", "") != original_speaker:
                    target_speaker = entry.get("speaker", "").strip()

                if target_speaker and speaker_idx != -1:
                    encoded_speaker = encode_game_text(target_speaker, encoding)
                    if len(header_tokens) >= 3:
                        header_part = (
                            header_tokens[0]
                            + separator
                            + header_tokens[1]
                            + separator
                            + encoded_speaker
                            + separator
                        )
                    else:
                        header_part = (
                            header_tokens[0]
                            + separator
                            + encoded_speaker
                            + separator
                        )

                target_text = entry.get("translation", "")
                if target_text.strip():
                    target_text = target_text.replace("\\n", "\n")
                    encoded_text = encode_game_text(target_text, encoding)
                    new_payload = header_part + b"\x81\x67" + encoded_text + payload[end_quote:]
                else:
                    new_payload = header_part + payload[start_quote:]
            else:
                raise ValueError(f"dialogue at 0x{pos:x} has invalid text markers")
        else:
            new_payload = payload

        new_data.extend(opcode)
        new_data.extend(struct.pack("<I", len(new_payload)))
        new_data.extend(new_payload)

        last_pos = payload_end
        offset = pos + 4

    with open(output_scr_path, "wb") as f:
        f.write(new_data)

    print(f"Yeniden derleme basarili -> {output_scr_path}")


def compile_all_scripts(export_dir, script_dir):
    json_paths = sorted(export_dir.glob("*_dialogues.json"))
    if not json_paths:
        print(f"Diyalog JSON dosyasi bulunamadi: {export_dir}")
        return

    for json_path in json_paths:
        script_name = f"{json_path.stem[:-len('_dialogues')]}.scr"
        script_path = script_dir / script_name
        if not script_path.is_file():
            print(f"Kaynak script bulunamadi, atlandi: {script_path}")
            continue

        output_path = export_dir / f"{script_path.stem}.scr"
        rebuild_scr(script_path, json_path, output_path)


if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent.parent
    compile_all_scripts(base_dir / "Export" / "Script", base_dir / "Script")