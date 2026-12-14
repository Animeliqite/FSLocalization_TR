# FarlandSymphonyLocalization
Turkish localization project for the abandonware game Farland Symphony, released in 2001.

## PAC bitmap extraction and replacement

Dump all BMP members to a directory, edit the desired files, then create a new
PAC using files with matching member names:

```powershell
python "Localization Tools\pactool\pactool.py" dump "Farland Symphony\Graphics.pac" --output-dir "Exported Data\Textures"
python "Localization Tools\pactool\pactool.py" encode "Farland Symphony\Graphics.pac" "Exported Data\Graphics-edited.pac" "Exported Data\Textures"
```

Omit `--output-dir` to dump to the current directory; omit the replacement
directory to encode matching BMPs from the current directory. Bulk dumping skips
existing files unless `--replace_existing_bmps` is specified. Unmatched archive
members remain unchanged, and extra files in the replacement directory are
ignored. Encoding fails if no BMPs match. Single-member commands remain
available: `dump <pac_file> <member_name> [output_file]` and
`encode <input_pac> <output_pac> <replacement_file>`.

## Exporting script dialogues

Export from the unchanged original scripts to preserve existing translations:

```powershell
python "Localization Tools\fstool\fstool.py" scr export --src "Exported Data\Scenes\Original" --out "Exported Data\Scenes"
```

Existing entries, IDs, translations, speaker edits and other fields are kept;
new dialogues are inserted in script order with new IDs. The export refuses to
overwrite a JSON file if its existing entries do not match the source script.
Use the same original scripts when compiling; previously compiled scripts can
have different offsets. Some original dialogues lack a closing quote marker;
their original marker layout is preserved when compiling.

When compiling a translated dialogue without an explicit newline or literal
`\n`, the compiler wraps it at word boundaries to 42 encoded bytes per line,
inserting literal `\n` sequences. Longer words are split as needed. Existing
line breaks are preserved (actual newlines are converted to `\n`).

Translated speaker names are limited to 15 encoded bytes. Longer names are
left in their original form during compilation and reported as warnings;
dialogue text translations are still compiled.

## Executable map labels

The EXE compiler pads odd-byte selected-location labels on the world map with
a trailing space. The original executable's labels all have even byte lengths;
odd lengths can cause skewed rendering. These fixed 32-byte fields must fit the
padding and NUL terminator, so labels can use at most 30 encoded bytes.
Compile from the original English executable, then verify the result in game:

```powershell
python "Localization Tools\exetool\exetool.py" encode "Farland Symphony\Fsym-e - Original Backup.exe" "Exported Data\Exe\exe_strings.json" "Farland Symphony\Fsym-tr-test.exe"
```

Only the selected-location label table is padded; other EXE strings are unchanged.

The item-add routine also compares the EXE's `None` and `Reserve` constants
against item names. The EXE compiler preserves those constants for the
comparison while allowing the displayed `None` text to be translated.
`Reserve` has no separate display reference in the original executable, so
its EXE translation is reported and skipped.

## Save editing (experimental)

The save tool lists party members and edits a **new copy** of a save. Close the
game first and keep a backup. From the repository root, for example:

```powershell
python "Localization Tools\savetool\savetool.py" show "Farland Symphony\fs02.sav"
python "Localization Tools\savetool\savetool.py" edit "Farland Symphony\fs02.sav" "Farland Symphony\fs03.sav" --character 1 --level 10 --max-hp 150 --int 30
```

Character indices come from `show` and start at zero. Supported fields are
`--level`, `--max-hp`, `--str`, `--con`, `--dex`, `--int`, and `--luk`.
The tool rejects existing output files and limits values conservatively:
level and attributes 1–99, maximum HP 1–999. It does not recalculate other
stats when changing level. On load the game resets current HP to maximum HP;
editing maximum HP also sets current HP to match.

The layout was identified from the included English executable and saves;
other versions and gameplay effects have not been verified. In-game
equipment bonuses can make displayed stats differ from saved base values.
After making a copy, load it in game and verify it before continuing. Save
changes made in the game may overwrite the edited slot.

