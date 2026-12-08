"""png-inspector: zero-dependency PNG inspection and decoding."""

from .png import PngImage
from .chunks import Chunk, PngError, iter_chunks

__version__ = "1.0.0"
__all__ = ["PngImage", "Chunk", "PngError", "iter_chunks"]
