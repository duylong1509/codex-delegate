"""Drive the Cockpit Tools window (Windows) with screenshots and mouse clicks.

Usage:
    python cockpit.py shot OUT.png          # bring the window to front, save a screenshot
    python cockpit.py click X Y [--double]  # click at (X, Y) in the coordinates of the last screenshot
    python cockpit.py open                  # start Cockpit Tools if no window exists

Coordinates of `click` are pixels of the image saved by `shot` (window rectangle,
DPI aware), so read them straight from the screenshot.
"""
import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import win32api
import win32con
import win32gui
from PIL import ImageGrab

TITLE = "Cockpit Tools"
STATE = Path(os.environ.get("TEMP", ".")) / "cockpit_last_rect.json"  # khung cửa sổ của lần chụp gần nhất

ctypes.windll.user32.SetProcessDPIAware()  # pixel thật, trùng với ảnh chụp


def find_window():
    hwnd = win32gui.FindWindow(None, TITLE)
    if not hwnd:
        sys.exit(f"[cockpit] no window titled '{TITLE}' (run: cockpit.py open)")
    return hwnd


def front(hwnd):
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        # Windows có thể chặn đưa cửa sổ lên trước; nhấn ALT một lần thường mở khóa
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        win32gui.SetForegroundWindow(hwnd)
    time.sleep(0.4)


def shot(out):
    hwnd = find_window()
    front(hwnd)
    rect = win32gui.GetWindowRect(hwnd)
    img = ImageGrab.grab(bbox=rect, all_screens=True)
    img.save(out)
    STATE.write_text(json.dumps(rect))
    print(f"[cockpit] saved {out} size={img.size} rect={rect}")


def click(x, y, double=False):
    if not STATE.exists():
        sys.exit("[cockpit] take a shot first")
    left, top, right, bottom = json.loads(STATE.read_text())
    hwnd = find_window()
    if tuple(win32gui.GetWindowRect(hwnd)) != (left, top, right, bottom):
        sys.exit("[cockpit] window moved since the last shot; take a new shot")
    front(hwnd)
    sx, sy = left + int(x), top + int(y)
    win32api.SetCursorPos((sx, sy))
    for _ in range(2 if double else 1):
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.08)
    print(f"[cockpit] clicked image ({x}, {y}) = screen ({sx}, {sy})")


def open_app():
    if win32gui.FindWindow(None, TITLE):
        print("[cockpit] already open")
        return
    # bản portable, không có trong Start Menu; đổi đường dẫn bằng biến COCKPIT_EXE
    exe = os.environ.get("COCKPIT_EXE", r"D:\Cockpit.Tools_1.5.1_x64-portable\cockpit-tools.exe")
    if not Path(exe).exists():
        sys.exit(f"[cockpit] {exe} not found; set COCKPIT_EXE or ask the user to open Cockpit Tools")
    subprocess.Popen([exe], cwd=str(Path(exe).parent))
    for _ in range(30):
        time.sleep(1)
        if win32gui.FindWindow(None, TITLE):
            print("[cockpit] opened")
            return
    sys.exit("[cockpit] could not open Cockpit Tools; ask the user to open it")


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("shot"); s.add_argument("out")
    c = sub.add_parser("click"); c.add_argument("x", type=float); c.add_argument("y", type=float)
    c.add_argument("--double", action="store_true")
    sub.add_parser("open")
    a = p.parse_args()
    if a.cmd == "shot":
        shot(a.out)
    elif a.cmd == "click":
        click(a.x, a.y, a.double)
    else:
        open_app()


if __name__ == "__main__":
    main()
