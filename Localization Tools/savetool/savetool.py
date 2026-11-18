"""Inspect and edit Farland Symphony saves without overwriting the source."""

import argparse
import struct
import sys
from pathlib import Path

SAVE_SIZE = 0x3050
COUNT_OFFSET = 0x1C0C
RECORDS_OFFSET = 0x1C10
RECORD_SIZE = 0xA8
MAX_RECORDS = 8
NAME_OFFSET = 8
NAME_SIZE = 32

# Offsets within a character record; values are signed little-endian shorts.
FIELDS = {
    "level": (0x28, 1, 99),
    "max-hp": (0x2C, 1, 999),
    "str": (0x36, 1, 99),
    "con": (0x38, 1, 99),
    "dex": (0x3A, 1, 99),
    "int": (0x3C, 1, 99),
    "luk": (0x3E, 1, 99),
}
HP_OFFSET = 0x2A


def read_save(path: Path) -> bytearray:
    data = bytearray(path.read_bytes())
    if len(data) != SAVE_SIZE:
        raise ValueError(f"{path}: expected {SAVE_SIZE} bytes, got {len(data)}")
    if struct.unpack_from("<I", data, 8)[0] != 1:
        raise ValueError(f"{path}: unsupported or inactive save header")
    if data[COUNT_OFFSET] > MAX_RECORDS:
        raise ValueError(f"{path}: invalid character count {data[COUNT_OFFSET]}")
    return data


def character_offset(data: bytearray, index: int) -> int:
    count = data[COUNT_OFFSET]
    if not 0 <= index < count:
        raise ValueError(f"character index {index} is outside 0..{count - 1}")
    return RECORDS_OFFSET + index * RECORD_SIZE


def character_name(data: bytearray, offset: int) -> str:
    raw = bytes(data[offset + NAME_OFFSET:offset + NAME_OFFSET + NAME_SIZE])
    return raw.split(b"\0", 1)[0].decode("cp932", errors="backslashreplace")


def read_short(data: bytearray, offset: int) -> int:
    return struct.unpack_from("<h", data, offset)[0]


def show(data: bytearray) -> None:
    for index in range(data[COUNT_OFFSET]):
        base = character_offset(data, index)
        values = {name: read_short(data, base + offset) for name, (offset, _, _) in FIELDS.items()}
        print(
            f"[{index}] {character_name(data, base)}: "
            f"LV {values['level']}, HP {read_short(data, base + HP_OFFSET)}/{values['max-hp']}, "
            + ", ".join(f"{name.upper()} {values[name]}" for name in ("str", "con", "dex", "int", "luk"))
        )


def edit(data: bytearray, index: int, changes: dict[str, int]) -> None:
    base = character_offset(data, index)
    if not changes:
        raise ValueError("specify at least one stat to change")
    for name, value in changes.items():
        if name not in FIELDS:
            raise ValueError(f"unknown field: {name}")
        _, low, high = FIELDS[name]
        if not low <= value <= high:
            raise ValueError(f"{name} must be between {low} and {high}")
    for name, value in changes.items():
        struct.pack_into("<h", data, base + FIELDS[name][0], value)
        if name == "max-hp":
            struct.pack_into("<h", data, base + HP_OFFSET, value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    show_parser = commands.add_parser("show", help="show character stats")
    show_parser.add_argument("save", type=Path)
    edit_parser = commands.add_parser("edit", help="write a new save file")
    edit_parser.add_argument("save", type=Path)
    edit_parser.add_argument("output", type=Path, help="new file; existing files are never overwritten")
    edit_parser.add_argument("--character", type=int, required=True, help="zero-based index from show")
    for name in FIELDS:
        edit_parser.add_argument(f"--{name}", type=int)
    args = parser.parse_args()
    try:
        data = read_save(args.save)
        if args.command == "show":
            show(data)
        else:
            changes = {
                name: value
                for name in FIELDS
                if (value := getattr(args, name.replace("-", "_"))) is not None
            }
            edit(data, args.character, changes)
            with args.output.open("xb") as output:
                output.write(data)
            print(f"Wrote {args.output}")
            show(data)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
