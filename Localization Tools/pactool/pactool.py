from pathlib import Path
import struct
import sys

MAGIC = b"PAC_FILE\x00"
ENTRY_SIZE = 20
HEADER_SIZE = 13


def print_usage() -> None:
    print("usage:")
    print("  python pactool.py dump <pac_file> <member_name> [output_file]")
    print("  python pactool.py dump <pac_file> [--output-dir <directory>] [--replace_existing_bmps]")
    print("  python pactool.py encode <input_pac> <output_pac> [replacement_file_or_directory]")


def decompress_iel1(data: bytes, expected_size: int) -> bytes:
    output = bytearray()
    window = bytearray(0x1000)
    control = 0
    control_bits = 0
    source = 0
    window_position = 0xFEE

    while len(output) < expected_size and source < len(data):
        if control_bits == 0:
            control = data[source] | 0xFF00
            source += 1
            control_bits = 8

        value = data[source]
        source += 1
        if control & 1:
            output.append(value)
            window[window_position & 0xFFF] = value
            window_position += 1
        else:
            if source >= len(data):
                break
            next_value = data[source]
            source += 1
            combined = value | ((next_value & 0xF0) << 4)
            count = (next_value & 0x0F) + 3
            for _ in range(count):
                copied = window[combined & 0xFFF]
                output.append(copied)
                window[window_position & 0xFFF] = copied
                window_position += 1
                combined += 1
                if len(output) >= expected_size:
                    break

        control >>= 1
        control_bits -= 1

    if len(output) != expected_size:
        raise ValueError(f"decompressed {len(output)} bytes, expected {expected_size}")
    return bytes(output)


def read_entries(data: bytes) -> list[tuple[bytes, int]]:
    if data[:9] != MAGIC:
        raise ValueError("not a PAC_FILE archive")
    file_count = struct.unpack_from("<I", data, 9)[0]
    entries: list[tuple[bytes, int]] = []
    for index in range(file_count):
        entry_offset = HEADER_SIZE + index * ENTRY_SIZE
        raw_name = data[entry_offset:entry_offset + 16]
        stored_offset = struct.unpack_from("<I", data, entry_offset + 16)[0]
        entries.append((raw_name, stored_offset))
    return entries


def member_payload(data: bytes, entries: list[tuple[bytes, int]], index: int) -> bytes:
    start = entries[index][1] + 4
    end = entries[index + 1][1] + 4 if index + 1 < len(entries) else len(data)
    payload = data[start:end]
    if payload[:4] == b"IEL1":
        expected_size = struct.unpack_from("<I", payload, 4)[0]
        payload = decompress_iel1(payload[8:], expected_size)
    return payload


def extract_member(archive_path: Path, member_name: str, output_path: Path) -> None:
    data = archive_path.read_bytes()
    entries = read_entries(data)
    wanted = member_name.encode("ascii")
    for index, (raw_name, _) in enumerate(entries):
        if raw_name.split(b"\x00", 1)[0] != wanted:
            continue
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(member_payload(data, entries, index))
        print(f"[DUMP OK] {archive_path}:{member_name} -> {output_path}")
        return

    raise FileNotFoundError(f"member not found: {member_name}")


def bitmap_members(entries: list[tuple[bytes, int]]) -> list[tuple[int, str]]:
    members = []
    seen = set()
    for index, (raw_name, _) in enumerate(entries):
        name = raw_name.split(b"\x00", 1)[0]
        if not name.lower().endswith(b".bmp"):
            continue
        decoded = name.decode("ascii")
        if Path(decoded).name != decoded or "/" in decoded or "\\" in decoded:
            raise ValueError(f"invalid bitmap member name: {decoded}")
        if decoded.casefold() in seen:
            raise ValueError(f"duplicate bitmap member name: {decoded}")
        seen.add(decoded.casefold())
        members.append((index, decoded))
    return members


def extract_bitmaps(archive_path: Path, output_dir: Path, replace_existing: bool = False) -> None:
    data = archive_path.read_bytes()
    entries = read_entries(data)
    members = bitmap_members(entries)
    output_dir.mkdir(parents=True, exist_ok=True)
    extracted = 0
    for index, name in members:
        output_path = output_dir / name
        if not replace_existing and output_path.exists():
            if not output_path.is_file():
                raise FileExistsError(f"bitmap destination is not a file: {output_path}")
            print(f"[DUMP SKIP] file already exists: {output_path}")
            continue
        payload = member_payload(data, entries, index)
        if replace_existing:
            output_path.write_bytes(payload)
        else:
            try:
                with output_path.open("xb") as output_file:
                    output_file.write(payload)
            except FileExistsError:
                print(f"[DUMP SKIP] file already exists: {output_path}")
                continue
        extracted += 1
        print(f"[DUMP OK] {archive_path}:{name} -> {output_path}")
    print(f"[DUMP OK] extracted {extracted} bitmap(s); skipped {len(members) - extracted}")


