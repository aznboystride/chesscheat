"""Check for a visible change in the origin square after a manual drag."""


def origin_patch(center, box):
    """Crop the middle of the source square, excluding adjacent squares."""
    x, y = center
    dx = (box[2] - box[0]) * 0.32 / 8
    dy = (box[3] - box[1]) * 0.32 / 8
    return tuple(round(n) for n in (x - dx, y - dy, x + dx, y + dy))


def origin_changed(before, after):
    """Detect changed piece details while tolerating a uniform highlight tint."""
    import numpy as np

    delta = after[..., :3].astype(np.int16) - before[..., :3]
    residual = delta - np.median(delta, axis=(0, 1))
    return float((np.abs(residual).max(axis=-1) > 18).mean()) >= 0.04
