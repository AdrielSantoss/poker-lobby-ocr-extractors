import time

import cv2
import numpy as np
from PIL import ImageGrab
import pygetwindow as gw


def minimize_windows_with_titles(title_parts: list[str]):
    """Minimize windows whose title contains any of the provided fragments."""
    for fragment in title_parts:
        if not fragment:
            continue
        for win in gw.getWindowsWithTitle(fragment):
            try:
                if not win.isMinimized:
                    win.minimize()
                    time.sleep(0.1)
            except Exception:
                continue


def activate_window(title_part: str, exclude_title_parts: list[str] | None = None):
    windows = gw.getWindowsWithTitle(title_part)
    if exclude_title_parts:
        excludes = [x.lower() for x in exclude_title_parts if x]
        filtered = []
        for w in windows:
            title = (w.title or "").lower()
            if any(ex in title for ex in excludes):
                continue
            filtered.append(w)
        windows = filtered

    if not windows:
        raise RuntimeError(f"Janela contendo '{title_part}' nao encontrada.")

    win = windows[0]

    if win.isMinimized:
        win.restore()
        time.sleep(0.8)

    # Retry activation because some apps steal focus back briefly.
    for _ in range(3):
        try:
            win.activate()
            time.sleep(0.4)
            if win.isActive:
                break
        except Exception:
            pass

    time.sleep(0.6)

    try:
        win.restore()
    except Exception:
        pass

    time.sleep(0.5)
    return win


def get_absolute_region(win, relative_region):
    rx1, ry1, rx2, ry2 = relative_region
    return (
        win.left + rx1,
        win.top + ry1,
        win.left + rx2,
        win.top + ry2,
    )


def screenshot_region(region):
    img = ImageGrab.grab(bbox=region)
    img_np = np.array(img)
    return cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR)
