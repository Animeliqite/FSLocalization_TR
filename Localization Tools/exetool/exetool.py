from pathlib import Path
import json
import re
import struct
import sys

# Same slots as fstool: the font maps the free single-byte range 0xA0-0xAB to these glyphs.
TURKISH_CHAR_ORDER = "çıüöşğÇİÜÖŞĞ"
TURKISH_ENCODE = {ch: 0xA0 + i for i, ch in enumerate(TURKISH_CHAR_ORDER)}

# Regions of the exe's data section that hold game text (CRT and import tables in between are skipped).
REGIONS = ((0x60000, 0x77000), (0x8A000, 0x93000), (0x97000, 0x97B00))
STRING_PATTERN = re.compile(rb"[\x20-\x7e\n\r\t\x80-\xfc]{3,}")
TEXT_PATTERN = re.compile(r"[A-Za-z]{3,}")
FILE_NAME_PATTERN = re.compile(r"^(?:[\w%.]+[\\/])*[\w%]+\.(wav|ass|bmp|dat|pac|scr|mpg|ini|txt)$|^wav\\%s$", re.IGNORECASE)
SECTION_NAME = b".trk\x00\x00\x00\x00"
# Characters the game stores as Shift-JIS two-byte sequences.
SJIS_CHARACTERS = "\u201c\u201d\u2018\u2019"
# Fixed-size labels used for the selected location at the bottom of the map.
MAP_LABEL_START = 0x8D458
MAP_LABEL_END = 0x8D658
MAP_LABEL_SIZE = 32
# The item-add routine compares these strings; None is also displayed elsewhere.
ITEM_MARKERS = {
    # 0x66720: (b"Reserve", 0x129D1),
    0x66728: (b"None", 0x129BF),
}


def print_usage() -> None:
    print("usage:")
    print("  python exetool.py dump <original_exe> [output_json]")
    print("  python exetool.py encode <original_exe> <json_file> <output_exe>")


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def encode_text(value: str) -> bytes:
    output = bytearray()
    for ch in value:
        slot = TURKISH_ENCODE.get(ch)
        if slot is not None:
            output.append(slot)
        elif ch in SJIS_CHARACTERS:
            output.extend(ch.encode("cp932"))
        else:
            output.extend(ch.encode("cp1254", errors="replace"))
    return bytes(output)


def dump(exe_path: Path, output_json: Path) -> None:
    data = exe_path.read_bytes()
    rows = []
    for start, stop in REGIONS:
        for match in STRING_PATTERN.finditer(data, start, stop):
            try:
                text = match.group().decode("cp932")
            except UnicodeDecodeError:
                continue
            if not TEXT_PATTERN.search(text) or FILE_NAME_PATTERN.match(text):
                continue
            end = match.end()
            while end < len(data) and data[end] == 0:
                end += 1
            rows.append({"offset": match.start(), "maxBytes": end - match.start() - 1, "text": text})
    if output_json.exists():
        # Existing rows may hold translations, so they win over freshly dumped text.
        merged = {row["offset"]: row for row in rows}
        merged.update({row["offset"]: row for row in json.loads(output_json.read_text(encoding="utf-8"))})
        rows = [merged[offset] for offset in sorted(merged)]
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"dumped {len(rows)} strings to {output_json}")


