import json
import struct
from pathlib import Path

def extract_dialogues(scr_path, output_json):
    with open(scr_path, "rb") as f:
        data = f.read()

    dialogues = []
    opcode = b"\x07\x84\x03\x01"
    offset = 0

    while True:
        pos = data.find(opcode, offset)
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

                # Ayrıştır: \x81\x40 (Shift-JIS tam genişlikli boşluk)
                header_tokens = [t for t in header_part.split(b"\x81\x40") if t]

                voice_id = header_tokens[0].decode("cp932", errors="ignore") if len(header_tokens) > 0 else ""

                # 3 veya daha fazla token varsa 1. token ifade kodudur (#驚き2 gibi), 2. token konuşmacıdır.
                # 2 token varsa 1. token direkt konuşmacıdır.
                if len(header_tokens) >= 3:
                    speaker = header_tokens[2].decode("cp932", errors="ignore")
                elif len(header_tokens) == 2:
                    speaker = header_tokens[1].decode("cp932", errors="ignore")
                else:
                    speaker = ""

                # Shift-JIS özel simge baytlarını güvenli ASCII karakterlere dönüştürür
                SHIFT_JIS_FIXES = {
                    b"\x81\x60": b"~",   # Dalga işareti (Wave Dash / ~)
                    b"\x81\x65": b"'",   # Tek tırnak (Açılış)
                    b"\x81\x66": b"'",   # Tek tırnak (Kapanış)
                    b"\x81\xf4": b"~",   # Müzik notası (♪)
                    b"\x81\x63": b"...", # Üç nokta
                    b"\x81\x40": b" ",   # Tam genişlikli boşluk
                }

                for src_byte, tgt_byte in SHIFT_JIS_FIXES.items():
                    text_bytes = text_bytes.replace(src_byte, tgt_byte)

                dialogue_text = text_bytes.decode("latin1", errors="ignore")

                dialogues.append({
                    "id": len(dialogues) + 1,
                    "opcode_offset": hex(pos),
                    "text_offset": hex(payload_start + start_quote + 2),
                    "original_length": len(text_bytes),
                    "voice": voice_id,
                    "speaker": speaker,
                    "speaker_translation": "",
                    "original": dialogue_text,
                    "translation": ""
                })

        offset = pos + 4

    with open(output_json, "w", encoding="utf-8") as out:
        json.dump(dialogues, out, ensure_ascii=False, indent=2)

    print(f"Tamamlandi! {len(dialogues)} diyalog bulundu -> {output_json}")

def extract_all_scripts(script_dir, export_dir):
    export_dir.mkdir(parents=True, exist_ok=True)

    script_paths = sorted(script_dir.glob("*.scr"))
    if not script_paths:
        print(f"Script dosyasi bulunamadi: {script_dir}")
        return

    for scr_path in script_paths:
        output_json = export_dir / f"{scr_path.stem}_dialogues.json"
        extract_dialogues(scr_path, output_json)


if __name__ == "__main__":
    base_dir = Path(__file__).resolve().parent.parent
    extract_all_scripts(base_dir / "Script", base_dir / "Export" / "Script")