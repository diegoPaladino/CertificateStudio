"""Measure actual glyph widths without horizontal deformation."""
import warnings
from reportlab.pdfbase import pdfmetrics

class TextOverflowWarning(UserWarning):
    """Text cannot fit at the configured minimum size."""

def fit_font_size(text: str, font: str, maximum: float, minimum: float, width: float) -> float:
    if not 0 < minimum <= maximum or width <= 0:
        raise ValueError('Invalid font size range or available width')
    measured = max((pdfmetrics.stringWidth(line, font, maximum) for line in text.split('\n')), default=0)
    size = min(maximum, maximum * width / measured) if measured else maximum
    if size < minimum - 1e-8:
        warnings.warn('Text exceeds available width at minimum font size', TextOverflowWarning, stacklevel=2)
        raise ValueError('Text does not fit: increase width or reduce minimum font size')
    return max(minimum, size)
