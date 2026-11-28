"""Select and arrange visible macOS windows using Accessibility and Quartz."""

import os

import AppKit
import ApplicationServices as AX
import Quartz as CG


def attribute(element, name):
    """Read an accessibility attribute when supported."""
    return AX.AXUIElementCopyAttributeValue(element, name, None)[1]


def geometry(window):
    """Return a window's current (left, top, width, height) in desktop points."""
    pos = attribute(window, "AXPosition")
    size = attribute(window, "AXSize")
    if pos is None or size is None:
        raise RuntimeError("The selected window is no longer available.")
    _, point = AX.AXValueGetValue(pos, AX.kAXValueCGPointType, None)
    _, extent = AX.AXValueGetValue(size, AX.kAXValueCGSizeType, None)
    return tuple(round(v) for v in (point.x, point.y, extent.width, extent.height))


def visible_windows():
    """Find selectable application windows on the current desktop."""
    if not AX.AXIsProcessTrusted():
        raise RuntimeError(
            "Enable Accessibility for this terminal in macOS Privacy & Security."
        )
    flags = CG.kCGWindowListOptionOnScreenOnly | CG.kCGWindowListExcludeDesktopElements
    listing = CG.CGWindowListCopyWindowInfo(flags, CG.kCGNullWindowID)
    result = []
    seen = set()
    for info in listing:
        pid = info["kCGWindowOwnerPID"]
        if info["kCGWindowLayer"] or pid == os.getpid():
            continue
        rect = info["kCGWindowBounds"]
        if rect["Width"] < 240 or rect["Height"] < 240:
            continue
        frame = tuple(round(rect[k]) for k in ("X", "Y", "Width", "Height"))
        app = AX.AXUIElementCreateApplication(pid)
        for window in attribute(app, "AXWindows") or []:
            if window in seen or attribute(window, "AXRole") != "AXWindow":
                continue
            title = attribute(window, "AXTitle") or ""
            if info.get("kCGWindowName") and title != info["kCGWindowName"]:
                continue
            try:
                matches = geometry(window) == frame
            except RuntimeError:
                continue
            if matches:
                seen.add(window)
                result.append(
                    (f"{info['kCGWindowOwnerName']} — {title or 'Window'}", window, pid)
                )
                break
    return result


def usable_screen(frame):
    """Return visible display bounds in Quartz desktop coordinates."""
    screens = AppKit.NSScreen.screens()
    height = screens[0].frame().size.height
    x, y, w, h = frame
    for screen in screens:
        f = screen.frame()
        left, top = f.origin.x, height - f.origin.y - f.size.height
        if (
            left <= x + w / 2 < left + f.size.width
            and top <= y + h / 2 < top + f.size.height
        ):
            v = screen.visibleFrame()
            return tuple(
                round(t)
                for t in (
                    v.origin.x,
                    height - v.origin.y - v.size.height,
                    v.size.width,
                    v.size.height,
                )
            )
    raise RuntimeError("Move the chess window onto a visible display.")


def free_position(target, screen, mirror_size, gap=12):
    """Find an on-screen position for the entire mirror outside the target."""
    x, y, w, h = target
    left, top, sw, sh = screen
    mw, mh = mirror_size
    cy = max(top, min(y, top + sh - mh))
    cx = max(left, min(x, left + sw - mw))
    for px, py in (
        (x + w + gap, cy),
        (x - mw - gap, cy),
        (cx, y + h + gap),
        (cx, y - mh - gap),
    ):
        if left <= px and top <= py and px + mw <= left + sw and py + mh <= top + sh:
            return px, py
    return None


def arrange(window, mirror_size):
    """Keep the target in place if possible, otherwise tile and verify."""
    target = geometry(window)
    screen = usable_screen(target)
    pos = free_position(target, screen, mirror_size)
    if pos is not None:
        return pos
    if attribute(window, "AXFullScreen"):
        raise RuntimeError(
            "Exit full screen in the chess app, then choose Arrange windows."
        )
    x, y, width, height = screen
    width -= mirror_size[0] + 16
    if width < 320 or height < mirror_size[1]:
        raise RuntimeError(
            "The windows need more room. Increase the display resolution."
        )
    for key, kind, value in (
        ("AXPosition", 1, (x, y)),
        ("AXSize", 2, (width, min(height, target[3]))),
        ("AXPosition", 1, (x, y)),
    ):
        AX.AXUIElementSetAttributeValue(window, key, AX.AXValueCreate(kind, value))
    pos = free_position(geometry(window), screen, mirror_size)
    if pos is None:
        raise RuntimeError(
            "The chess window could not be tiled. Reduce its size and choose Arrange windows."
        )
    return pos


def chess_placement(window):
    """Read a complete English-language macOS Chess accessibility board."""
    import chess

    symbols = {
        "king": "k",
        "queen": "q",
        "rook": "r",
        "bishop": "b",
        "knight": "n",
        "pawn": "p",
    }
    for group in attribute(window, "AXChildren") or ():
        nodes = attribute(group, "AXChildren") or ()
        if len(nodes) != 64:
            continue
        board = chess.Board(None)
        seen = set()
        for node in nodes:
            title = attribute(node, "AXTitle") or ""
            piece, _, square = title.rpartition(", ")
            if square not in chess.SQUARE_NAMES or square in seen:
                return None
            seen.add(square)
            if piece:
                color, _, kind = piece.partition(" ")
                if color not in ("white", "black") or kind not in symbols:
                    return None
                symbol = symbols[kind]
                board.set_piece_at(
                    chess.parse_square(square),
                    chess.Piece.from_symbol(
                        symbol.upper() if color == "white" else symbol
                    ),
                )
        return board.board_fen()
    return None


def target_at(window, point):
    """Hit-test the point, accounting for transparent macOS overlay windows."""
    system = AX.AXUIElementCreateSystemWide()
    error, element = AX.AXUIElementCopyElementAtPosition(system, *point, None)
    if error or element is None:
        return False
    return element == window or attribute(element, "AXWindow") == window


def titled_size(width, height):
    """Measure the macOS frame for the requested Tk content size."""
    rect = AppKit.NSWindow.frameRectForContentRect_styleMask_(
        AppKit.NSMakeRect(0, 0, width, height), AppKit.NSWindowStyleMaskTitled
    )
    return round(rect.size.width), round(rect.size.height)