def align(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


class PeImage:
    def __init__(self, data: bytes) -> None:
        self.pe = struct.unpack_from("<I", data, 0x3C)[0]
        self.section_count = struct.unpack_from("<H", data, self.pe + 6)[0]
        optional_size = struct.unpack_from("<H", data, self.pe + 20)[0]
        self.optional = self.pe + 24
        self.image_base = struct.unpack_from("<I", data, self.optional + 28)[0]
        self.section_alignment = struct.unpack_from("<I", data, self.optional + 32)[0]
        self.file_alignment = struct.unpack_from("<I", data, self.optional + 36)[0]
        self.size_of_image = struct.unpack_from("<I", data, self.optional + 56)[0]
        self.table = self.optional + optional_size
        self.sections = []
        for i in range(self.section_count):
            name, vsize, va, rsize, raw = struct.unpack_from("<8sIIII", data, self.table + i * 40)
            self.sections.append((vsize, va, rsize, raw))

    def offset_to_va(self, offset: int) -> int:
        for vsize, va, rsize, raw in self.sections:
            if raw <= offset < raw + rsize:
                return self.image_base + va + offset - raw
        raise ValueError(f"offset 0x{offset:X} is not inside a section")


def find_references(data: bytes, va: int) -> list[int]:
    needle = struct.pack("<I", va)
    hits = []
    index = data.find(needle)
    while index >= 0:
        hits.append(index)
        index = data.find(needle, index + 1)
    return hits


def add_section(data: bytearray, pe: PeImage, payload: bytes) -> int:
    """Appends a readable section holding payload and returns its virtual address."""
    entry = pe.table + pe.section_count * 40
    if any(data[entry:entry + 40]) or entry + 40 > pe.sections[0][3]:
        raise ValueError("no room for another section header")
    raw_offset = align(len(data), pe.file_alignment)
    data.extend(b"\x00" * (raw_offset - len(data)))
    raw_size = align(len(payload), pe.file_alignment)
    new_va = align(pe.size_of_image, pe.section_alignment)
    data.extend(payload + b"\x00" * (raw_size - len(payload)))
    struct.pack_into("<8sIIIIIIHHI", data, entry, SECTION_NAME, len(payload), new_va, raw_size, raw_offset,
                     0, 0, 0, 0, 0x40000040)
    struct.pack_into("<H", data, pe.pe + 6, pe.section_count + 1)
    struct.pack_into("<I", data, pe.optional + 56, new_va + align(len(payload), pe.section_alignment))
    return pe.image_base + new_va


def encode(exe_path: Path, json_path: Path, output_exe: Path) -> int:
    original = exe_path.read_bytes()
    data = bytearray(original)
    pe = PeImage(original)
    rows = json.loads(json_path.read_text(encoding="utf-8"))
    in_place = []
    moved = []
    errors = 0
    for row in rows:
        offset, limit = row["offset"], row["maxBytes"]
        raw = encode_text(row["text"])
        if offset in ITEM_MARKERS:
            marker, comparison_ref = ITEM_MARKERS[offset]
            va = pe.offset_to_va(offset)
            if (original[offset:offset + len(marker) + 1] != marker + b"\x00"
                    or original[comparison_ref - 1] != 0xBE
                    or original[comparison_ref:comparison_ref + 4] != struct.pack("<I", va)):
                print(f"item marker source mismatch: 0x{offset:X}; use the original English executable")
                errors += 1
                continue
            if raw != marker:
                references = [ref for ref in find_references(original, va) if ref != comparison_ref]
                if references:
                    moved.append((offset, limit, raw, references))
                elif marker == b"None":
                    print("item marker source mismatch: None display references not found")
                    errors += 1
                else:
                    print(f"preserved item marker without display references: 0x{offset:X} {marker.decode()}")
            continue
        if MAP_LABEL_START <= offset < MAP_LABEL_END and (offset - MAP_LABEL_START) % MAP_LABEL_SIZE == 0:
            if len(raw) % 2:
                raw += b" "
            if len(raw) > min(limit, MAP_LABEL_SIZE - 1):
                print(f"map label too long after padding: 0x{offset:X} {len(raw)}/{min(limit, MAP_LABEL_SIZE - 1)} bytes: {row['text']}")
                errors += 1
                continue
        if len(raw) <= limit:
            in_place.append((offset, limit, raw))
            continue
        references = find_references(original, pe.offset_to_va(offset))
        if not references:
            print(f"too long and no pointer found: 0x{offset:X} {len(raw)}/{limit} bytes: {row['text']}")
            errors += 1
            continue
        moved.append((offset, limit, raw, references))
    if errors:
        print(f"{errors} string(s) cannot be patched; nothing written")
        return 1
    for offset, limit, raw in in_place:
        data[offset:offset + limit + 1] = raw + b"\x00" * (limit + 1 - len(raw))
    if moved:
        payload = bytearray()
        positions = []
        for offset, limit, raw, references in moved:
            positions.append(len(payload))
            payload.extend(raw + b"\x00")
        base_va = add_section(data, pe, bytes(payload))
        for (offset, limit, raw, references), position in zip(moved, positions):
            for reference in references:
                struct.pack_into("<I", data, reference, base_va + position)
    output_exe.write_bytes(data)
    print(f"patched {len(in_place)} strings in place, relocated {len(moved)} to the {SECTION_NAME.decode().strip(chr(0))} section: {output_exe}")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "dump":
        output = Path(args[2]) if len(args) > 2 else project_root() / "Exported Data" / "Exe" / "exe_strings.json"
        dump(Path(args[1]), output)
        return 0
    if len(args) == 4 and args[0] == "encode":
        return encode(Path(args[1]), Path(args[2]), Path(args[3]))
    print_usage()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
