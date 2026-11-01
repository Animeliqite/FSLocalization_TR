from pathlib import Path
import csv
import sys

TEXT_MIN_LEN = 3
FILE_ENCODING = "cp1254"

# fsencode's custom Turkish byte slots used by this project.
TURKISH_CHARACTERS = "\u00e7\u0131\u00fc\u00f6\u015f\u011f\u00c7\u0130\u00dc\u00d6\u015e\u011e"
PROJECT_TURKISH_BYTES = (0x80, *range(0x82, 0x8D))
PROJECT_TURKISH_DECODE = dict(zip(PROJECT_TURKISH_BYTES, TURKISH_CHARACTERS))
PROJECT_TURKISH_ENCODE = {value: key for key, value in PROJECT_TURKISH_DECODE.items()}


def print_usage() -> None:
    print("usage:")
    print("  python dattool.py dump [input_dat_or_dir] [output_dir]")
    print("  python dattool.py encode <input_dat> <tsv_file> <output_dat>")


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_data_dir() -> Path:
    return project_root() / "Farland Symphony" / "Data"


def default_export_dir() -> Path:
    return project_root() / "Exported Data" / "Dat"


def encode_game_text(value: str) -> bytes:
    output = bytearray()
    for ch in value:
        replacement = PROJECT_TURKISH_ENCODE.get(ch)
        if replacement is not None:
            output.append(replacement)
            continue
        output.extend(ch.encode(FILE_ENCODING, errors="replace"))
    return bytes(output)


def decode_game_text(raw: bytes) -> str:
    chars: list[str] = []
    for byte in raw:
        replacement = PROJECT_TURKISH_DECODE.get(byte)
        if replacement is not None:
            chars.append(replacement)
            continue
        chars.append(bytes((byte,)).decode(FILE_ENCODING, errors="replace"))
    return "".join(chars)


def is_text_byte(value: int) -> bool:
    return value in PROJECT_TURKISH_DECODE or 0x20 <= value <= 0x7E


def looks_like_localizable_string(raw: bytes) -> bool:
    if len(raw) < TEXT_MIN_LEN:
        return False
    if not any((65 <= b <= 90) or (97 <= b <= 122) for b in raw):
        return False
    return True


def extract_strings(data: bytes) -> list[tuple[int, int, str]]:
    strings: list[tuple[int, int, str]] = []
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
        if looks_like_localizable_string(raw):
            strings.append((start, len(raw), decode_game_text(raw)))

        index += 1

    return strings


def dat_inputs_from(arg: str | None) -> list[Path]:
    if arg is None:
        input_dir = default_data_dir()
        return sorted(
            path
            for path in input_dir.glob("*.dat")
            if path.name.lower() not in {"fnt12x12.dat", "fnt16x16.dat", "fnt18x18.dat", "fnt20x20.dat"}
        )

    source = Path(arg)
    if source.is_dir():
        return sorted(
            path
            for path in source.glob("*.dat")
            if not path.name.lower().startswith("fnt")
        )

    return [source]


def dump_file(input_dat: Path, output_dir: Path) -> Path:
    data = input_dat.read_bytes()
    rows = extract_strings(data)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_tsv = output_dir / f"{input_dat.stem}.tsv"

    with output_tsv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(["offset", "length", "original", "translation"])
        for offset, length, text in rows:
            writer.writerow([offset, length, text, text])

    print(f"[DUMP OK] {input_dat} -> {output_tsv} ({len(rows)} strings)")
    return output_tsv


def read_translation_rows(tsv_path: Path) -> list[dict[str, str]]:
    with tsv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        required = {"offset", "length", "original", "translation"}
        if reader.fieldnames is None or set(reader.fieldnames) < required:
            raise ValueError("TSV must contain: offset, length, original, translation")
        return [row for row in reader]


def encode_file(input_dat: Path, tsv_path: Path, output_dat: Path) -> None:
    raw = bytearray(input_dat.read_bytes())
    rows = read_translation_rows(tsv_path)

    for line_no, row in enumerate(rows, start=2):
        offset = int(row["offset"])
        length = int(row["length"])
        original_text = row["original"]
        translation = row["translation"]

        current_slice = bytes(raw[offset:offset + length])
        current_text = decode_game_text(current_slice)
        if current_text != original_text:
            print(
                f"[WARN] line {line_no}: original mismatch at 0x{offset:X} "
                f"(file='{current_text}', tsv='{original_text}')"
            )

        encoded = encode_game_text(translation)
        if len(encoded) > length:
            raise ValueError(
                f"line {line_no}: translation too long at 0x{offset:X} "
                f"({len(encoded)} > {length})"
            )

        raw[offset:offset + length] = encoded.ljust(length, b"\x00")

    output_dat.parent.mkdir(parents=True, exist_ok=True)
    output_dat.write_bytes(raw)
    print(f"[ENCODE OK] {input_dat} + {tsv_path} -> {output_dat}")


def main() -> int:
    if len(sys.argv) < 2:
        print_usage()
        return 1

    mode = sys.argv[1].lower()

    if mode == "dump":
        source_arg = sys.argv[2] if len(sys.argv) >= 3 else None
        output_dir = Path(sys.argv[3]) if len(sys.argv) >= 4 else default_export_dir()
        targets = dat_inputs_from(source_arg)
        if not targets:
            raise FileNotFoundError("No .dat files found to dump")
        for path in targets:
            dump_file(path, output_dir)
        return 0

    if mode == "encode":
        if len(sys.argv) != 5:
            print_usage()
            return 1
        encode_file(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
        return 0

    print_usage()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
