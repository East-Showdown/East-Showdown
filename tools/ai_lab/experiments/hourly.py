"""Capture actual hourly HOI4 snapshots through the console of an owned game process."""
import argparse
from ctypes import WinDLL, WINFUNCTYPE, WinError, byref, create_unicode_buffer, get_last_error
from ctypes import wintypes as w
from datetime import date
from pathlib import Path
import re
import shutil
import sys
import time


WM_KEYDOWN, WM_KEYUP, WM_CHAR = 0x100, 0x101, 0x102
WM_INPUTLANGCHANGEREQUEST = 0x50
VK_CONSOLE, VK_ENTER = 0xC0, 0x0D
DATE = re.compile(rb'(?m)^date="(\d+\.\d+\.\d+\.\d+)"\r?$')
LOG_DATE = re.compile(rb'\[(\d+\.\d+\.\d+\.\d+)\]:\s*$')


def hour_index(stamp):
    year, month, day, hour = map(int, stamp.split("."))
    return date(year, month, day).toordinal() * 24 + hour


class Console:
    def __init__(self, pid):
        self.pid = pid
        self.user = WinDLL("user32", use_last_error=True)
        self.user.GetWindowThreadProcessId.argtypes = [w.HWND, w.LPDWORD]
        self.user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, w.INT]
        self.user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, w.INT]
        self.user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        self.hwnd = None

    def find_window(self):
        callback = WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        self.user.EnumWindows.argtypes = [callback, w.LPARAM]

        @callback
        def inspect(hwnd, _):
            owner = w.DWORD()
            self.user.GetWindowThreadProcessId(hwnd, byref(owner))
            if owner.value == self.pid:
                title = create_unicode_buffer(150)
                cls = create_unicode_buffer(80)
                self.user.GetWindowTextW(hwnd, title, len(title))
                self.user.GetClassNameW(hwnd, cls, len(cls))
                if cls.value == "SDL_app" and title.value.startswith("Hearts of Iron IV"):
                    self.hwnd = hwnd
                    return False
            return True

        self.user.EnumWindows(inspect, 0)
        return self.hwnd

    def post(self, message, key, flags):
        owner = w.DWORD()
        self.user.GetWindowThreadProcessId(self.hwnd, byref(owner))
        if owner.value != self.pid:
            raise OSError("The test game window vanished.")
        if not self.user.PostMessageW(self.hwnd, message, key, flags):
            raise WinError(get_last_error())

    def key(self, key, scan):
        self.post(WM_KEYDOWN, key, 1 | (scan << 16))
        self.post(WM_KEYUP, key, 0xC0000001 | (scan << 16))

    def select_console_layout(self):
        # SDL interprets the console key using the game thread's keyboard layout.
        # Only request an already installed layout on our own hidden window.
        thread = self.user.GetWindowThreadProcessId(self.hwnd, None)
        if (self.user.GetKeyboardLayout(thread) & 0xffff) == 0x0409:
            return
        layouts = (w.HANDLE * 64)()
        count = self.user.GetKeyboardLayoutList(len(layouts), layouts)
        for layout in layouts[:count]:
            if layout and (layout & 0xffff) == 0x0409:
                self.post(WM_INPUTLANGCHANGEREQUEST, 0, layout)
                time.sleep(0.15)
                return

    def line(self, text):
        for char in text:
            self.post(WM_CHAR, ord(char), 1)
        self.key(VK_ENTER, 0x1C)
        # The SDL text field must process Enter before the next command arrives.
        time.sleep(0.18)


class Log:
    def __init__(self, path):
        self.path = path
        self.offset = 0
        self.pending = b""

    def collect(self):
        if not self.path.exists():
            return []
        with self.path.open("rb") as stream:
            stream.seek(self.offset)
            self.pending += stream.read()
            self.offset = stream.tell()
        parts = self.pending.split(b"\n")
        self.pending = parts.pop()
        return parts


def complete_stamp(path):
    try:
        with path.open("rb") as stream:
            header = stream.read(4096)
            if not header.startswith(b"HOI4txt"):
                return None
            stamp = DATE.search(header)
            if stamp and stream.seek(-256, 2) >= 0 and re.search(rb'checksum="[0-9a-f]+"\s*$', stream.read()):
                return stamp[1].decode()
    except OSError:
        pass
    return None


