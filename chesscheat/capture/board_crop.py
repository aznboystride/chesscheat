"""Capture a visible macOS board at display-point resolution without the cursor."""

import numpy as np
import Quartz as CG


class BoardCrop:
    def __init__(self, box):
        x, y, right, bottom = box
        self.rect = CG.CGRectMake(x, y, right - x, bottom - y)
        self.cursor_level = CG.CGWindowLevelForKey(CG.kCGCursorWindowLevelKey)

    def grab(self):
        # macOS can composite its pointer as a Window Server window. Capture
        # below that layer, keeping any real windows covering the board visible.
        flags = CG.kCGWindowListOptionOnScreenOnly
        windows = CG.CGWindowListCopyWindowInfo(flags, CG.kCGNullWindowID)
        anchor = CG.kCGNullWindowID
        for info in windows:
            if info["kCGWindowLayer"] < self.cursor_level:
                break
            if info["kCGWindowOwnerName"] == "Window Server":
                anchor = info["kCGWindowNumber"]
        if anchor:
            flags = CG.kCGWindowListOptionOnScreenBelowWindow
        image = CG.CGWindowListCreateImage(
            self.rect, flags, anchor, CG.kCGWindowImageNominalResolution
        )
        if image is None:
            raise RuntimeError(
                "Screen capture unavailable. Check Screen Recording permission."
            )
        height, width = CG.CGImageGetHeight(image), CG.CGImageGetWidth(image)
        stride = CG.CGImageGetBytesPerRow(image)
        data = CG.CGDataProviderCopyData(CG.CGImageGetDataProvider(image))
        if CG.CGImageGetBitsPerPixel(image) != 32:
            raise RuntimeError("Unsupported screen capture pixel format")
        return (
            np.frombuffer(data, np.uint8)
            .reshape(height, stride)[:, : width * 4]
            .reshape(height, width, 4)
        )
