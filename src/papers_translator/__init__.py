"""Papers Translator — Traductor editorial de papers científicos (Flujo Libre v3)."""

__version__ = "1.0.0"

from .layout import translate_paper_pdf
from .qa import audit_pdf

__all__ = ["translate_paper_pdf", "audit_pdf", "__version__"]
