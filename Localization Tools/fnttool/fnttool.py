import struct
import sys
from pathlib import Path
from PIL import Image

# Offset None = start of the font's glyph data, read from the file header.
BANKS = (
    ("Fnt12x12", "narrow", None, 6, 12, 1, 12, 108),
    ("Fnt12x12", "fullwidth", 0x74FE, 12, 12, 2, 24, 496),
    ("Fnt16x16", "narrow", None, 8, 16, 1, 16, 108),
    ("Fnt16x16", "fullwidth", 0xD90B, 16, 16, 2, 32, 496),
    ("Fnt18x18", "narrow", None, 9, 18, 2, 36, 108),
    ("Fnt18x18", "fullwidth", 0x10DE1, 18, 18, 3, 54, 496),
    ("Fnt20x20", "narrow", None, 10, 20, 2, 40, 108),
    ("Fnt20x20", "fullwidth", 0x12B67, 20, 20, 3, 60, 496),
)

def font_data_start(font_bytes):
    # Layout: "FNT", width, height, size, token count, flag bits, data size, data.
    if font_bytes[:3] != b"FNT":
        raise ValueError("not an FNT font file")
    (token_count,) = struct.unpack_from("<I", font_bytes, 11)
    return 15 + ((token_count + 7) >> 3) + 4

def bank_offset(offset, font_bytes):
    return font_data_start(font_bytes) if offset is None else offset

def dump_bank(font_path, atlas_path, offset, width, height, bytes_per_row, bytes_per_glyph, glyph_count):
    data = font_path.read_bytes()
    offset = bank_offset(offset, data)
    columns = 16
    rows = (glyph_count + columns - 1) // columns
    image = Image.new("1", (columns * width, rows * height), 0)
    pixels = image.load()

    for index in range(glyph_count):
        glyph_offset = offset + index * bytes_per_glyph
        glyph_x = (index % columns) * width
        glyph_y = (index // columns) * height
        chunk = data[glyph_offset:glyph_offset + bytes_per_glyph]

        for y in range(height):
            for byte_index in range(bytes_per_row):
                value = chunk[y * bytes_per_row + byte_index]
                for bit in range(8):
                    x = byte_index * 8 + bit
                    if x < width and value & (1 << bit):
                        pixels[glyph_x + x, glyph_y + y] = 1

    image.save(atlas_path, format="BMP")
    print(f"[DUMP OK] {font_path.name} -> {atlas_path.name}")

def dump_fonts(font_dir, atlas_dir):
    atlas_dir.mkdir(parents=True, exist_ok=True)
    for name, bank, offset, width, height, bytes_per_row, bytes_per_glyph, count in BANKS:
        font_path = font_dir / f"{name}.fnt"
        if font_path.is_file():
            dump_bank(font_path, atlas_dir / f"{name}_{bank}.bmp", offset, width, height, bytes_per_row, bytes_per_glyph, count)

def encode_bank(font_bytes, atlas_path, offset, width, height, bytes_per_row, bytes_per_glyph, glyph_count):
    offset = bank_offset(offset, font_bytes)
    # Görseli RGB modunda okuyup doğrudan piksel parlaklığına bakıyoruz.
    # Bu sayede Pillow'un Otomatik Dithering filtresi tamamen devre dışı kalır.
    image = Image.open(atlas_path).convert("RGB")
    columns = image.width // width

    for index in range(glyph_count):
        glyph_offset = offset + index * bytes_per_glyph
        glyph_x = (index % columns) * width
        glyph_y = (index // columns) * height

        for y in range(height):
            for byte_index in range(bytes_per_row):
                byte_offset = glyph_offset + y * bytes_per_row + byte_index
                bits = min(8, width - byte_index * 8)
                mask = (1 << max(bits, 0)) - 1
                value = font_bytes[byte_offset] & ~mask

                for bit in range(8):
                    x = byte_index * 8 + bit
                    if x < width:
                        r, g, b = image.getpixel((glyph_x + x, glyph_y + y))
                        if r > 128 or g > 128 or b > 128:
                            value |= (1 << bit)

                font_bytes[byte_offset] = value

def encode_fonts(atlas_dir, template_dir):
    groups = {}
    for name, bank, offset, width, height, bytes_per_row, bytes_per_glyph, count in BANKS:
        groups.setdefault(name, []).append((bank, offset, width, height, bytes_per_row, bytes_per_glyph, count))

    for name, banks in groups.items():
        template_path = template_dir / f"{name}.fnt"
        if not template_path.is_file():
            continue

        font_bytes = bytearray(template_path.read_bytes())

        for bank, offset, width, height, bytes_per_row, bytes_per_glyph, count in banks:
            atlas_path = atlas_dir / f"{name}_{bank}.bmp"
            if not atlas_path.is_file():
                continue

            encode_bank(font_bytes, atlas_path, offset, width, height, bytes_per_row, bytes_per_glyph, count)

        output_path_work = atlas_dir / f"{name}.fnt"
        output_path_data = template_dir / f"{name}.fnt"

        output_path_work.write_bytes(font_bytes)
        output_path_data.write_bytes(font_bytes)
        print(f"[ENCODE OK] {name}.fnt basariyla paketlendi.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Kullanim: python fnt_tool.py [dump | encode]")
        sys.exit(1)

    mode = sys.argv[1].lower()
    project_dir = Path(__file__).resolve().parents[2]
    font_dir = project_dir / "Farland Symphony" / "Data"
    atlas_dir = project_dir / "Exported Data" / "Fonts"

    if mode == "dump":
        dump_fonts(font_dir, atlas_dir)
    elif mode == "encode":
        encode_fonts(atlas_dir, font_dir)
    else:
        print("Gecersiz parametre. 'dump' veya 'encode' yazin.")