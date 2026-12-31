"""Optional X11 side-by-side layout. No screenshots, titles or account details leave this process."""
import json
import sys
import time

import gi

gi.require_version("Wnck", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Wnck

screen = Wnck.Screen.get_default()
screen.force_update()
mask = Wnck.WindowMoveResizeMask
bounds = mask.X | mask.Y | mask.WIDTH | mask.HEIGHT


def broker(w):
    return (w.get_class_group_name() or "").lower() in {
        "install4j-jclient-launcher", "jclient-launcher", "tws"
    } and w.get_window_type() == Wnck.WindowType.NORMAL


def station(w):
    return w and (w.get_name() or "").startswith("CWF v3.1 · Trading station")


def saved(w):
    return dict(xid=w.get_xid(), pid=w.get_pid(), bounds=list(w.get_geometry()),
                maximized=w.is_maximized(), minimized=w.is_minimized())


def place(w, rect):
    if w.is_minimized():
        w.unminimize(Gdk.CURRENT_TIME)
    if w.is_maximized():
        w.unmaximize()
    Gdk.flush()
    time.sleep(0.10)
    w.set_geometry(Wnck.WindowGravity.STATIC, bounds, *rect)
    Gdk.flush()


def run():
    action, arg = sys.argv[1:3]
    windows = {w.get_xid(): w for w in screen.get_windows()}
    choices = [w for w in windows.values() if broker(w)]
    if action == "list":
        return [{"id":w.get_xid(), "width":w.get_geometry()[2], "height":w.get_geometry()[3]}
                for w in choices]
    if action == "restore":
        for info, known in zip(json.loads(arg), (station, broker)):
            w = windows.get(info["xid"])
            if not w or w.get_pid() != info["pid"] or not known(w):
                continue
            place(w, info["bounds"])
            if info["maximized"]:
                w.maximize()
            if info["minimized"]:
                w.minimize()
        Gdk.flush()
        return True
    active = screen.get_active_window()
    tws = windows.get(int(arg))
    if action != "pin" or not station(active) or tws not in choices:
        raise ValueError("Select the focused station and a TWS window")
    original = [saved(active), saved(tws)]
    rect = Gdk.Display.get_default().get_monitor_at_point(*active.get_geometry()[:2]).get_workarea()
    if rect.width < 1360:
        raise ValueError("Insufficient space")
    left = round(rect.width * .64)
    place(tws, [rect.x + left, rect.y, rect.width - left, rect.height])
    place(active, [rect.x, rect.y, left, rect.height])
    tws.activate(Gdk.CURRENT_TIME)
    Gdk.flush()
    return original


print(json.dumps(run()))
