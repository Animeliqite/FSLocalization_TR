# FarlandSymphonyLocalization
Turkish localization project for the abandonware game Farland Symphony, released in 2001.

## Testing longer item translations

The JSON DAT compiler normally limits translations to the original string length.
For `item.dat` only, an opt-in mode can use the existing record space: up to
31 encoded bytes for a name and 126 encoded bytes for a description. These are
byte limits, not necessarily character counts. Other DAT files retain their
original limits. The game displays descriptions in at most three lines of 42
bytes each; explicit line breaks can reduce the usable space. Names and
descriptions may still be clipped by the game UI.
Use the literal two-character sequence `\n` for line breaks. The opt-in mode
rejects descriptions that exceed three lines under a conservative 42-byte
line calculation, as well as embedded NUL or actual newline characters.

The game also uses the exact name `None` and names beginning with `Reser` as
special markers. In this mode, the compiler preserves those source names and
reports translations it skipped. It rejects translations that would turn a
normal name into a marker. It also checks the source text and unused space
before extending a field.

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