def write_replacements(
    original: bytes, entries: list[tuple[bytes, int]], replacements: dict[int, bytes],
    output_archive: Path,
) -> None:
    output = bytearray(original[:HEADER_SIZE])
    delta = 0
    for index, (raw_name, stored_offset) in enumerate(entries):
        output.extend(raw_name)
        output.extend(struct.pack("<I", stored_offset + delta))
        if index in replacements:
            end = entries[index + 1][1] + 4 if index + 1 < len(entries) else len(original)
            delta += len(replacements[index]) - (end - (stored_offset + 4))

    data_start = HEADER_SIZE + len(entries) * ENTRY_SIZE
    first_start = entries[0][1] + 4 if entries else len(original)
    output.extend(original[data_start:first_start])
    for index, (_, stored_offset) in enumerate(entries):
        end = entries[index + 1][1] + 4 if index + 1 < len(entries) else len(original)
        if index in replacements:
            output.extend(replacements[index])
        else:
            output.extend(original[stored_offset + 4:end])
    output_archive.parent.mkdir(parents=True, exist_ok=True)
    output_archive.write_bytes(output)


def encode_member(input_archive: Path, output_archive: Path, replacement_path: Path) -> None:
    original = input_archive.read_bytes()
    replacement = replacement_path.read_bytes()
    entries = read_entries(original)
    wanted = replacement_path.name.encode("ascii")
    target_index = next(
        (index for index, (raw_name, _) in enumerate(entries)
         if raw_name.split(b"\x00", 1)[0] == wanted),
        None,
    )
    if target_index is None:
        raise FileNotFoundError(f"member not found: {wanted.decode('ascii')}")
    write_replacements(original, entries, {target_index: replacement}, output_archive)
    print(f"[ENCODE OK] replaced {wanted.decode('ascii')} -> {output_archive}")


def encode_bitmaps(input_archive: Path, output_archive: Path, replacement_dir: Path) -> None:
    if not replacement_dir.is_dir():
        raise NotADirectoryError(f"replacement directory not found: {replacement_dir}")
    original = input_archive.read_bytes()
    entries = read_entries(original)
    replacements = {
        index: path.read_bytes()
        for index, name in bitmap_members(entries)
        for path in [replacement_dir / name]
        if path.is_file()
    }
    if not replacements:
        raise FileNotFoundError(f"no matching bitmap replacements found in: {replacement_dir}")
    write_replacements(original, entries, replacements, output_archive)
    print(f"[ENCODE OK] replaced {len(replacements)} bitmap(s) -> {output_archive}")


def main() -> int:
    if len(sys.argv) < 2:
        print_usage()
        return 1

    mode = sys.argv[1].lower()

    if mode == "dump":
        if len(sys.argv) < 3:
            print_usage()
            return 1
        args = sys.argv[3:]
        replace_existing = "--replace_existing_bmps" in args
        if replace_existing:
            args = [arg for arg in args if arg != "--replace_existing_bmps"]
        if not args or (len(args) == 2 and args[0] == "--output-dir"):
            output_dir = Path(args[1]) if args else Path(".")
            extract_bitmaps(Path(sys.argv[2]), output_dir, replace_existing)
            return 0
        if replace_existing or len(args) not in (1, 2) or args[0].startswith("--"):
            print_usage()
            return 1
        archive_path = Path(sys.argv[2])
        member_name = args[0]
        output_path = Path(args[1]) if len(args) == 2 else Path(member_name)
        extract_member(archive_path, member_name, output_path)
        return 0

    if mode == "encode":
        if len(sys.argv) not in (4, 5):
            print_usage()
            return 1
        replacement_path = Path(sys.argv[4]) if len(sys.argv) == 5 else Path(".")
        if replacement_path.is_dir():
            encode_bitmaps(Path(sys.argv[2]), Path(sys.argv[3]), replacement_path)
        else:
            encode_member(Path(sys.argv[2]), Path(sys.argv[3]), replacement_path)
        return 0

    print_usage()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