## Testing longer item translations

The JSON DAT compiler normally limits translations to the original string length.
For `item.dat` only, an opt-in mode can use the existing record space: up to
31 encoded bytes for a name and 126 encoded bytes for a description. These are
byte limits, not necessarily character counts. Other DAT files retain their
original limits. Translated descriptions in `item.dat`, `magic.dat`, and
`tech.dat` are wrapped at 42 encoded bytes, padding each non-final line with
spaces. `item.dat` descriptions are shown in two boxes of different widths, so
they are wrapped at 36 bytes with literal `\n` breaks instead. This happens before length checks and applies in all compile modes;
names and other fields are not wrapped. Longer words are split as needed.
Existing literal `\n` sequences bypass automatic wrapping. The game displays
descriptions in at most three lines; names and descriptions may still be clipped
by the game UI. The opt-in mode rejects descriptions that exceed three lines
under the same line width, as well as embedded NUL or actual
newline characters.

The compiler checks the source text and unused space before extending a field.
`None` and `Reserve` names are translated like other item names; changing them
may affect the item-add comparisons described above.

Use an unchanged original `item.dat` as the source, not a previously compiled
translation. For example, from the repository root, build a **separate test
file** using the original backup in `Exported Data\Dat\Original`:

```powershell
python "Localization Tools\fstool\fstool.py" dat compile --src "Exported Data\Dat\Original" --json "Exported Data\Dat\item.json" --out "Exported Data\Dat\item-test" --item-field-capacities
```

The output is `Exported Data\Dat\item-test\item.dat`; the game data is not
replaced automatically. Back up the current game data before testing it in
game. This does not patch the executable, remove its text limits, or change
the rendering color depth.

## Using existing DAT field capacity

The `--dat-field-capacities` option uses verified existing text fields in
`item.dat`, `magic.dat`, `object.dat`, and `tech.dat`. Other files keep the
original-string-length limit. These limits are encoded bytes, excluding the
NUL terminator:

| File | Text field | Maximum bytes |
| --- | --- | ---: |
| item.dat | name / description | 31 / 255 |
| magic.dat | name / description | 15 / 255 |
| object.dat | character name / class | 31 / 15 |
| tech.dat | description | 255 |

This mode allows descriptions longer than the three-line display and warns
when text may be hidden. It is not unlimited text support or an executable patch.

Compile to a separate folder using unchanged original DAT files:

```powershell
python "Localization Tools\fstool\fstool.py" dat compile --src "Exported Data\Dat\Original" --json "Exported Data\Dat" --out "Exported Data\Dat\dat-test" --dat-field-capacities
```

Back up the active game data before testing the output in-game. Do not use
previously compiled DAT files as the source; the compiler checks source text
and refuses unsafe field expansions.

## Display compatibility

The game folder includes [cnc-ddraw v7.1.0.0](https://github.com/FunkyFr3sh/cnc-ddraw/releases/tag/v7.1.0.0),
an MIT-licensed DirectDraw compatibility wrapper. Its `ddraw.dll` loads
automatically when the game starts; no separate launcher is needed. The
wrapper presents the game's 16-bit rendering on a modern desktop. It does not
convert the game's internal renderer or artwork to true 32-bit color.

Keep the game's own display setting on fullscreen and use **Alt+Enter** or
**F4** to switch between the wrapper's windowed and borderless fullscreen
modes. The game's own display menu does not control the wrapper and may not
switch modes on a 32-bit desktop. The wrapper saves its last windowed state in
`ddraw.ini`. To remove the wrapper, close the game and remove `ddraw.dll` and
`ddraw.ini` from the game folder; the executable itself is unchanged.

The wrapper license is in `Farland Symphony\cnc-ddraw-LICENSE.txt`. The
official v7.1.0.0 release DLL has SHA-256
`85e0f7d530dfda134793a57cb3e76b0287dcc96892ee57162dd68f47283b03a9`.
