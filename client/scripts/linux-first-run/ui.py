#!/usr/bin/env python3
"""The app window as a person sees it, through the accessibility tree (AT-SPI); clicks are real pointer clicks.
ui.py wait <seconds> <text>   until the text shows; prints the window's texts and exits 1 if it never does
ui.py click <button>          left click on the button of that name
ui.py texts                   every text and button on screen"""

import re
import subprocess
import sys
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402


def nodes(node, depth=0):
    if node is None or depth > 40:
        return
    yield node
    for i in range(node.get_child_count()):
        yield from nodes(node.get_child_at_index(i), depth + 1)


def screen():
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if app and "keyconnect" in (app.get_name() or "").lower():
            yield from nodes(app)


def shown():
    for n in screen():
        try:
            if not n.get_state_set().contains(Atspi.StateType.SHOWING):
                continue
            text = n.get_name() or ""
            if not text and n.get_text_iface():
                text = Atspi.Text.get_text(n, 0, -1)
            text = re.sub(r"[\s\ufffc]+", " ", text).strip()
            if text:
                yield n, n.get_role_name(), text
        except Exception:  # the view is redrawn while it is read
            continue


def until(seconds, find):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if (hit := find()) is not None:
                return hit
        except Exception:  # as above
            pass
        time.sleep(0.3)
    print("not shown; on screen:", *(f"  [{r}] {t}" for _, r, t in shown()), sep="\n")
    sys.exit(1)


def click(name):
    def find():
        for n, role, text in shown():
            if "button" in role and text == name:
                r = n.get_component_iface().get_extents(Atspi.CoordType.SCREEN)
                if r.width > 0:
                    return r
        return None

    r = until(15, find)
    x, y = r.x + r.width // 2, r.y + r.height // 2
    subprocess.run(["xdotool", "mousemove", str(x), str(y), "sleep", "0.2", "click", "1"], check=True)
    print(f"clicked {name!r} at {x},{y}")


match sys.argv[1:]:
    case ["wait", seconds, text]:
        until(float(seconds), lambda: next((t for _, _, t in shown() if text in t), None))
        print(f"shown: {text}")
    case ["click", name]:
        click(name)
    case ["dump"]:
        for n in screen():
            t = Atspi.Text.get_text(n, 0, -1) if n.get_text_iface() else None
            print(n.get_role_name(), repr(n.get_name()), repr(t), n.get_state_set().contains(Atspi.StateType.SHOWING))
    case ["texts"]:
        print(*(f"[{r}] {t}" for _, r, t in shown()), sep="\n")
    case _:
        sys.exit(__doc__)
