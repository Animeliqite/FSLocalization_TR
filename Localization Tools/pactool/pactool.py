from pathlib import Path
import struct
import sys

MAGIC = b"PAC_FILE\x00"
ENTRY_SIZE = 20
HEADER_SIZE = 13


def print_usage() -> None:
    print("usage:")
    print("  python pactool.py dump <pac_file> <member_name> [output_file]")
    print("  python pactool.py encode <input_pac> <output_pac> <replacement_file>")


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


def extract_member(archive_path: Path, member_name: str, output_path: Path) -> None:
    data = archive_path.read_bytes()
    entries = read_entries(data)
    wanted = member_name.encode("ascii")

    for index, (raw_name, stored_offset) in enumerate(entries):
        if raw_name.split(b"\x00", 1)[0] != wanted:
            continue
        start = stored_offset + 4
        end = entries[index + 1][1] + 4 if index + 1 < len(entries) else len(data)
        payload = data[start:end]
        if payload[:4] == b"IEL1":
            expected_size = struct.unpack_from("<I", payload, 4)[0]
            payload = decompress_iel1(payload[8:], expected_size)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(payload)
        print(f"[DUMP OK] {archive_path}:{member_name} -> {output_path}")
        return

    raise FileNotFoundError(f"member not found: {member_name}")


def encode_member(input_archive: Path, output_archive: Path, replacement_path: Path) -> None:
    original = input_archive.read_bytes()
    replacement = replacement_path.read_bytes()
    entries = read_entries(original)
    wanted = replacement_path.name.encode("ascii")

    target_index = next(
        (
            index
            for index, (raw_name, _) in enumerate(entries)
            if raw_name.split(b"\x00", 1)[0] == wanted
        ),
        None,
    )
    if target_index is None:
        raise FileNotFoundError(f"member not found: {wanted.decode('ascii')}")

    old_start = entries[target_index][1] + 4
    old_end = entries[target_index + 1][1] + 4 if target_index + 1 < len(entries) else len(original)
    delta = len(replacement) - (old_end - old_start)

    new_entries: list[tuple[bytes, int]] = []
    for index, (raw_name, stored_offset) in enumerate(entries):
        if index > target_index:
            stored_offset += delta
        new_entries.append((raw_name, stored_offset))

    output = bytearray(original[:HEADER_SIZE])
    for raw_name, stored_offset in new_entries:
        output.extend(raw_name)
        output.extend(struct.pack("<I", stored_offset))

    data_start = HEADER_SIZE + len(entries) * ENTRY_SIZE
    output.extend(original[data_start:old_start])
    output.extend(replacement)
    output.extend(original[old_end:])

    output_archive.parent.mkdir(parents=True, exist_ok=True)
    output_archive.write_bytes(output)
    print(f"[ENCODE OK] replaced {wanted.decode('ascii')} -> {output_archive}")


def main() -> int:
    if len(sys.argv) < 2:
        print_usage()
        return 1

    mode = sys.argv[1].lower()

    if mode == "dump":
        if len(sys.argv) not in (4, 5):
            print_usage()
            return 1
        archive_path = Path(sys.argv[2])
        member_name = sys.argv[3]
        output_path = Path(sys.argv[4]) if len(sys.argv) == 5 else Path(member_name)
        extract_member(archive_path, member_name, output_path)
        return 0

    if mode == "encode":
        if len(sys.argv) != 5:
            print_usage()
            return 1
        encode_member(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
        return 0

    print_usage()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