def capture(args):
    finish = args.finish
    cancelled = args.profile / "stop.request"
    log = Log(args.profile / "logs/game.log")
    timer_log = Log(args.profile / "logs/error.log")
    console = Console(args.pid)
    sequence = 0
    start_stamp = None

    def ended():
        return cancelled.exists() or (finish and finish.exists())

    def wait_until(check, seconds):
        end = time.monotonic() + seconds
        while not ended() and time.monotonic() < end:
            if answer := check():
                return answer
            time.sleep(0.08)
        return None

    def clock(seconds=1.5):
        nonlocal sequence
        sequence += 1
        label = f"AI_LAB_HOUR_{args.pid}_{sequence}"
        console.line(f'eval_effect log = "{label}"')
        marker = label.encode()

        def read():
            for line in log.collect():
                if marker not in line:
                    continue
                match = LOG_DATE.search(line.split(marker, 1)[0])
                if match:
                    return match[1].decode()
            return None

        return wait_until(read, seconds)

    # Do not send keys during loading or to any other application.
    def loaded():
        nonlocal start_stamp
        for line in log.collect():
            match = re.search(rb"Start-date:\s*(\d+\.\d+\.\d+\.\d+)", line)
            if match:
                start_stamp = match[1].decode()
                return True
        return False

    start_time = time.monotonic()
    if not wait_until(loaded, args.timeout):
        if ended():
            return
        raise ValueError("The test game did not reach the scenario.")
    if not wait_until(console.find_window, 10):
        if ended():
            return
        raise ValueError("No window for the owned HOI4 process.")
    console.select_console_layout()
    while not ended() and time.monotonic() - start_time < args.timeout:
        console.key(VK_CONSOLE, 0x29)
        time.sleep(0.45)
        now = clock()
        if now:
            break
        time.sleep(0.5)
    else:
        if ended():
            return
        raise ValueError("HOI4 did not acknowledge its console command.")
    if getattr(args, "accelerate", False):
        # This disposable, already running hands-off process owns the console.
        # Do not switch country, AI, or observer mode.
        if args.forward_to:
            # The game suspends automatic saves until fast-forward ends.
            # Reserve two whole days for normal autosaves and the exact target.
            days = max(0, (hour_index(args.forward_to + ".2") - hour_index(now)) // 24 - 2)
            if days:
                console.line(f"fast_forward {days}")
                time.sleep(0.5)
                console.line("gamespeed 5")
            console.key(VK_CONSOLE, 0x29)
            print("AI Lab fast forward request", days, "from", now, flush=True)
            return
        # With rendering disabled, some builds stop servicing the console UI.
        # Confirm we can submit commands before that last toggle.
        time.sleep(0.45)
        console.line("debug_smooth")
        time.sleep(0.5)
        applied = clock(3)
        print("AI Lab console marker after smooth", applied, flush=True)
        console.line("debug_norender")
        time.sleep(0.45)
        console.key(VK_CONSOLE, 0x29)
        print("AI Lab requested map toggle", flush=True)
        return
    current = None
    save = args.profile / "save games/ailabhour.hoi4"
    save.parent.mkdir(exist_ok=True)
    expected_first = complete_stamp(save.with_name("ailab_seed.hoi4")) or start_stamp
    stop_at = hour_index(args.day + ".2") if args.day else None

    def timer_finished():
        for line in timer_log.collect():
            if b"time taken: " in line:
                match = LOG_DATE.search(line.split(b"time taken: ", 1)[0])
                if match:
                    return match[1].decode()
        return None

    timer_log.collect()
    console.line("pause_in_hours 1")
    expected = wait_until(timer_finished, 30)
    while not ended():
        if expected is None:
            raise ValueError("HOI4 did not acknowledge the scheduled pause.")
        console.line("savegame ailabhour")
        stamp = wait_until(lambda: complete_stamp(save), 45)
        if not stamp:
            if ended():
                return
            raise ValueError("The game did not finish writing its hourly save.")
        index = hour_index(stamp)
        if current is None and stop_at is not None and index >= stop_at:
            raise ValueError(f"First hourly snapshot {stamp} is already at or past the requested end.")
        if index < hour_index(expected_first) or index != hour_index(expected):
            raise ValueError(f"The game saved {stamp}, expected {expected}.")
        if current is not None and index != current + 1:
            raise ValueError(f"Unexpected game time in the hourly save: {stamp}.")
        target = args.archive / f"{stamp}.hoi4"
        temporary = target.with_suffix(".partial")
        shutil.copyfile(save, temporary)
        temporary.replace(target)
        save.unlink()
        print(f"Hourly snapshot {stamp}", flush=True)
        if stop_at is not None and index >= stop_at:
            return
        if args.published and not wait_until(lambda: (args.published / f"{stamp}.json").is_file(), 60):
            if ended():
                return
            raise ValueError(f"The map did not publish the frame at {stamp}.")
        current = index
        # Let the game's save command finish before the next countdown.
        time.sleep(0.35)
        timer_log.collect()
        console.line("pause_in_hours 1")
        expected = wait_until(timer_finished, 30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--published", type=Path)
    parser.add_argument("--day")
    parser.add_argument("--finish", type=Path)
    parser.add_argument("--timeout", type=int, required=True)
    parser.add_argument("--accelerate", action="store_true")
    parser.add_argument("--forward-to")
    try:
        capture(parser.parse_args())
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
