"""Mini Cheat Engine for Farland Symphony (32-bit exe, fixed image base 0x400000).

The exe's .data/.bss section lives at fixed addresses, so anything found there
stays valid across runs. Found addresses are stored in cheats.json and can be
frozen with the `run` command while the game is open.

usage:
  python trainer.py            interactive console
Commands (inside the console):
  scan <value> [1|2|4]         first scan for a value (default width 2)
  next <value>                 keep only addresses that now hold <value>
  changed / unchanged          keep addresses whose value changed / did not change
  list [count]                 show current candidates
  set <addr|name> <value>      write a value once
  name <addr> <name> [width]   store an address as a named cheat (e.g. hp)
  freeze <name> <value>        keep a named cheat at <value> (applied by `run`)
  unfreeze <name>
  run                          apply frozen cheats every 20 ms (Ctrl+C to stop)
  (`python trainer.py run` does the same without the console)
  show                         show named cheats and their live values
  reset                        clear candidates
"""
from pathlib import Path
import ctypes
from ctypes import wintypes
import json
import sys
import time

CHEATS_FILE = Path(__file__).with_name("cheats.json")
PROCESS_ALL_ACCESS = 0x1F0FFF
TH32CS_SNAPPROCESS = 0x2
SCAN_START, SCAN_END = 0x400000, 0x4C0000  # image + .data/.bss

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wintypes.HANDLE
k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.LPVOID, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.LPCVOID, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_char * 260)]


def find_pid() -> int:
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    entry = PROCESSENTRY32()
    entry.dwSize = ctypes.sizeof(entry)
    ok = k32.Process32First(snap, ctypes.byref(entry))
    while ok:
        if entry.szExeFile.lower().startswith(b"fsym"):
            k32.CloseHandle(snap)
            return entry.th32ProcessID
        ok = k32.Process32Next(snap, ctypes.byref(entry))
    k32.CloseHandle(snap)
    raise SystemExit("Game is not running (start Fsym-e.exe first).")


class Game:
    def __init__(self) -> None:
        self.handle = k32.OpenProcess(PROCESS_ALL_ACCESS, False, find_pid())
        if not self.handle:
            raise SystemExit("OpenProcess failed (try running as administrator).")

    def read(self, addr: int, size: int) -> bytes | None:
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.handle, addr, buf, size, ctypes.byref(got)) or got.value != size:
            return None
        return buf.raw

    def write(self, addr: int, data: bytes) -> bool:
        got = ctypes.c_size_t()
        return bool(k32.WriteProcessMemory(self.handle, addr, data, len(data), ctypes.byref(got)))

    def read_int(self, addr: int, width: int) -> int | None:
        raw = self.read(addr, width)
        return None if raw is None else int.from_bytes(raw, "little")

    def write_int(self, addr: int, width: int, value: int) -> bool:
        return self.write(addr, (value & ((1 << (8 * width)) - 1)).to_bytes(width, "little"))


def load_cheats() -> dict:
    if CHEATS_FILE.exists():
        return json.loads(CHEATS_FILE.read_text(encoding="utf-8"))
    return {}


def save_cheats(cheats: dict) -> None:
    CHEATS_FILE.write_text(json.dumps(cheats, indent=1), encoding="utf-8")


def first_scan(game: Game, value: int, width: int) -> dict:
    target = value.to_bytes(width, "little")
    found = {}
    chunk = 0x10000
    for base in range(SCAN_START, SCAN_END, chunk):
        data = game.read(base, chunk + width - 1) or game.read(base, chunk)
        if not data:
            continue
        pos = data.find(target)
        while pos != -1:
            found[base + pos] = value
            pos = data.find(target, pos + 1)
    return found


def apply_frozen(game: Game, cheats: dict) -> None:
    for c in cheats.values():
        if "freeze" in c:
            game.write_int(c["addr"], c["width"], c["freeze"])


def main() -> None:
    game = Game()
    cheats = load_cheats()
    if len(sys.argv) > 1 and sys.argv[1] == "run":
        print("applying frozen cheats from cheats.json, Ctrl+C to stop")
        try:
            while True:
                apply_frozen(game, cheats)
                time.sleep(0.02)
        except KeyboardInterrupt:
            return
    candidates: dict[int, int] = {}
    width = 2
    print("attached. type 'help' for commands.")

    def resolve(token: str) -> tuple[int, int]:
        if token in cheats:
            return cheats[token]["addr"], cheats[token]["width"]
        return int(token, 16), width

    while True:
        try:
            parts = input("> ").split()
        except (EOFError, KeyboardInterrupt):
            break
        if not parts:
            continue
        cmd, args = parts[0].lower(), parts[1:]
        try:
            if cmd == "help":
                print(__doc__)
            elif cmd == "scan":
                width = int(args[1]) if len(args) > 1 else 2
                candidates = first_scan(game, int(args[0]), width)
                print(f"{len(candidates)} candidates")
            elif cmd in ("next", "changed", "unchanged"):
                kept = {}
                for addr, old in candidates.items():
                    now = game.read_int(addr, width)
                    if now is None:
                        continue
                    if (cmd == "next" and now == int(args[0])) or (cmd == "changed" and now != old) or (cmd == "unchanged" and now == old):
                        kept[addr] = now
                candidates = kept
                print(f"{len(candidates)} candidates")
            elif cmd == "list":
                for addr in list(candidates)[: int(args[0]) if args else 30]:
                    print(f"0x{addr:X} = {game.read_int(addr, width)}")
            elif cmd == "set":
                addr, w = resolve(args[0])
                print("ok" if game.write_int(addr, w, int(args[1])) else "write failed")
            elif cmd == "name":
                cheats[args[1]] = {"addr": int(args[0], 16), "width": int(args[2]) if len(args) > 2 else width}
                save_cheats(cheats)
            elif cmd == "freeze":
                cheats[args[0]]["freeze"] = int(args[1])
                save_cheats(cheats)
            elif cmd == "unfreeze":
                cheats[args[0]].pop("freeze", None)
                save_cheats(cheats)
            elif cmd == "show":
                for name, c in cheats.items():
                    print(f"{name}: 0x{c['addr']:X} w{c['width']} = {game.read_int(c['addr'], c['width'])} freeze={c.get('freeze')}")
            elif cmd == "run":
                print("running, Ctrl+C to stop")
                try:
                    while True:
                        apply_frozen(game, cheats)
                        time.sleep(0.02)
                except KeyboardInterrupt:
                    print("stopped")
            elif cmd == "reset":
                candidates = {}
            elif cmd in ("quit", "exit"):
                break
            else:
                print("unknown command")
        except (IndexError, ValueError, KeyError) as exc:
            print(f"error: {exc!r}")


if __name__ == "__main__":
    main()
