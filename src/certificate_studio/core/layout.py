"""Geometry in millimeters, with top-left diagram coordinates."""
from math import isfinite

def mm_to_pt(value: float) -> float:
    return value * 72 / 25.4

def image_rect(iw: int, ih: int, pw: float, ph: float, mode: str) -> tuple[float, float, float, float]:
    if mode not in ('contain', 'cover') or min(iw, ih, pw, ph) <= 0:
        raise ValueError('Invalid background dimensions or fit mode')
    scale = (min if mode == 'contain' else max)(pw / iw, ph / ih)
    w, h = iw * scale, ih * scale
    return (pw-w)/2, (ph-h)/2, w, h

def number(value, label: str, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f'{label} must be a finite number')
    if positive and value <= 0:
        raise ValueError(f'{label} must be positive')
    return float(value)
