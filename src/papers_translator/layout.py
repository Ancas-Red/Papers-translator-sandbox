"""Motor editorial Flujo Libre v3 (PyMuPDF + ReportLab) portable y multiplataforma.

Preserva portada/banner (300 DPI), paleta editorial extraída dinámicamente,
jerarquía tipográfica serif/sans, diseño adaptativo de 1 o 2 columnas, tablas
(nativas o recortadas a 300 DPI cuando contienen matemática densa), ecuaciones,
figuras raster y esquemas vectoriales, manteniendo las referencias intactas.
"""

from __future__ import annotations

import hashlib
import html
import os
import re
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pymupdf
from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY, TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    FrameBreak,
    Image as RLImage,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn, TimeRemainingColumn

from .backends import _NO_TRANSLATE_RE, resolve_engine, translate_batch_cached
from .config import get_cache_dir
from .fonts import register_unicode_fonts

console = Console()

_SUB_MAP = str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")
_SUP_MAP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")

_UNICODE_MATH_NORM = str.maketrans({
    "⩽": "≤",
    "⩾": "≥",
    "∆": "Δ",
    "µ": "μ",
    "‐": "-",
    "‑": "-",
    "−": "−",
})

_COMMON_SHORT_EN_WORDS = {
    "day", "week", "year", "month", "hour", "min", "max", "mean", "avg", "sum",
    "all", "low", "high", "yes", "no", "none", "both", "city", "area", "time",
    "date", "type", "name", "site", "unit", "flow", "data", "base", "run", "test",
    "set", "top", "end", "new", "old", "dry", "wet", "use", "land", "soil", "rain",
    "age", "sex", "key", "map", "law", "net", "row", "col", "ref", "fig", "tab",
    "eq", "mod", "std", "var", "dev", "err", "num", "pct", "rate", "size", "mass",
    "temp", "wind", "snow", "peak", "loss", "gain", "cost", "risk", "zone", "item",
    "note", "case", "mode", "step", "load", "flux", "head", "rank", "term", "bias",
    "grid", "tile", "port", "part", "form", "list", "info", "link", "plan", "goal",
    "task", "work", "best", "good", "bad", "fair", "poor", "fast", "slow", "full",
    "half", "long", "wide", "deep", "near", "far", "west", "east", "null", "true",
    "false", "two", "one", "ten", "six", "four", "five", "nine", "zero", "crop",
    "tree", "wood", "rock", "sand", "clay", "silt", "lake", "pond", "dam", "well",
    "town", "road", "line", "plot", "bar", "dot", "box", "bin", "log", "exp", "abs",
}

_WATERMARK_RE = re.compile(
    r"(Downloaded from|pubs\.acs\.org/\w+/article-pdf|©\s*\d{4}\s*The Author|XXXX\s*The Author|"
    r"This article is licensed under CC-BY|Published by\s+American Chemical Society|"
    r"■{2,})",
    flags=re.IGNORECASE,
)
_REF_HEADING_RE = re.compile(
    r"^[\s■•●▪\-]*(?:REFERENCES|BIBLIOGRAPHY|BIBLIOGRAFÍA|REFERENCIAS)\b",
    flags=re.IGNORECASE,
)
_POST_REF_HEADING_RE = re.compile(
    r"^[\s■•●▪\-]*(?:AUTHOR\s+CONTRIBUTIONS|COMPETING\s+INTERESTS|CONFLICTS?\s+OF\s+INTEREST|"
    r"FUNDING|ADDITIONAL\s+INFORMATION|DATA\s+AVAILABILITY|ACKNOWLEDGM?ENTS|ACKNOWLEDGEMENTS|"
    r"PUBLISHER['’]S\s+NOTE|INSTITUTIONAL\s+REVIEW\s+BOARD|INFORMED\s+CONSENT|ABBREVIATIONS|APPENDIX)\b",
    flags=re.IGNORECASE,
)
_SIDEBAR_META_RE = re.compile(
    r"\b(?:Academic\s+Editor|Received\s*:|Revised\s*:|Accepted\s*:|Published\s*:|"
    r"Copyright\s*:|Licensee\s+MDPI|open\s+access\s+article|Creative\s+Commons)\b",
    flags=re.IGNORECASE,
)
_AFFIL_META_RE = re.compile(
    r"\b(?:University|Universidad|Institute|Instituto|College|Department|Departamento|"
    r"School\s+of|Laboratory|Center\s+for|Centre\s+for|Hospital|Correspondence\s*:|email\s*:)\b|@",
    flags=re.IGNORECASE,
)
_AUTHOR_INFO_HEADING_RE = re.compile(
    r"^[\s■•●▪\-]*(?:AUTHOR\s+INFORMATION|INFORMACIÓN\s+DE\s+LOS\s+AUTORES)\b",
    flags=re.IGNORECASE,
)
_SECTION_BULLET_PREFIX_RE = re.compile(r"^[\s■•●▪□]+\s*")
_CTRL_PUA_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b\ue000-\uf8ff□■▪●•]+")
_CAPTION_RE = re.compile(
    r"^(?:Figure|Fig\.?|Scheme|Chart|Table|Tabla|Figura|Esquema)\s*(\d+)\s*[\.:]?",
    flags=re.IGNORECASE,
)
_DATE_META_RE = re.compile(r"\b(?:Received|Revised|Accepted|Published|Online)\s*:", flags=re.IGNORECASE)
_LATEX_HBOX_RE = re.compile(r"\$\$\s*\{?\s*\\?\s*hbox\s*\{([^}]+)\}\s*\}?\s*_?\{?([^}$]*)\}?\s*\$\$")

_MATH_FONT_HINTS = (
    "stix", "math", "symbol", "cmsy", "cmex", "cmmi", "cmr10", "msbm", "msam",
    "cambriamath", "latinmodern", "lmmath", "pazomath", "pazo", "pxmi", "txmi", "mtmi", "mtsyn",
)
_BIG_MATH_CHARS = set("∫∑∏√∂∇∮≈≠≤≥∞∝∈∉⊂⊃∪∩→←↔⇌")

_STD_RUNIN_HEADINGS = {
    "notes", "notas", "methods", "results", "discussion", "data availability",
    "acknowledgements", "acknowledgments", "author contributions", "competing interests",
    "conflicts of interest", "funding", "keywords", "abstract", "conclusions", "conclusion",
    "introduction", "corresponding authors", "corresponding author", "authors",
    "supporting information", "references", "palabras clave", "resumen", "conclusiones",
    "conclusión", "resultados", "discusión", "métodos", "agradecimientos",
    "financiamiento", "financiación", "disponibilidad de datos", "conflictos de interés",
}

_SUB_RL_RE = re.compile(r"([₀₁₂₃₄₅₆₇₈₉]+)")
_SUP_RL_RE = re.compile(r"([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+)")
_CHEM_FORMULA_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bCO2\b"), 'CO<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bO2\b"), 'O<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bN2\b"), 'N<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bH2O\b"), 'H<sub rise="1.6" size="6.6">2</sub>O'),
    (re.compile(r"\bH2\b"), 'H<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bNH2\b"), 'NH<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bNH3\b"), 'NH<sub rise="1.6" size="6.6">3</sub>'),
    (re.compile(r"\bCH4\b"), 'CH<sub rise="1.6" size="6.6">4</sub>'),
    (re.compile(r"\bSO2\b"), 'SO<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bNO2\b"), 'NO<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bSiO2\b"), 'SiO<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bTiO2\b"), 'TiO<sub rise="1.6" size="6.6">2</sub>'),
    (re.compile(r"\bAl2O3\b"), 'Al<sub rise="1.6" size="6.6">2</sub>O<sub rise="1.6" size="6.6">3</sub>'),
    (re.compile(r"\bFe2O3\b"), 'Fe<sub rise="1.6" size="6.6">2</sub>O<sub rise="1.6" size="6.6">3</sub>'),
    (re.compile(r"\bCaCO3\b"), 'CaCO<sub rise="1.6" size="6.6">3</sub>'),
    (re.compile(r"\bNaHCO3\b"), 'NaHCO<sub rise="1.6" size="6.6">3</sub>'),
    (re.compile(r"\bξ_?DSC\b"), '<i>ξ</i><sub rise="1.6" size="6.4">DSC</sub>'),
    (re.compile(r"\bξ_?AE\b"), '<i>ξ</i><sub rise="1.6" size="6.4">AE</sub>'),
    (re.compile(r"\bQ_?DSC\b"), '<i>Q</i><sub rise="1.6" size="6.4">DSC</sub>'),
    (re.compile(r"\bk_?ref\b"), '<i>k</i><sub rise="1.6" size="6.4">ref</sub>'),
    (re.compile(r"\bT_?ref\b"), '<i>T</i><sub rise="1.6" size="6.4">ref</sub>'),
    (re.compile(r"\bE_?a\b"), '<i>E</i><sub rise="1.6" size="6.4">a</sub>'),
    (re.compile(r"\bcm3\b"), 'cm<super rise="2.8" size="6.1">3</super>'),
    (re.compile(r"\bm2\b(?=\s*(?:/|g|kg|s|·|\b))"), 'm<super rise="2.8" size="6.1">2</super>'),
    (re.compile(r"\b(g|mol|kg|L|s|h|m|K)([−\-]1)\b"), r'\1<super rise="2.8" size="6.1">−1</super>'),
    (re.compile(r"\b(m|cm)([−\-]2)\b"), r'\1<super rise="2.8" size="6.1">−2</super>'),
    (re.compile(r"\b(m|cm)([−\-]3)\b"), r'\1<super rise="2.8" size="6.1">−3</super>'),
]


class _EditorialRule(Flowable):
    """Regla horizontal editorial fina (accent_primary o gris sutil)."""

    def __init__(
        self,
        width: float,
        color: Any,
        thickness: float = 0.85,
        space_before: float = 2.0,
        space_after: float = 4.0,
    ) -> None:
        super().__init__()
        self.rule_width = max(10.0, width)
        self.rule_color = color
        self.thickness = thickness
        self.spaceBefore = space_before
        self.spaceAfter = space_after
        self.width = self.rule_width
        self.height = max(thickness, 1.0)

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self.rule_width = min(self.rule_width, availWidth) if availWidth > 0 else self.rule_width
        self.width = self.rule_width
        return self.rule_width, self.height

    def draw(self) -> None:
        self.canv.saveState()
        self.canv.setStrokeColor(self.rule_color)
        self.canv.setLineWidth(self.thickness)
        self.canv.line(0, self.height / 2.0, self.rule_width, self.height / 2.0)
        self.canv.restoreState()


def _int_rgb_to_hex(color_int: int) -> str:
    return f"#{color_int & 0xFFFFFF:06x}"


def _rgb_tuple_to_hex(rgb: tuple[float, float, float] | list[float]) -> str:
    r = max(0, min(255, int(round(rgb[0] * 255))))
    g = max(0, min(255, int(round(rgb[1] * 255))))
    b = max(0, min(255, int(round(rgb[2] * 255))))
    return f"#{r:02x}{g:02x}{b:02x}"


def _color_saturation(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return 0.0
    r, g, b = int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0
    mx, mn = max(r, g, b), min(r, g, b)
    return 0.0 if mx == 0 else (mx - mn) / mx


def _color_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return 1.0
    r, g, b = int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _tint_hex(hex_color: str, blend_white: float = 0.88) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "#F4F6F8"
    r = int(round(int(h[0:2], 16) * (1 - blend_white) + 255 * blend_white))
    g = int(round(int(h[2:4], 16) * (1 - blend_white) + 255 * blend_white))
    b = int(round(int(h[4:6], 16) * (1 - blend_white) + 255 * blend_white))
    return f"#{r:02x}{g:02x}{b:02x}"


def _is_serif_font(font_name: str, flags: int = 0) -> bool:
    low = (font_name or "").lower()
    if any(k in low for k in ("myriad", "arial", "helvetica", "calibri", "roboto", "segoe", "liberationsans", "sans", "inter", "verdana", "corbel")):
        return False
    if any(k in low for k in ("times", "arno", "garamond", "minion", "georgia", "palatino", "palladio", "urwpalladio", "cambria", "serif", "charter", "baskerville", "caslon", "century", "book", "nimbusrom", "lmroman", "cmr")):
        return True
    return bool(flags & 4)


def clean_pdf_block(raw_text: str) -> str:
    """Une palabras partidas por guion de fin de línea, normaliza ligaduras y limpia basura LaTeX."""
    txt = _CTRL_PUA_RE.sub("", (raw_text or ""))
    txt = txt.translate(_UNICODE_MATH_NORM)
    txt = txt.replace("\u00ad", "").replace("\u00a0", " ").replace("\u2002", " ").replace("\u2003", " ").replace("\u2009", " ")
    txt = txt.replace("\ufb01", "fi").replace("\ufb02", "fl").replace("\ufb00", "ff")
    txt = txt.replace("\ufb03", "ffi").replace("\ufb04", "ffl")
    txt = _LATEX_HBOX_RE.sub(
        lambda m: f"{m.group(1).strip()}{m.group(2).strip().translate(str.maketrans('0123456789', '₀₁₂₃₄₅₆₇₈₉'))}",
        txt,
    )
    txt = re.sub(r"([A-Za-zÁÉÍÓÚáéíóúñÑ])-\s*\n\s*([a-zA-ZáéíóúñÑ])", r"\1\2", txt)
    txt = re.sub(r"\s*\n\s*", " ", txt)
    txt = re.sub(r"\s+([,.;:!?])", r"\1", txt)
    txt = re.sub(r"\s{2,}", " ", txt).strip()
    return txt


def _clean_inline_spaces(txt: str) -> str:
    txt = clean_pdf_block(txt)
    txt = re.sub(r"\b(CO|O|N|H|SO|NO|CH|SiO|TiO|Al|NH)\s+([234])\b", r"\1\2", txt)
    txt = re.sub(r"°\s*([CFK])\b", r"°\1", txt)
    txt = re.sub(r"\b(CO2|O2|N2|H2O|NH2|NH3|Al2O3|SiO2|TiO2)([A-Za-zÁÉÍÓÚáéíóúñÑ]{2,})", r"\1 \2", txt)
    return txt


def _is_editorial_noise(txt: str) -> bool:
    if not txt or len(txt) < 2:
        return True
    if _WATERMARK_RE.search(txt) and len(txt) < 280:
        return True
    if txt.count("■") >= 2:
        return True
    return False


def _is_table_code_cell(cell: str) -> bool:
    """Detecta celdas numéricas, códigos, siglas o tokens cortos no-palabra para no inventar expansiones."""
    s = (cell or "").strip()
    if not s or len(s) <= 2:
        return True
    if _NO_TRANSLATE_RE.match(s):
        return True
    if re.fullmatch(r"[\d\s.,;:()\-−+%±×/°*<>≤≥]+(?:\s*[a-zA-Z]{1,2})?", s):
        return True
    if re.fullmatch(r"[A-Z0-9][A-Z0-9_\-./+%()]*", s) and len(s) <= 12:
        return True
    if re.fullmatch(r"[a-z0-9\-]+", s) and len(s) <= 5 and s not in _COMMON_SHORT_EN_WORDS:
        return True
    return False


def _compute_col_widths(
    rows: list[list[str]],
    total_width: float,
    font_size: float = 6.6,
    pad_x: float = 3.0,
) -> list[float]:
    n_cols = len(rows[0])
    header = [h.strip().lower() for h in rows[0]]
    max_lens = [1] * n_cols
    max_tok_lens = [1] * n_cols
    for r in rows[:40]:
        for i in range(min(n_cols, len(r))):
            txt_c = str(r[i] or "")
            max_lens[i] = max(max_lens[i], min(len(txt_c), 48))
            toks = re.split(r"[\s/]+", txt_c.strip())
            longest_tok = max((len(t) for t in toks), default=1)
            max_tok_lens[i] = max(max_tok_lens[i], min(longest_tok, 18))
    weights = [max(4.0, float(x)) for x in max_lens]
    s = sum(weights)
    widths = [total_width * (w / s) for w in weights]
    adjusted: list[float] = []
    approx_char_w = font_size * 0.56
    for i, w in enumerate(widths):
        tok_min = max_tok_lens[i] * approx_char_w + 2.0 * pad_x + 1.0
        min_w = min(tok_min, total_width * 0.28)
        min_w = max(min_w, 22.0 if n_cols >= 8 else 32.0)
        if header[i] in ("id", "id_norma"):
            min_w = max(min_w, 1.45 * cm if n_cols < 8 else 24.0)
        elif "fecha" in header[i]:
            min_w = max(min_w, 1.55 * cm)
        elif header[i] == "estado":
            min_w = max(min_w, 1.65 * cm)
        adjusted.append(max(min_w, w))
    scale = total_width / sum(adjusted)
    return [w * scale for w in adjusted]


def _format_scientific_rl(text: str, link_hex: str | None = None, highlight_refs: bool = True, format_cites: bool = False) -> str:
    """Escapa texto para ReportLab y formatea fórmulas químicas, sub/superíndices y citas."""
    t = _CTRL_PUA_RE.sub("", (text or "")).translate(_UNICODE_MATH_NORM).strip()
    t = _LATEX_HBOX_RE.sub(
        lambda m: f"{m.group(1).strip()}{m.group(2).strip().translate(str.maketrans('0123456789', '₀₁₂₃₄₅₆₇₈₉'))}",
        t,
    )
    escaped = html.escape(t)
    escaped = _SUB_RL_RE.sub(lambda m: f'<sub rise="1.6" size="6.6">{m.group(1).translate(_SUB_MAP)}</sub>', escaped)
    escaped = _SUP_RL_RE.sub(lambda m: f'<super rise="2.8" size="6.1">{m.group(1).translate(_SUP_MAP)}</super>', escaped)
    escaped = re.sub(r"`([^`]+)`", r'<font name="Courier" size="7.8">\1</font>', escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<i>\1</i>", escaped)
    for pat, repl in _CHEM_FORMULA_PATTERNS:
        escaped = pat.sub(repl, escaped)
    if format_cites and link_hex:
        def _cite_repl(m: re.Match[str]) -> str:
            pre, num = m.group(1), m.group(2)
            if re.fullmatch(r"(?:19|20)\d{2}", num):
                return m.group(0)
            return f'{pre}<font color="{link_hex}"><super rise="2.8" size="6.0">{num}</super></font>'
        escaped = re.sub(
            r"((?<=[a-záéíóúñA-ZÁÉÍÓÚÑ])[.,;]|(?<=\))[.,;]?|(?<=al\.))(\d{1,2}(?:[–\-,]\d{1,2})*)(?=[\s\.,;:)]|$)",
            _cite_repl,
            escaped,
        )
        escaped = re.sub(
            r"(\d{1,2}\s*[–\-]\s*)<super[^>]*>(\d{1,2})</super>",
            lambda m: f'<font color="{link_hex}"><super rise="2.8" size="6.0">{re.sub(chr(32), "", m.group(1))}{m.group(2)}</super></font>',
            escaped,
        )
        escaped = re.sub(
            r"(?<=[a-záéíóúñ])(\d{1,2}(?:[–\-,]\d{1,2})+)(?=[\s\.,;:)]|$)",
            lambda m: f'<font color="{link_hex}"><super rise="2.8" size="6.0">{m.group(1)}</super></font>',
            escaped,
        )
    escaped = re.sub(r"(</sub>)([A-Za-zÁÉÍÓÚáéíóúñÑ]{2,})", r"\1 \2", escaped)
    escaped = re.sub(r"(</super>)([A-ZÁÉÍÓÚ]{1}[a-zÁÉÍÓÚáéíóúñÑ])", r"\1 \2", escaped)
    if highlight_refs and link_hex:
        escaped = re.sub(
            r"\b((?:Figura|Fig\.?|Tabla|Esquema|Ec\.?|eq\.?)\s*\d+[a-zA-Z]?)\b",
            rf'<font color="{link_hex}">\1</font>',
            escaped,
        )
    return escaped


def _extract_block_text_with_scripts(block: dict[str, Any]) -> str:
    """Reconstruye el texto de un bloque PyMuPDF filtrando spans rotados y preservando super/subíndices."""
    lines_out: list[str] = []
    for ln in block.get("lines", []):
        direction = ln.get("dir", (1.0, 0.0))
        if abs(direction[0]) < 0.85:
            continue
        spans = [s for s in ln.get("spans", []) if (s.get("text") or "")]
        if not spans:
            continue
        non_empty = [s for s in spans if s["text"].strip()]
        if not non_empty:
            continue
        sizes = sorted(s["size"] for s in non_empty)
        base_size = sizes[len(sizes) // 2]
        origins_y = sorted(s["origin"][1] for s in non_empty if s["size"] >= base_size * 0.92)
        base_y = origins_y[len(origins_y) // 2] if origins_y else non_empty[0]["origin"][1]

        parts: list[str] = []
        for s in spans:
            st = s["text"]
            sz = s["size"]
            oy = s["origin"][1]
            if sz > 18 and st.strip() in ("■", "●", "▪", "□"):
                continue
            if st.strip() and sz < base_size * 0.82:
                dy = oy - base_y
                if dy > 1.2 and re.fullmatch(r"[0-9]+", st.strip()):
                    parts.append(st.strip().translate(str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")))
                    if st.endswith(" "):
                        parts.append(" ")
                    continue
                if dy < -1.8 and re.fullmatch(r"[0-9+\-]+", st.strip()):
                    parts.append(st.strip().translate(str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")))
                    if st.endswith(" "):
                        parts.append(" ")
                    continue
            parts.append(st)
        line_txt = "".join(parts)
        if line_txt.strip():
            lines_out.append(line_txt.rstrip())
    return _clean_inline_spaces("\n".join(lines_out))


def _is_math_span_only_punct(txt: str) -> bool:
    return bool(re.fullmatch(r"[\s–—−\-+±×·÷°'\"′″()\[\]{},.;:]+", txt))


def _extract_equation_rects(
    page: pymupdf.Page,
    ref_y_start: float | None = None,
    body_top: float = 52.0,
    body_bot: float = 755.0,
    exclude_rects: list[pymupdf.Rect] | None = None,
    is_two_col: bool = True,
) -> list[pymupdf.Rect]:
    """Detecta ecuaciones en display (incluyendo fracciones/integrales multiparte) para recortarlas a 300 DPI."""
    raw_eq: list[pymupdf.Rect] = []
    d = page.get_text("dict")
    mid_x = page.rect.width / 2.0
    excl = [pymupdf.Rect(r.x0 - 4, r.y0 - 4, r.x1 + 4, r.y1 + 4) for r in (exclude_rects or [])]

    for b in d.get("blocks", []):
        if b.get("type") != 0:
            continue
        bb = pymupdf.Rect(b["bbox"])
        if bb.y1 < body_top or bb.y0 > body_bot:
            continue
        if ref_y_start is not None and bb.y0 >= ref_y_start:
            continue
        if any(bb.intersects(ex) for ex in excl):
            continue
        spans = [
            s for ln in b.get("lines", []) if abs(ln.get("dir", (1.0, 0.0))[0]) >= 0.85
            for s in ln.get("spans", []) if s.get("text", "").strip()
        ]
        if not spans:
            continue
        full_txt = " ".join(s["text"].strip() for s in spans)
        if len(full_txt) > 190:
            continue
        if _CAPTION_RE.match(full_txt) or _REF_HEADING_RE.match(full_txt):
            continue

        total_chars = sum(len(s["text"].strip()) for s in spans) or 1
        math_chars = 0
        non_punct_math_chars = 0
        for s in spans:
            fn = s.get("font", "").lower()
            st = s["text"].strip()
            if any(h in fn for h in _MATH_FONT_HINTS):
                math_chars += len(st)
                if not _is_math_span_only_punct(st):
                    non_punct_math_chars += len(st)

        has_big_math = any(c in full_txt for c in _BIG_MATH_CHARS)
        has_eq_tag = bool(re.search(r"\(\d{1,2}\)\s*$", full_txt))
        has_eq_sign = "=" in full_txt
        if non_punct_math_chars == 0 and not has_big_math:
            continue
        ratio = math_chars / total_chars
        is_eq = (
            (has_big_math and len(full_txt) < 140)
            or (has_eq_tag and ratio >= 0.12 and (has_eq_sign or non_punct_math_chars >= 2))
            or (ratio >= 0.45 and has_eq_sign and len(full_txt) < 110)
            or (ratio >= 0.65 and non_punct_math_chars >= 4 and len(full_txt) < 70)
        )
        if is_eq:
            raw_eq.append(bb)

    if not raw_eq:
        return []

    def _col_id(r: pymupdf.Rect) -> int:
        if not is_two_col or r.width > page.rect.width * 0.65:
            return 2
        return 0 if r.x0 < mid_x else 1

    merged: list[pymupdf.Rect] = []
    for r in sorted(raw_eq, key=lambda x: (_col_id(x), x.y0, x.x0)):
        placed = False
        for i, m in enumerate(merged):
            same_col = (_col_id(r) == _col_id(m)) or (_col_id(r) == 2) or (_col_id(m) == 2)
            v_gap = max(0.0, r.y0 - m.y1, m.y0 - r.y1)
            if same_col and v_gap <= (10.0 if not is_two_col else 18.0):
                merged[i] = m | r
                placed = True
                break
        if not placed:
            merged.append(pymupdf.Rect(r))

    _eq_prose_start_re = re.compile(r"^(?:where|donde|with|for|in\s+which|here|and|or|from|note|fig\.?|figure|table|tabla)\b", re.I)
    final_eqs: list[pymupdf.Rect] = []
    for eq in merged:
        ec = _col_id(eq)
        for _pass in range(2):
            eq_cy = (eq.y0 + eq.y1) / 2.0
            for b in d.get("blocks", []):
                if b.get("type") != 0:
                    continue
                bb = pymupdf.Rect(b["bbox"])
                if any(bb.intersects(ex) for ex in excl):
                    continue
                if bb.y1 < eq.y0 - 14 or bb.y0 > eq.y1 + 14:
                    continue
                if ec != 2 and _col_id(bb) != ec:
                    continue
                raw_bt = " ".join(
                    s["text"].strip() for ln in b.get("lines", []) for s in ln.get("spans", []) if s.get("text", "").strip()
                )
                bt = _CTRL_PUA_RE.sub("", raw_bt).strip()
                if not bt:
                    continue
                bb_cy = (bb.y0 + bb.y1) / 2.0
                if re.fullmatch(r"\(\d{1,2}\)", bt) and abs(bb_cy - eq_cy) <= 18.0:
                    eq = eq | bb
                    continue
                has_mf = any(
                    h in s.get("font", "").lower()
                    for ln in b.get("lines", [])
                    for s in ln.get("spans", [])
                    for h in _MATH_FONT_HINTS
                )
                has_eq_sym = bool(re.search(r"[=−+\(\)\[\]∑∫√∆Δ]", bt)) or bool(re.search(r"\(\d{1,2}\)\s*$", bt))
                if len(bt) <= 95 and not _eq_prose_start_re.match(bt) and (has_mf or has_eq_sym):
                    if bb.y0 >= eq.y0 - 16 and bb.y1 <= eq.y1 + 16:
                        eq = eq | bb
        pad_l, pad_r, pad_t, pad_b = 5.0, 6.0, 4.5, 4.5
        clipped = pymupdf.Rect(
            max(0.0, eq.x0 - pad_l),
            max(0.0, eq.y0 - pad_t),
            min(page.rect.width, eq.x1 + pad_r),
            min(page.rect.height, eq.y1 + pad_b),
        )
        if clipped.width >= 35 and clipped.height >= 12:
            final_eqs.append(clipped)
    return final_eqs


def _table_has_heavy_math(page: pymupdf.Page, table_rect: pymupdf.Rect) -> bool:
    """Detecta tablas con ecuaciones incrustadas para recortarlas a 300 DPI sin corromper símbolos."""
    big_hits = 0
    math_chars = 0
    for b in page.get_text("dict").get("blocks", []):
        if b.get("type") != 0:
            continue
        bb = pymupdf.Rect(b["bbox"])
        if not bb.intersects(table_rect):
            continue
        for ln in b.get("lines", []):
            for s in ln.get("spans", []):
                st = (s.get("text") or "").strip()
                if not st:
                    continue
                fn = s.get("font", "").lower()
                big_hits += sum(1 for ch in st if ch in _BIG_MATH_CHARS)
                if any(h in fn for h in _MATH_FONT_HINTS) and not _is_math_span_only_punct(st):
                    math_chars += len(st)
    return big_hits >= 2 or math_chars >= 10


def _extract_vector_figure_rects(page: pymupdf.Page, exclude_rects: list[pymupdf.Rect], body_top: float, body_bot: float) -> list[pymupdf.Rect]:
    """Detecta esquemas químicos o figuras vectoriales vía page.get_drawings() agrupando trazos cercanos."""
    pw, ph = page.rect.width, page.rect.height
    raw_rects: list[pymupdf.Rect] = []
    try:
        drawings = page.get_drawings()
    except Exception:
        return []

    excl_pad = [pymupdf.Rect(ex.x0 - 4, ex.y0 - 4, ex.x1 + 4, ex.y1 + 4) for ex in exclude_rects]
    for dr in drawings:
        r = pymupdf.Rect(dr["rect"])
        if r.is_empty or r.y1 < body_top or r.y0 > body_bot:
            continue
        if r.width > pw * 0.75 and r.height > ph * 0.12:
            continue
        if r.height <= 3.5 or r.width <= 3.5:
            continue
        if any(r.intersects(ex) for ex in excl_pad):
            continue
        raw_rects.append(r)

    if len(raw_rects) > 500:
        raw_rects = [r for r in raw_rects if r.width >= 6.0 and r.height >= 6.0]
    if len(raw_rects) > 650:
        return []
    if len(raw_rects) < 8:
        return []

    n = len(raw_rects)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    gap = 14.0
    for i in range(n):
        ri = pymupdf.Rect(raw_rects[i].x0 - gap, raw_rects[i].y0 - gap, raw_rects[i].x1 + gap, raw_rects[i].y1 + gap)
        for j in range(i + 1, n):
            if ri.intersects(raw_rects[j]):
                union(i, j)

    clusters: dict[int, list[pymupdf.Rect]] = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(raw_rects[i])

    out_rects: list[pymupdf.Rect] = []
    for rects in clusters.values():
        if len(rects) < 8:
            continue
        bbox = rects[0]
        for r in rects[1:]:
            bbox = bbox | r
        if bbox.width * bbox.height < 4500 or bbox.width < 60 or bbox.height < 45:
            continue
        for b in page.get_text("dict").get("blocks", []):
            if b.get("type") != 0:
                continue
            tb = pymupdf.Rect(b["bbox"])
            expanded = pymupdf.Rect(bbox.x0 - 12, bbox.y0 - 12, bbox.x1 + 12, bbox.y1 + 12)
            if expanded.intersects(tb):
                txt = " ".join(s["text"].strip() for ln in b.get("lines", []) for s in ln.get("spans", []) if s.get("text", "").strip())
                if len(txt) <= 40 and not _CAPTION_RE.match(txt):
                    bbox = bbox | tb
        out_rects.append(
            pymupdf.Rect(
                max(0.0, bbox.x0 - 4),
                max(0.0, bbox.y0 - 4),
                min(pw, bbox.x1 + 4),
                min(ph, bbox.y1 + 4),
            )
        )
    return out_rects


def _crop_page_region_png(page: pymupdf.Page, rect: pymupdf.Rect, out_path: Path, dpi: int = 300) -> tuple[float, float]:
    clipped = rect & page.rect
    if clipped.is_empty:
        return 0.0, 0.0
    pix = page.get_pixmap(dpi=dpi, clip=clipped, alpha=False)
    pix.save(str(out_path))
    return clipped.width, clipped.height


def _detect_two_column_page(blocks: list[Any], page_width: float, page_height: float = 800.0) -> bool:
    """Detecta 2 columnas reales usando solo bloques de prosa (ignora celdas de tabla y barras laterales)."""
    mid = page_width / 2.0
    prose_blocks = [
        b for b in blocks
        if b[6] == 0
        and len(str(b[4]).strip()) >= 100
        and (b[2] - b[0]) < page_width * 0.52
        and b[3] > 60
        and b[1] < page_height - 55
    ]
    left = [b for b in prose_blocks if b[2] <= mid + 24]
    right = [b for b in prose_blocks if b[0] >= mid - 24]
    return len(left) >= 2 and len(right) >= 2


def _norm_band_text(raw: str) -> str:
    s = re.sub(r"\b\d+\s+of\s+\d+\b", "# of #", clean_pdf_block(raw), flags=re.I)
    s = re.sub(r"\b(?:[A-Z]|\d{1,3})\b", "#", s)
    return s


def _extract_editorial_profile(src: pymupdf.Document) -> dict[str, Any]:
    """Analiza dinámicamente paleta de colores, tipografía, geometría y encabezado/pie del paper original."""
    p0 = src[0]
    pw, ph = p0.rect.width, p0.rect.height

    two_col_votes = sum(
        1
        for i in range(min(4, len(src)))
        if _detect_two_column_page(src[i].get_text("blocks"), src[i].rect.width, src[i].rect.height)
    )
    is_two_col = two_col_votes >= 1

    body_fonts: Counter[str] = Counter()
    body_sizes: Counter[float] = Counter()
    heading_fonts: Counter[str] = Counter()
    heading_colors: Counter[str] = Counter()
    link_colors: Counter[str] = Counter()
    left_x0s: list[float] = []
    right_x1s: list[float] = []
    col_l_max_x: list[float] = []
    col_r_min_x: list[float] = []
    mid_x = pw / 2.0

    for pi in range(min(5, len(src))):
        pg = src[pi]
        d = pg.get_text("dict")
        for b in d.get("blocks", []):
            if b.get("type") != 0:
                continue
            bb = pymupdf.Rect(b["bbox"])
            if bb.y1 < 55 or bb.y0 > ph - 50 or bb.x0 > pw - 35:
                continue
            spans = [
                s for ln in b.get("lines", []) if abs(ln.get("dir", (1.0, 0.0))[0]) >= 0.85
                for s in ln.get("spans", []) if s.get("text", "").strip()
            ]
            if not spans:
                continue
            txt_full = " ".join(s["text"].strip() for s in spans)
            if len(txt_full) > 80 and bb.y0 > 95 and (pi > 0 or len(src) == 1):
                if bb.x0 < 120:
                    left_x0s.append(bb.x0)
                if bb.x1 > pw - 120:
                    right_x1s.append(bb.x1)
                if is_two_col:
                    if bb.x1 < mid_x + 15:
                        col_l_max_x.append(bb.x1)
                    elif bb.x0 > mid_x - 15:
                        col_r_min_x.append(bb.x0)

            for s in spans:
                st = s["text"].strip()
                if len(st) < 2:
                    continue
                fn = s.get("font", "")
                sz = round(s.get("size", 9.5), 1)
                hx = _int_rgb_to_hex(s.get("color", 0))
                sat = _color_saturation(hx)
                lum = _color_luminance(hx)
                is_bold = ("bold" in fn.lower()) or ("smbd" in fn.lower()) or ("semibold" in fn.lower()) or bool(s.get("flags", 0) & 16)

                if len(st) >= 8 and 7.5 <= sz <= 11.5 and not is_bold:
                    body_fonts[fn] += len(st)
                    body_sizes[sz] += len(st)
                if (is_bold or sz >= 10.2) and len(st) >= 3 and re.search(r"[A-Za-z]", st):
                    if pi > 0 or bb.y0 > 100:
                        heading_fonts[fn] += len(st)
                        if sat >= 0.25 and lum < 0.85:
                            heading_colors[hx] += len(st)
                if sat >= 0.25 and lum < 0.80 and (
                    sz <= 8.5 or "doi" in st.lower() or "http" in st.lower() or re.match(r"^(?:fig|eq|table)", st.lower())
                ):
                    link_colors[hx] += len(st)

    accent_primary = heading_colors.most_common(1)[0][0] if heading_colors else "#1E4E79"
    accent_link = "#1655A3"
    for hx, _cnt in link_colors.most_common():
        if hx != accent_primary:
            accent_link = hx
            break

    callout_fill = _tint_hex(accent_primary, 0.90)
    callout_rect: pymupdf.Rect | None = None
    best_area = 0.0
    for dr in p0.get_drawings():
        fill = dr.get("fill")
        if not fill or len(fill) < 3:
            continue
        r = pymupdf.Rect(dr["rect"])
        if r.width < pw * 0.58 or r.height < 60 or r.height > ph * 0.55:
            continue
        if r.y0 < 120 or r.y1 > ph - 60:
            continue
        hx = _rgb_tuple_to_hex(fill[:3])
        lum = _color_luminance(hx)
        if 0.80 <= lum < 0.992:
            area = r.width * r.height
            if area > best_area:
                best_area = area
                callout_fill = hx
                callout_rect = r

    left_x0s.sort()
    right_x1s.sort()
    margin_l = left_x0s[len(left_x0s) // 4] if left_x0s else 46.0
    margin_r = (pw - right_x1s[int(len(right_x1s) * 0.75)]) if right_x1s else 46.0
    margin_x = max(36.0, min(58.0, (margin_l + margin_r) / 2.0))
    if is_two_col and col_l_max_x and col_r_min_x:
        l_edge = sorted(col_l_max_x)[int(len(col_l_max_x) * 0.8)]
        r_edge = sorted(col_r_min_x)[len(col_r_min_x) // 5]
        gutter = max(14.0, min(28.0, r_edge - l_edge))
    else:
        gutter = 18.0

    dom_body_font = body_fonts.most_common(1)[0][0] if body_fonts else "Times"
    dom_head_font = heading_fonts.most_common(1)[0][0] if heading_fonts else "Helvetica"
    body_size = body_sizes.most_common(1)[0][0] if body_sizes else 9.5
    body_size = max(8.3, min(10.0, body_size - 0.5))

    header_left = ""
    header_center = ""
    header_right = ""
    footer_left = ""
    footer_doi = ""
    if len(src) >= 2:
        p1 = src[1]
        for b in p1.get_text("dict").get("blocks", []):
            if b.get("type") != 0:
                continue
            bb = pymupdf.Rect(b["bbox"])
            t = " ".join(
                s["text"].strip() for ln in b.get("lines", []) if abs(ln.get("dir", (1, 0))[0]) >= 0.85
                for s in ln.get("spans", []) if s["text"].strip()
            )
            if not t:
                continue
            if bb.y1 < 54:
                t_hdr = re.sub(r"\b\d+\s+of\s+\d+\b", "", t, flags=re.I)
                t_hdr = re.sub(r"\s+([,.;:])", r"\1", re.sub(r"\s{2,}", " ", t_hdr)).strip()
                m_url = re.search(r"(\S+\.(?:org|com|edu|gov)/\S+)", t_hdr)
                if m_url:
                    header_center = m_url.group(1)
                    before = t_hdr[:m_url.start()].strip()
                    after = t_hdr[m_url.end():].strip()
                    if before:
                        header_left = before
                    if after:
                        header_right = after
                elif bb.x0 < pw * 0.35:
                    header_left = t_hdr
                elif bb.x0 > pw * 0.72:
                    header_right = t_hdr
                else:
                    header_center = t_hdr
            elif bb.y0 > ph - 48:
                m_doi = re.search(r"(https?://doi\.org/\S+|10\.\d{4,}/\S+)", t)
                if m_doi and not footer_doi:
                    footer_doi = m_doi.group(1)
                if not footer_left:
                    cleaned_f = re.sub(r"https?://doi\.org/\S+|10\.\d{4,}/\S+", "", t)
                    cleaned_f = re.sub(r"\s*\|\s*$", "", cleaned_f).strip()
                    cleaned_f = re.sub(r"^[A-Z0-9]{1,3}\s+", "", cleaned_f).strip()
                    cleaned_f = re.sub(r"\s+[A-Z0-9]{1,3}$", "", cleaned_f).strip()
                    cleaned_f = re.sub(r"\s*\|\s*$", "", cleaned_f).strip()
                    cleaned_f = re.sub(r"\s{2,}", " ", cleaned_f)
                    if len(cleaned_f) > 5:
                        footer_left = cleaned_f

    band_counter: Counter[str] = Counter()
    for pg in src:
        for b in pg.get_text("blocks"):
            if b[6] != 0:
                continue
            if b[3] < 56 or b[1] > pg.rect.height - 50:
                norm = _norm_band_text(str(b[4]))
                if norm:
                    band_counter[norm] += 1
    repeated_band_norms = {k for k, v in band_counter.items() if v >= 3}

    p0_blocks = p0.get_text("dict").get("blocks", [])
    title_candidates: list[tuple[pymupdf.Rect, float]] = []
    best_t_sz = 0.0
    for b in p0_blocks:
        if b.get("type") != 0:
            continue
        bb = pymupdf.Rect(b["bbox"])
        if bb.y0 < 50 or bb.y0 > 280 or bb.x0 > pw - 40:
            continue
        spans = [
            s for ln in b.get("lines", []) if abs(ln.get("dir", (1, 0))[0]) >= 0.85
            for s in ln.get("spans", []) if s["text"].strip()
        ]
        if not spans:
            continue
        b_txt = " ".join(s["text"].strip() for s in spans)
        if bb.x1 < pw * 0.25 and len(b_txt) <= 15:
            continue
        max_sz = max(s["size"] for s in spans)
        if max_sz >= 12.5:
            title_candidates.append((bb, max_sz))
            if max_sz > best_t_sz:
                best_t_sz = max_sz

    title_block_y0 = 110.0
    title_block_y1 = 165.0
    if title_candidates:
        t_parts = sorted([(bb, sz) for bb, sz in title_candidates if sz >= best_t_sz * 0.90], key=lambda x: x[0].y0)
        title_block_y0 = t_parts[0][0].y0
        title_block_y1 = t_parts[0][0].y1
        for bb, _sz in t_parts[1:]:
            if bb.y0 <= title_block_y1 + 14.0:
                title_block_y1 = max(title_block_y1, bb.y1)

    return {
        "page_w": pw,
        "page_h": ph,
        "margin_x": margin_x,
        "gutter": gutter,
        "is_two_col": is_two_col,
        "body_top": 58.0,
        "body_bot": ph - 48.0,
        "body_is_serif": _is_serif_font(dom_body_font),
        "head_is_serif": _is_serif_font(dom_head_font),
        "body_size": body_size,
        "accent_primary": accent_primary,
        "accent_link": accent_link,
        "callout_fill": callout_fill,
        "callout_rect": callout_rect,
        "title_y0": title_block_y0,
        "title_y1": title_block_y1,
        "header_left": header_left,
        "header_center": header_center,
        "header_right": header_right or "Artículo",
        "footer_left": footer_left,
        "footer_doi": footer_doi,
        "repeated_band_norms": repeated_band_norms,
    }


def _build_fl_styles(profile: dict[str, Any]) -> dict[str, ParagraphStyle]:
    """Construye estilos ReportLab fieles a la jerarquía editorial y paleta extraída."""
    fams = register_unicode_fonts()
    bfam = fams["serif"] if profile["body_is_serif"] else fams["sans"]
    hfam = fams["serif"] if profile["head_is_serif"] else fams["sans"]
    accent = colors.HexColor(profile["accent_primary"])
    link_c = colors.HexColor(profile["accent_link"])
    body_sz = profile["body_size"]

    return {
        "title": ParagraphStyle(
            "FLTitle",
            fontName=hfam["bold"],
            fontSize=15.0,
            leading=18.2,
            textColor=colors.HexColor("#111111"),
            spaceBefore=4,
            spaceAfter=4,
            alignment=TA_LEFT,
        ),
        "authors": ParagraphStyle(
            "FLAuthors",
            fontName=bfam["normal"],
            fontSize=10.8,
            leading=13.5,
            textColor=colors.HexColor("#1A1A1A"),
            spaceBefore=1,
            spaceAfter=5,
            alignment=TA_LEFT,
        ),
        "abstract": ParagraphStyle(
            "FLAbstract",
            fontName=bfam["normal"],
            fontSize=round(max(8.1, body_sz - 0.2), 2),
            leading=round(max(8.1, body_sz - 0.2) * 1.28, 2),
            textColor=colors.HexColor("#1A1A1A"),
            alignment=TA_JUSTIFY,
            spaceAfter=2,
        ),
        "keywords": ParagraphStyle(
            "FLKeywords",
            fontName=bfam["italic"],
            fontSize=round(max(7.9, body_sz - 0.3), 2),
            leading=round(max(7.9, body_sz - 0.3) * 1.26, 2),
            textColor=colors.HexColor("#1A1A1A"),
            alignment=TA_LEFT,
            spaceBefore=3,
            spaceAfter=1,
        ),
        "h1": ParagraphStyle(
            "FLH1",
            fontName=hfam["bold"],
            fontSize=9.8,
            leading=12.0,
            textColor=accent,
            spaceBefore=8.5,
            spaceAfter=2.8,
            keepWithNext=True,
            alignment=TA_LEFT,
        ),
        "h2": ParagraphStyle(
            "FLH2",
            fontName=hfam["bold"],
            fontSize=8.9,
            leading=11.0,
            textColor=accent,
            spaceBefore=6.0,
            spaceAfter=2.0,
            keepWithNext=True,
            alignment=TA_LEFT,
        ),
        "body": ParagraphStyle(
            "FLBody",
            fontName=bfam["normal"],
            fontSize=body_sz,
            leading=round(body_sz * 1.28, 2),
            textColor=colors.HexColor("#141414"),
            alignment=TA_JUSTIFY if profile["is_two_col"] else TA_LEFT,
            spaceAfter=3.4,
        ),
        "caption": ParagraphStyle(
            "FLCaption",
            fontName=bfam["normal"],
            fontSize=round(max(7.5, body_sz - 1.0), 2),
            leading=round(max(7.5, body_sz - 1.0) * 1.27, 2),
            textColor=colors.HexColor("#1E1E1E"),
            alignment=TA_JUSTIFY,
            spaceBefore=2.5,
            spaceAfter=2.5,
        ),
        "meta_dates": ParagraphStyle(
            "FLDates",
            fontName=bfam["normal"],
            fontSize=7.4,
            leading=9.4,
            textColor=colors.HexColor("#222222"),
            alignment=TA_LEFT,
            spaceBefore=1.5,
            spaceAfter=2.0,
        ),
        "ref_item": ParagraphStyle(
            "FLRefItem",
            fontName=bfam["normal"],
            fontSize=6.95,
            leading=8.3,
            leftIndent=13,
            firstLineIndent=-13,
            textColor=colors.HexColor("#1E1E1E"),
            alignment=TA_LEFT,
            spaceAfter=1.1,
        ),
        "th": ParagraphStyle(
            "FLTH",
            fontName=hfam["bold"],
            fontSize=7.4,
            leading=9.2,
            textColor=colors.white,
        ),
        "td": ParagraphStyle(
            "FLTD",
            fontName=bfam["normal"],
            fontSize=7.0,
            leading=8.6,
            textColor=colors.HexColor("#1A1A1A"),
            wordWrap=None,
        ),
        "note": ParagraphStyle(
            "FLNote",
            fontName=bfam["normal"],
            fontSize=7.9,
            leading=10.0,
            textColor=link_c,
            spaceAfter=2.5,
        ),
    }


def _make_fl_page_chrome(profile: dict[str, Any], target_lang: str, src_name: str, is_first_page: bool = False):
    """Dibuja encabezado y pie editoriales limpios fieles a la paleta del journal."""
    pw, ph = profile["page_w"], profile["page_h"]
    mx = profile["margin_x"]
    accent = colors.HexColor(profile["accent_primary"])
    link_c = colors.HexColor(profile["accent_link"])
    fams = register_unicode_fonts()
    sans_n = fams["sans"]["normal"]
    sans_b = fams["sans"]["bold"]

    hdr_left = (profile["header_left"] or src_name)[:48]
    hdr_center = (profile["header_center"] or "")[:44]
    hdr_badge = "Artículo" if target_lang == "es" and profile["header_right"].lower() == "article" else profile["header_right"][:16]
    ftr_left = (profile["footer_left"] or f"Traducción ({target_lang.upper()}) · {src_name}")[:72]
    ftr_doi = profile["footer_doi"][:64]

    def _draw(canvas, doc):
        canvas.saveState()
        if not is_first_page and doc.page > 1:
            y_rule = ph - 43.0
            canvas.setStrokeColor(accent)
            canvas.setLineWidth(0.75)
            canvas.line(mx, y_rule, pw - mx, y_rule)
            canvas.setFont(sans_b, 7.2)
            canvas.setFillColor(accent)
            canvas.drawString(mx, y_rule + 4.0, hdr_left)
            if hdr_center:
                canvas.setFont(sans_n, 6.8)
                canvas.setFillColor(accent)
                canvas.drawCentredString(pw / 2.0, y_rule + 4.0, hdr_center)
            bw = max(36.0, len(hdr_badge) * 4.6 + 10.0)
            bh = 11.0
            canvas.setFillColor(accent)
            canvas.rect(pw - mx - bw, y_rule + 0.5, bw, bh, stroke=0, fill=1)
            canvas.setFont(sans_b, 6.6)
            canvas.setFillColor(colors.white)
            canvas.drawCentredString(pw - mx - bw / 2.0, y_rule + 3.4, hdr_badge)

        y_foot_line = 31.0
        canvas.setStrokeColor(colors.HexColor("#D4D4D8"))
        canvas.setLineWidth(0.45)
        canvas.line(mx, y_foot_line, pw - mx, y_foot_line)
        canvas.setFont(sans_n, 6.4)
        canvas.setFillColor(colors.HexColor("#4B5563"))
        canvas.drawString(mx, 19.5, ftr_left)
        if ftr_doi:
            canvas.setFillColor(link_c)
            canvas.drawCentredString(pw * 0.62, 19.5, ftr_doi)
        canvas.setFont(sans_b, 6.7)
        canvas.setFillColor(colors.HexColor("#1F2937"))
        canvas.drawRightString(pw - mx, 19.5, f"Pág. {doc.page}")
        canvas.restoreState()

    return _draw


def split_reference_entries(raw_blocks: list[str]) -> list[str]:
    """Combina y divide de forma exacta referencias numeradas (1), [1] o 1. sin perder ninguna."""
    combined = " ".join(_clean_inline_spaces(b) for b in raw_blocks if b.strip())
    combined = re.sub(r"\s{2,}", " ", combined).strip()
    if not combined:
        return []
    paren_hits = len(re.findall(r"(?:^|\s)\(\d{1,3}\)\s+[A-ZÁÉÍÓÚ]", combined))
    bracket_hits = len(re.findall(r"(?:^|\s)\[\d{1,3}\]\s+[A-ZÁÉÍÓÚ]", combined))

    dotted_starts: list[int] = []
    expected = 1
    for m in re.finditer(r"(?:^|\s)(\d{1,3})\.\s+(?=[A-Za-zÁÉÍÓÚáéíóúÑñ\"'“‘\[])", combined):
        n = int(m.group(1))
        if n == expected or (expected > 1 and expected < n <= expected + 2):
            pos = m.start()
            if combined[pos:pos + 1].isspace():
                pos += 1
            dotted_starts.append(pos)
            expected = n + 1

    if len(dotted_starts) >= max(3, paren_hits, bracket_hits):
        parts = [
            combined[dotted_starts[i]:(dotted_starts[i + 1] if i + 1 < len(dotted_starts) else len(combined))].strip()
            for i in range(len(dotted_starts))
        ]
    elif paren_hits >= max(3, bracket_hits):
        parts = re.split(r"(?=(?:^|\s)\(\d{1,3}\)\s+)", combined)
    elif bracket_hits >= 3:
        parts = re.split(r"(?=(?:^|\s)\[\d{1,3}\]\s+)", combined)
    else:
        return [_clean_inline_spaces(b) for b in raw_blocks if b.strip()]
    cleaned = [p.strip() for p in parts if p.strip()]
    return cleaned if len(cleaned) >= 2 else [_clean_inline_spaces(b) for b in raw_blocks if b.strip()]


def _expand_booktabs_rows(raw_rows: list[list[Any]]) -> tuple[list[list[str]], bool]:
    """Expande filas booktabs con '\\n' alineados; indica needs_crop=True si los conteos difieren."""
    nl_total = sum(str(c or "").count("\n") for r in raw_rows for c in r)
    if nl_total == 0:
        return [[_clean_inline_spaces(str(c or "")) for c in r] for r in raw_rows], False
    expanded: list[list[str]] = []
    uneven = False
    for r in raw_rows:
        splits = [str(c or "").split("\n") for c in r]
        line_counts = {len([ln for ln in sp if ln.strip()]) for sp in splits if any(ln.strip() for ln in sp)}
        if not line_counts or line_counts == {1}:
            expanded.append([_clean_inline_spaces(str(c or "")) for c in r])
            continue
        if len(line_counts) == 1:
            k = next(iter(line_counts))
            ok_align = all((len(sp) == k) or all(not ln.strip() for ln in sp) for sp in splits)
            if ok_align:
                for li in range(k):
                    expanded.append([_clean_inline_spaces(sp[li] if li < len(sp) else "") for sp in splits])
                continue
        uneven = True
        expanded.append([_clean_inline_spaces(str(c or "")) for c in r])
    return expanded, (uneven and nl_total >= 6)


def _merge_touching_rects(rects: list[pymupdf.Rect], gap: float = 12.0) -> list[pymupdf.Rect]:
    """Une tiles raster adyacentes/pegados (ej. mapas divididos vertical u horizontalmente)."""
    if len(rects) <= 1:
        return rects
    cur = [pymupdf.Rect(r) for r in rects]
    changed = True
    while changed:
        changed = False
        out: list[pymupdf.Rect] = []
        used = [False] * len(cur)
        for i in range(len(cur)):
            if used[i]:
                continue
            acc = pymupdf.Rect(cur[i])
            used[i] = True
            for j in range(i + 1, len(cur)):
                if used[j]:
                    continue
                rj = cur[j]
                x_ov = max(0.0, min(acc.x1, rj.x1) - max(acc.x0, rj.x0))
                y_ov = max(0.0, min(acc.y1, rj.y1) - max(acc.y0, rj.y0))
                v_gap = max(0.0, rj.y0 - acc.y1, acc.y0 - rj.y1)
                h_gap = max(0.0, rj.x0 - acc.x1, acc.x0 - rj.x1)
                same_x = x_ov >= 0.70 * min(acc.width, rj.width)
                same_y = y_ov >= 0.70 * min(acc.height, rj.height)
                if (same_x and v_gap <= gap) or (same_y and h_gap <= gap):
                    acc = acc | rj
                    used[j] = True
                    changed = True
            out.append(acc)
        cur = out
    return cur


def _make_editorial_rl_table(
    norm_rows: list[list[str]],
    usable_w: float,
    styles: dict[str, ParagraphStyle],
    accent_hex: str,
    link_hex: str,
) -> Table:
    n_cols = len(norm_rows[0]) if norm_rows else 1
    if n_cols >= 8:
        th_sz, td_sz, pad_x = 6.0, 5.85, 1.8
    elif n_cols >= 6:
        th_sz, td_sz, pad_x = 6.5, 6.2, 2.2
    else:
        th_sz, td_sz, pad_x = styles["th"].fontSize, styles["td"].fontSize, 3.0

    th_st = ParagraphStyle("FLTH_DYN", parent=styles["th"], fontSize=th_sz, leading=round(th_sz * 1.24, 2))
    td_st = ParagraphStyle("FLTD_DYN", parent=styles["td"], fontSize=td_sz, leading=round(td_sz * 1.24, 2), wordWrap=None)
    col_widths = _compute_col_widths(norm_rows, usable_w, font_size=td_sz, pad_x=pad_x)
    rl_data: list[list[Paragraph]] = []
    for r_idx, r in enumerate(norm_rows):
        st = th_st if r_idx == 0 else td_st
        rl_data.append([Paragraph(_format_scientific_rl(c, link_hex=link_hex, highlight_refs=False), st) for c in r])
    tbl = Table(rl_data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(accent_hex)),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(_tint_hex(accent_hex, 0.92))]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), pad_x),
                ("RIGHTPADDING", (0, 0), (-1, -1), pad_x),
                ("TOPPADDING", (0, 0), (-1, -1), 2.3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.3),
            ]
        )
    )
    return tbl


def _split_abstract_for_toc(text: str, ratio_left: float) -> tuple[str, str]:
    if not text or ratio_left <= 0.15 or ratio_left >= 0.92:
        return text, ""
    target = int(len(text) * ratio_left)
    sentences = re.split(r"(?<=[.!?])\s+", text)
    if len(sentences) < 2:
        return text, ""
    left_parts: list[str] = []
    cur_len = 0
    for s in sentences:
        if left_parts and cur_len + len(s) > target * 1.08:
            break
        left_parts.append(s)
        cur_len += len(s) + 1
    left_txt = " ".join(left_parts).strip()
    right_txt = text[len(left_txt):].strip()
    return left_txt, right_txt


def _classify_heading_level(txt: str, font_size: float, is_bold: bool, is_accent: bool, body_size: float) -> int:
    s = _SECTION_BULLET_PREFIX_RE.sub("", txt).strip()
    if not s or len(s) > 105:
        return 0
    if re.match(r"^\d+\.\d+\.?\s+\S", s) and (is_bold or is_accent or font_size >= body_size * 0.92):
        return 2
    if re.match(r"^\d+\.?\s+[A-Z]", s) and len(s) <= 85 and (is_bold or is_accent or font_size >= body_size):
        return 1
    if is_accent and (is_bold or font_size >= body_size) and len(s) <= 65 and not s.endswith("."):
        if s.isupper() or re.match(r"^(?:Notes|Acknowledgments|Associated Content|Author Information|Supporting Information)\b", s, re.I):
            return 1 if s.isupper() else 2
    if s.isupper() and len(s) <= 45 and re.search(r"[A-Z]{4,}", s) and not re.search(r"\d{4}", s):
        return 1
    return 0


def _pair_figures_and_captions(
    fig_items: list[dict[str, Any]],
    cap_items: list[dict[str, Any]],
    page_w: float,
) -> tuple[dict[int, dict[str, Any]], set[int]]:
    mid_x = page_w / 2.0
    paired: dict[int, dict[str, Any]] = {}
    used_caps: set[int] = set()

    for fi, fg in enumerate(fig_items):
        fr: pymupdf.Rect = fg["rect"]
        is_wide = fr.width > page_w * 0.56
        fg_col = 2 if is_wide else (0 if (fr.x0 + fr.x1) / 2.0 < mid_x else 1)
        best_ci = None
        best_dist = 1e9
        for ci, cp in enumerate(cap_items):
            if ci in used_caps:
                continue
            cr: pymupdf.Rect = cp["rect"]
            cp_is_table = cp["text"].lower().startswith(("table", "tabla"))
            fg_is_table = fg.get("kind") == "table" or bool(fg.get("is_table_img"))
            if cp_is_table and not fg_is_table:
                continue
            if fg_is_table and not cp_is_table:
                continue
            cp_wide = cr.width > page_w * 0.56
            cp_col = 2 if cp_wide else (0 if (cr.x0 + cr.x1) / 2.0 < mid_x else 1)
            if not is_wide and not cp_wide and fg_col != cp_col:
                continue
            dy = cr.y0 - fr.y1
            if -20 <= dy <= 140:
                score = abs(dy)
            elif -120 <= dy < -20 and cp_is_table:
                score = abs(dy) + 10
            else:
                dy_above = fr.y0 - cr.y1
                if cp_is_table and -20 <= dy_above <= 110:
                    score = abs(dy_above) + 8
                else:
                    continue
            if score < best_dist:
                best_dist = score
                best_ci = ci
        if best_ci is not None:
            paired[fi] = cap_items[best_ci]
            used_caps.add(best_ci)
    return paired, used_caps


def _split_runin_heading_chain(
    block: dict[str, Any],
    accent_hex: str,
    link_hex: str,
    body_is_serif: bool,
    body_size: float = 9.5,
) -> list[tuple[str, str]]:
    """Separa bloques con 1 o 2 niveles de subtítulos run-in antes del cuerpo."""
    spans: list[dict[str, Any]] = []
    for ln in block.get("lines", []):
        if abs(ln.get("dir", (1.0, 0.0))[0]) < 0.85:
            continue
        for s in ln.get("spans", []):
            if s.get("text", ""):
                spans.append(s)
    if len(spans) < 2:
        return []

    def _is_heading_span(s: dict[str, Any]) -> bool:
        st = s.get("text", "").strip()
        if not st:
            return True
        if s.get("size", 0) > 18 and st in ("■", "●", "▪", "□"):
            return True
        fn = s.get("font", "").lower()
        is_bold = ("bold" in fn) or ("smbd" in fn) or ("semibold" in fn) or bool(s.get("flags", 0) & 16)
        hx = _int_rgb_to_hex(s.get("color", 0))
        is_accent = hx == accent_hex or (_color_saturation(hx) >= 0.25 and hx != link_hex)
        is_sans = not _is_serif_font(s.get("font", ""), s.get("flags", 0))
        sz = s.get("size", body_size)
        return is_bold and (is_accent or (body_is_serif and is_sans) or sz >= body_size + 0.6)

    def _peel_one(cur_spans: list[dict[str, Any]]) -> tuple[str | None, str | None, list[dict[str, Any]]]:
        if len(cur_spans) < 2:
            return None, None, cur_spans
        first_ne = next(
            (s for s in cur_spans if s.get("text", "").strip() and not (s.get("size", 0) > 18 and s.get("text", "").strip() in ("■", "●", "▪", "□"))),
            None,
        )
        if first_ne is None:
            return None, None, cur_spans
        first_sz = first_ne.get("size", body_size)
        first_is_sans = not _is_serif_font(first_ne.get("font", ""), first_ne.get("flags", 0))

        head_idx = 0
        saw_head_text = False
        for s in cur_spans:
            st = s.get("text", "").strip()
            if s.get("size", 0) > 18 and st in ("■", "●", "▪", "□"):
                head_idx += 1
                continue
            if _is_heading_span(s):
                if saw_head_text and st and first_sz >= body_size + 1.0 and s.get("size", first_sz) <= first_sz - 0.6:
                    break
                if st:
                    saw_head_text = True
                head_idx += 1
            else:
                break

        if not saw_head_text or head_idx >= len(cur_spans):
            return None, None, cur_spans

        head_txt = _clean_inline_spaces(
            "".join(
                s["text"] for s in cur_spans[:head_idx]
                if not (s.get("size", 0) > 18 and s.get("text", "").strip() in ("■", "●", "▪", "□"))
            )
        )
        head_txt = _SECTION_BULLET_PREFIX_RE.sub("", head_txt).strip()
        rest_spans = cur_spans[head_idx:]
        rest_txt = _clean_inline_spaces("".join(s["text"] for s in rest_spans))
        if not head_txt or not rest_txt or len(head_txt) > 120 or len(rest_txt) < 12:
            return None, None, cur_spans
        if _CAPTION_RE.match(head_txt):
            return None, None, cur_spans
        rest_first = next((s for s in rest_spans if s.get("text", "").strip()), rest_spans[0])
        rest_is_serif = _is_serif_font(rest_first.get("font", ""), rest_first.get("flags", 0))
        rest_sz = rest_first.get("size", body_size)

        is_numbered = bool(re.match(r"^\d+(\.\d+)*\.?\s+\S", head_txt))
        is_std = head_txt.lower().rstrip(":") in _STD_RUNIN_HEADINGS
        is_style_drop = (
            not head_txt.endswith((".", ":", ";", ","))
            and len(head_txt) <= 115
            and ((body_is_serif and first_is_sans and rest_is_serif) or (first_sz >= rest_sz + 0.6 and first_sz >= body_size + 0.6))
        )
        if is_numbered or is_std or is_style_drop:
            lvl = "h1" if (first_sz >= body_size + 1.8 and not re.match(r"^\d+\.\d+", head_txt)) else "h2"
            return lvl, head_txt, rest_spans
        return None, None, cur_spans

    chain: list[tuple[str, str]] = []
    rem = spans
    for _depth in range(2):
        lvl, htxt, next_rem = _peel_one(rem)
        if lvl is None or htxt is None:
            break
        chain.append((lvl, htxt))
        rem = next_rem
    if not chain:
        return []
    tail = _clean_inline_spaces("".join(s["text"] for s in rem))
    if tail:
        chain.append(("body", tail))
    return chain


def _merge_continuation_bodies(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    last_body_idx: int | None = None
    seen_body_norms: set[str] = set()

    for el in elements:
        k = el["kind"]
        if k in ("h1", "h2", "ref_heading", "author_heading", "author_item", "table"):
            last_body_idx = None
            out.append(el)
            continue
        if k in ("figure", "equation"):
            out.append(el)
            continue
        if k != "body":
            out.append(el)
            continue

        txt = (el.get("text") or "").strip()
        if not txt:
            continue
        norm = re.sub(r"\W+", "", txt.lower())[:120]
        if len(norm) >= 40 and norm in seen_body_norms:
            continue

        if last_body_idx is not None:
            prev_txt = (out[last_body_idx].get("text") or "").strip()
            combined_len = len(prev_txt) + 1 + len(txt)
            ends_dash = prev_txt.endswith(("–", "-", "—"))
            ends_terminal = bool(re.search(r'[.?!:]["”’\)]?\s*(?:[⁰¹²³⁴⁵⁶⁷⁸⁹,–\-]+|\d{1,2}(?:[–\-,]\d{1,2})*)?\s*$', prev_txt))
            starts_cont = bool(re.match(r"^(?:[a-záéíóúñ]|[,;:\)]|\d+\s+[A-ZÁÉÍÓÚa-z])", txt))
            if combined_len <= 3200 and (ends_dash or (not ends_terminal and starts_cont)):
                if ends_dash:
                    out[last_body_idx]["text"] = f"{prev_txt}{txt}" if re.match(r"^\d", txt) else f"{prev_txt} {txt}"
                else:
                    out[last_body_idx]["text"] = f"{prev_txt} {txt}"
                continue

        if len(norm) >= 40:
            seen_body_norms.add(norm)
        last_body_idx = len(out)
        out.append(el)

    return out


def _split_author_info_entries(text: str) -> list[str]:
    t = _CTRL_PUA_RE.sub("", (text or "")).strip()
    t = re.sub(r"(0000-\d{4}-\s*\d{4}-\s*[\dX]{4})", lambda m: re.sub(r"\s+", "", m.group(1)), t)
    marked = re.sub(
        r"(United States|Estados Unidos|0000-\d{4}-\d{4}-[\dX]{4}|[\w.\-+]+@[\w\-]+\.[a-zA-Z]{2,4})\s+(?=[A-Z][a-z]+(?:\s+[A-Z]\.?)?(?:\s+[A-Za-z\-]+){1,3}\s+[–—-])",
        r"\1\n",
        t,
    )
    cleaned = [p.strip() for p in marked.splitlines() if p.strip()]
    return cleaned if cleaned else [t]


def _format_author_info_rl(text: str, link_hex: str) -> str:
    t = _CTRL_PUA_RE.sub("", (text or "")).strip()
    t = re.sub(r"(0000-\d{4}-\s*\d{4}-\s*[\dX]{4})", lambda m: re.sub(r"\s+", "", m.group(1)), t)
    t = re.sub(r"\s*;\s*", "; ", t)
    escaped = html.escape(t)
    escaped = re.sub(
        r"((?:https?://)?(?:orcid\.org|pubs\.acs\.org/doi)/\S+)",
        rf'<font color="{link_hex}">\1</font>',
        escaped,
    )
    escaped = re.sub(
        r"([\w.\-+]+@[\w\-]+\.[\w.\-]+)",
        rf'<font color="{link_hex}">\1</font>',
        escaped,
    )
    return escaped


def translate_paper_pdf(
    pdf_path: Path,
    out_pdf: Path,
    target_lang: str = "es",
    source_lang: str = "en",
    engine: str = "auto",
    preferred_model: str | None = None,
    max_pages: int | None = None,
) -> tuple[Path, int, int]:
    """Flujo Libre v3: preserva portada, paleta editorial, tipografía, 1/2 cols, ecuaciones y figuras a 300 DPI."""
    pdf_path = Path(pdf_path)
    out_pdf = Path(out_pdf)
    t_start = time.perf_counter()
    src = pymupdf.open(str(pdf_path))
    orig_pages = len(src)
    pages_to_process = min(orig_pages, max_pages) if max_pages else orig_pages

    profile = _extract_editorial_profile(src)
    use_two_cols = profile["is_two_col"]
    pw, ph = profile["page_w"], profile["page_h"]
    mx = profile["margin_x"]
    gutter = profile["gutter"]
    full_w = pw - 2.0 * mx
    col_w = (full_w - gutter) / 2.0 if use_two_cols else full_w
    accent_hex = profile["accent_primary"]
    link_hex = profile["accent_link"]
    accent_color = colors.HexColor(accent_hex)
    callout_fill_color = colors.HexColor(profile["callout_fill"])
    styles = _build_fl_styles(profile)

    eng_type, eng_model = resolve_engine(engine=engine, preferred_model=preferred_model)
    if eng_type == "ollama":
        console.print(f"  [green]Motor activo:[/green] Ollama local ([bold]{eng_model}[/bold]) — lotes <<<k>>> + caché SHA-256")
    elif eng_type == "gemini":
        console.print(f"  [green]Motor activo:[/green] Gemini API ([bold]{eng_model}[/bold]) — lotes <<<k>>> + caché SHA-256")
    else:
        console.print("  [yellow]Motor activo:[/yellow] Respaldo online gratuito (Google / MyMemory)")
    console.print(
        f"  [dim]Perfil extraído: {pw:.0f}×{ph:.0f} pt · {'2 cols' if use_two_cols else '1 col'} · "
        f"Acento {accent_hex} · Enlaces {link_hex} · Caja {profile['callout_fill']} · "
        f"Cuerpo {'serif' if profile['body_is_serif'] else 'sans'} {profile['body_size']} pt[/dim]"
    )

    stem_hash = hashlib.sha1(pdf_path.stem.encode("utf-8")).hexdigest()[:12]
    tmp_img_dir = get_cache_dir() / "_tmp_free_flow_v3" / f"{stem_hash}_{os.getpid()}"
    if tmp_img_dir.exists():
        shutil.rmtree(tmp_img_dir, ignore_errors=True)
    tmp_img_dir.mkdir(parents=True, exist_ok=True)

    try:
        # ------------------------------------------------------------------
        # FASE 1: Extracción estructurada (portada + bloques + figuras + eqs)
        # ------------------------------------------------------------------
        p0 = src[0]
        p0_banner_path: Path | None = None
        p0_banner_size: tuple[float, float] = (0.0, 0.0)
        p0_metabar_path: Path | None = None
        p0_metabar_size: tuple[float, float] = (0.0, 0.0)
        p0_toc_path: Path | None = None
        p0_toc_size: tuple[float, float] = (0.0, 0.0)

        title_raw = ""
        authors_raw = ""
        p0_affil_notes: list[str] = []
        abstract_parts: list[str] = []
        keywords_raw = ""
        dates_raw = ""
        dates_parts: list[str] = []

        banner_bot = max(60.0, profile["title_y0"] - 8.0)
        banner_rect = pymupdf.Rect(max(0.0, mx - 4.0), 4.0, min(pw - 26.0, pw - mx + 4.0), banner_bot)
        b_path = tmp_img_dir / "p01_banner.png"
        bw, bh = _crop_page_region_png(p0, banner_rect, b_path, dpi=300)
        if bw > 100 and bh > 20:
            p0_banner_path = b_path
            p0_banner_size = (bw, bh)

        callout_rect: pymupdf.Rect | None = profile.get("callout_rect")
        p0_used_rects: list[pymupdf.Rect] = [banner_rect]
        p0_toc_xrefs: set[int] = set()

        if callout_rect is not None:
            for img_i, img_info in enumerate(p0.get_images(full=True), 1):
                xref = img_info[0]
                for rc in p0.get_image_rects(xref):
                    if callout_rect.intersects(rc) and rc.width >= 90 and rc.height >= 60:
                        t_path = tmp_img_dir / f"p01_toc_{img_i}.png"
                        tw, th = _crop_page_region_png(p0, rc, t_path, dpi=300)
                        if tw > 80 and th > 50:
                            p0_toc_path = t_path
                            p0_toc_size = (tw, th)
                            p0_toc_xrefs.add(xref)
                            p0_used_rects.append(rc)
                        break

            authors_bot = profile["title_y1"]
            for b in p0.get_text("dict").get("blocks", []):
                if b.get("type") != 0:
                    continue
                bb = pymupdf.Rect(b["bbox"])
                if profile["title_y1"] - 2 <= bb.y0 <= callout_rect.y0 - 30 and bb.x0 < pw - 40:
                    spans = [
                        s for ln in b.get("lines", []) if abs(ln.get("dir", (1, 0))[0]) >= 0.85
                        for s in ln.get("spans", []) if s["text"].strip()
                    ]
                    if spans and max(s["size"] for s in spans) >= 10.5:
                        authors_bot = max(authors_bot, bb.y1)
            if callout_rect.y0 - authors_bot >= 22.0:
                meta_rect = pymupdf.Rect(max(0.0, mx - 4.0), authors_bot + 2.5, min(pw - 26.0, pw - mx + 4.0), callout_rect.y0 - 0.5)
                m_path = tmp_img_dir / "p01_metabar.png"
                mw, mh = _crop_page_region_png(p0, meta_rect, m_path, dpi=300)
                if mw > 120 and mh > 15:
                    p0_metabar_path = m_path
                    p0_metabar_size = (mw, mh)
                    p0_used_rects.append(meta_rect)

        p0_body_y_start = (callout_rect.y1 + 4.0) if callout_rect else (profile["title_y1"] + 6.0)
        p0_dict_blocks = sorted(
            [b for b in p0.get_text("dict").get("blocks", []) if b.get("type") == 0],
            key=lambda b: (round(b["bbox"][1], 1), round(b["bbox"][0], 1)),
        )

        has_p0_sidebar = False
        for b in p0_dict_blocks:
            bb = pymupdf.Rect(b["bbox"])
            if bb.x1 < pw * 0.28 and bb.y0 > ph * 0.45:
                btxt = _extract_block_text_with_scripts(b)
                if _SIDEBAR_META_RE.search(btxt):
                    has_p0_sidebar = True
                    break

        in_p0_abstract = False
        p0_extra_body_elements: list[dict[str, Any]] = []

        # Calcular el tamaño máximo real del título para no absorber autores ni bloques de Abstract/Intro
        title_max_sz = 0.0
        for b in p0_dict_blocks:
            bb = pymupdf.Rect(b["bbox"])
            if bb.y0 >= profile["title_y0"] - 6.0 and bb.y0 <= profile["title_y1"] + 4.0 and bb.x0 < pw - 35:
                sps = [
                    s for ln in b.get("lines", []) if abs(ln.get("dir", (1, 0))[0]) >= 0.85
                    for s in ln.get("spans", []) if s.get("text", "").strip()
                ]
                if sps:
                    title_max_sz = max(title_max_sz, max(s["size"] for s in sps))
        if title_max_sz < 12.0:
            title_max_sz = 12.0

        for b in p0_dict_blocks:
            bb = pymupdf.Rect(b["bbox"])
            if bb.x0 > pw - 35 or bb.y1 < banner_bot or bb.y0 > profile["body_bot"]:
                continue
            if any(bb.intersects(ur) for ur in p0_used_rects if ur is not None and ur != banner_rect and (p0_toc_path is None or ur.width > 300)):
                continue
            txt = _extract_block_text_with_scripts(b)
            if not txt or _is_editorial_noise(txt):
                continue
            spans = [
                s for ln in b.get("lines", []) if abs(ln.get("dir", (1, 0))[0]) >= 0.85
                for s in ln.get("spans", []) if s.get("text", "").strip()
            ]
            if not spans:
                continue
            main_sp = max(spans, key=lambda s: len(s["text"].strip()))
            max_sz = max(s["size"] for s in spans)
            fn_m = main_sp.get("font", "").lower()
            is_bold_blk = ("bold" in fn_m) or ("smbd" in fn_m) or ("semibold" in fn_m) or bool(main_sp.get("flags", 0) & 16)

            if bb.x1 < pw * 0.25 and len(txt) <= 15:
                p0_used_rects.append(bb)
                continue

            if has_p0_sidebar and bb.x1 < pw * 0.28 and bb.y0 > ph * 0.45:
                if _DATE_META_RE.search(txt):
                    dates_parts.append(txt)
                p0_used_rects.append(bb)
                continue

            if _DATE_META_RE.search(txt) and len(txt) < 180 and bb.y0 > ph * 0.72:
                dates_raw = txt
                p0_used_rects.append(bb)
                continue

            if bb.y1 <= profile["title_y0"] + 2.0 and max_sz < 12.0 and len(txt) <= 25:
                p0_used_rects.append(bb)
                continue

            if (
                bb.y0 <= profile["title_y1"] + 4.0
                and bb.y0 >= profile["title_y0"] - 6.0
                and max_sz >= max(12.0, title_max_sz * 0.88)
                and len(txt) < 260
                and not re.search(r"\b(?:Abstract|Keywords|Introduction)\b", txt, re.I)
            ):
                title_raw = (title_raw + " " + txt).strip()
                p0_used_rects.append(bb)
                continue

            if callout_rect is not None:
                if bb.y0 > profile["title_y1"] and bb.y1 < callout_rect.y0 - 20:
                    if not authors_raw and len(txt) < 350:
                        authors_raw = txt
                    p0_used_rects.append(bb)
                    continue
                if callout_rect.y0 - 4 <= bb.y0 and bb.y1 <= callout_rect.y1 + 6:
                    if re.match(r"^(?:KEYWORDS|PALABRAS\s+CLAVE)\s*:", txt, re.I):
                        keywords_raw = re.sub(r"^(?:KEYWORDS|PALABRAS\s+CLAVE)\s*:\s*", "", txt, flags=re.I).strip()
                    else:
                        cleaned_ab = re.sub(r"^(?:ABSTRACT|RESUMEN)\s*:\s*", "", txt, flags=re.I).strip()
                        if cleaned_ab:
                            abstract_parts.append(cleaned_ab)
                    p0_used_rects.append(bb)
                    continue
            else:
                if bb.y0 > ph * 0.68 and main_sp.get("size", 9.5) <= profile["body_size"] + 0.5 and _AFFIL_META_RE.search(txt):
                    p0_affil_notes.append(txt)
                    p0_used_rects.append(bb)
                    continue

                if keywords_raw:
                    continue

                # Caso Word/conferencia: bloque gigante que fusiona afiliaciones + Abstract + Keywords + 1. Introduction
                if re.search(r"\b(?:Abstract|Resumen)\s*[\-:—.]", txt, re.I) and (
                    re.search(r"\b(?:Keywords|Palabras\s+clave)\s*:", txt, re.I)
                    or re.search(r"\b(?:\d+\.?\s+)?(?:Introduction|Introducción)\b", txt, re.I)
                ):
                    m_ab = re.search(r"\b(?:Abstract|Resumen)\s*[\-:—.]\s*", txt, re.I)
                    if m_ab:
                        before_ab = txt[:m_ab.start()].strip()
                        after_ab = txt[m_ab.end():].strip()
                        if before_ab and _AFFIL_META_RE.search(before_ab):
                            p0_affil_notes.append(before_ab)
                        m_kw_in = re.search(r"\b(?:Keywords|Palabras\s+clave)\s*:\s*", after_ab, re.I)
                        m_in_in = re.search(r"(?:^|\s)((?:\d+\.?\s+)?(?:Introduction|Introducción))\b\s*", after_ab, re.I)
                        if m_kw_in and (not m_in_in or m_kw_in.start() < m_in_in.start()):
                            ab_chunk = after_ab[:m_kw_in.start()].strip()
                            if ab_chunk:
                                abstract_parts.append(ab_chunk)
                            rest_kw = after_ab[m_kw_in.end():].strip()
                            m_in_after = re.search(r"(?:^|\s)((?:\d+\.?\s+)?(?:Introduction|Introducción))\b\s*", rest_kw, re.I)
                            if m_in_after:
                                keywords_raw = rest_kw[:m_in_after.start()].strip()
                                intro_head = m_in_after.group(1).strip()
                                intro_body = rest_kw[m_in_after.end():].strip()
                                p0_extra_body_elements.append({"kind": "h1", "text": intro_head, "page": 1})
                                if intro_body:
                                    p0_extra_body_elements.append({"kind": "body", "text": intro_body, "page": 1})
                            else:
                                keywords_raw = rest_kw
                        elif m_in_in:
                            ab_chunk = after_ab[:m_in_in.start()].strip()
                            if ab_chunk:
                                abstract_parts.append(ab_chunk)
                            intro_head = m_in_in.group(1).strip()
                            intro_body = after_ab[m_in_in.end():].strip()
                            p0_extra_body_elements.append({"kind": "h1", "text": intro_head, "page": 1})
                            if intro_body:
                                p0_extra_body_elements.append({"kind": "body", "text": intro_body, "page": 1})
                        else:
                            abstract_parts.append(after_ab)
                        p0_used_rects.append(bb)
                        p0_body_y_start = max(p0_body_y_start, bb.y1 + 0.2)
                        in_p0_abstract = False
                        continue

                m_kw = re.match(r"^(?:KEYWORDS|PALABRAS\s+CLAVE)\b\s*[:.]?\s*", txt, re.I)
                if m_kw and len(txt) < 600:
                    keywords_raw = txt[m_kw.end():].strip()
                    in_p0_abstract = False
                    p0_used_rects.append(bb)
                    p0_body_y_start = max(p0_body_y_start, bb.y1 + 2.0)
                    continue

                if re.fullmatch(r"(?:ABSTRACT|RESUMEN)\s*[:.]?", txt.strip(), re.I):
                    in_p0_abstract = True
                    p0_used_rects.append(bb)
                    p0_body_y_start = max(p0_body_y_start, bb.y1 + 2.0)
                    continue

                if in_p0_abstract:
                    if re.match(r"^(?:\d+\.?\s+)?(?:INTRODUCTION|INTRODUCCIÓN)\b", txt, re.I):
                        in_p0_abstract = False
                        continue
                    abstract_parts.append(txt)
                    p0_used_rects.append(bb)
                    p0_body_y_start = max(p0_body_y_start, bb.y1 + 2.0)
                    continue

                m_ab_inline = re.match(r"^(?:ABSTRACT|RESUMEN)\s*[:.]?\s+", txt, re.I)
                if m_ab_inline and len(txt) >= 80:
                    abstract_parts.append(txt[m_ab_inline.end():].strip())
                    p0_used_rects.append(bb)
                    p0_body_y_start = max(p0_body_y_start, bb.y1 + 2.0)
                    continue

                if bb.y0 > profile["title_y1"] - 2.0:
                    if not authors_raw and len(txt) < 420 and not _AFFIL_META_RE.search(txt) and not (is_bold_blk and len(txt) >= 160):
                        authors_raw = txt
                        p0_used_rects.append(bb)
                        p0_body_y_start = max(p0_body_y_start, bb.y1 + 2.0)
                        continue
                    if authors_raw and not abstract_parts and main_sp.get("size", 9.5) <= profile["body_size"] + 0.2 and _AFFIL_META_RE.search(txt):
                        p0_affil_notes.append(txt)
                        p0_used_rects.append(bb)
                        p0_body_y_start = max(p0_body_y_start, bb.y1 + 2.0)
                        continue
                    if not abstract_parts and is_bold_blk and len(txt) >= 120 and not re.match(r"^(?:\d+\.?\s+)?(?:INTRODUCTION|INTRODUCCIÓN)\b", txt, re.I):
                        abstract_parts.append(txt)
                        p0_used_rects.append(bb)
                        p0_body_y_start = max(p0_body_y_start, bb.y1 + 2.0)
                        continue

        if not dates_raw and dates_parts:
            dates_raw = " · ".join(dates_parts)

        if not title_raw:
            title_raw = pdf_path.stem.replace("_", " ")

        elements: list[dict[str, Any]] = list(p0_extra_body_elements)
        ref_raw_blocks: list[str] = []
        in_references = False
        after_references = False
        in_author_info = False
        seen_xref_rects: set[tuple[int, int, int, int, int]] = set()
        dates_inserted = False

        for p_idx in range(1, pages_to_process + 1):
            page = src[p_idx - 1]
            p_top = p0_body_y_start if p_idx == 1 else profile["body_top"]
            p_bot = profile["body_bot"]

            ref_y_here: float | None = None
            if not in_references:
                for b in page.get_text("dict").get("blocks", []):
                    if b.get("type") != 0:
                        continue
                    bb = pymupdf.Rect(b["bbox"])
                    if bb.y1 < p_top or bb.y0 > p_bot:
                        continue
                    txt = _extract_block_text_with_scripts(b)
                    if _REF_HEADING_RE.match(txt):
                        ref_y_here = bb.y0
                        break

            table_rects: list[pymupdf.Rect] = []
            page_tables: list[dict[str, Any]] = []
            table_img_items: list[dict[str, Any]] = []
            try:
                tf = page.find_tables()
                for ti, t in enumerate(tf.tables, 1):
                    raw_rows = t.extract()
                    if not raw_rows or len(raw_rows) < 2:
                        continue
                    tr = pymupdf.Rect(t.bbox)
                    if tr.y1 < p_top or tr.y0 > p_bot:
                        continue
                    table_rects.append(tr)
                    expanded_rows, uneven_booktabs = _expand_booktabs_rows(raw_rows)
                    if _table_has_heavy_math(page, tr) or uneven_booktabs:
                        pad_tr = pymupdf.Rect(max(0.0, tr.x0 - 2.5), max(0.0, tr.y0 - 2.5), min(pw, tr.x1 + 2.5), min(ph, tr.y1 + 2.5))
                        tpath = tmp_img_dir / f"p{p_idx:02d}_tbl{ti:02d}.png"
                        tw, th = _crop_page_region_png(page, pad_tr, tpath, dpi=300)
                        if tw >= 50 and th >= 24:
                            table_img_items.append({
                                "kind": "figure",
                                "is_table_img": True,
                                "rect": tr,
                                "path": tpath,
                                "w_pt": tw,
                                "h_pt": th,
                                "is_wide": tr.width > pw * 0.56,
                                "caption": "",
                                "page": p_idx,
                            })
                        continue
                    page_tables.append({
                        "kind": "table",
                        "rect": tr,
                        "rows": expanded_rows,
                        "is_wide": tr.width > pw * 0.56,
                        "caption": "",
                        "page": p_idx,
                    })
            except Exception:
                pass

            raster_rects: list[pymupdf.Rect] = []
            for img_info in page.get_images(full=True):
                xref = img_info[0]
                if p_idx == 1 and xref in p0_toc_xrefs:
                    continue
                for rc in page.get_image_rects(xref):
                    if rc.y1 < p_top or rc.y0 > p_bot:
                        continue
                    aspect = rc.width / max(rc.height, 1.0)
                    if rc.width < 58 or rc.height < 42 or aspect > 4.8 or aspect < 0.22:
                        continue
                    rkey = (p_idx, int(rc.x0), int(rc.y0), int(rc.x1), int(rc.y1))
                    if rkey in seen_xref_rects:
                        continue
                    seen_xref_rects.add(rkey)
                    raster_rects.append(pymupdf.Rect(rc))
            merged_raster_rects = _merge_touching_rects(raster_rects, gap=12.0)
            fig_items: list[dict[str, Any]] = list(table_img_items)
            for img_i, rc in enumerate(merged_raster_rects, 1):
                fpath = tmp_img_dir / f"p{p_idx:02d}_fig{img_i:02d}.png"
                fw, fh = _crop_page_region_png(page, rc, fpath, dpi=300)
                if fw >= 50 and fh >= 35:
                    fig_items.append({
                        "kind": "figure",
                        "is_raster": True,
                        "rect": rc,
                        "path": fpath,
                        "w_pt": fw,
                        "h_pt": fh,
                        "is_wide": rc.width > pw * 0.56,
                        "caption": "",
                        "page": p_idx,
                    })

            eq_rects = (
                []
                if in_references
                else _extract_equation_rects(
                    page,
                    ref_y_start=ref_y_here,
                    body_top=p_top,
                    body_bot=p_bot,
                    exclude_rects=table_rects,
                    is_two_col=use_two_cols,
                )
            )
            eq_items: list[dict[str, Any]] = []
            for eq_i, er in enumerate(eq_rects, 1):
                epath = tmp_img_dir / f"p{p_idx:02d}_eq{eq_i:02d}.png"
                ew, eh = _crop_page_region_png(page, er, epath, dpi=300)
                if ew >= 30 and eh >= 11:
                    eq_items.append({
                        "kind": "equation",
                        "rect": er,
                        "path": epath,
                        "w_pt": ew,
                        "h_pt": eh,
                        "is_wide": er.width > pw * 0.56,
                        "page": p_idx,
                    })

            vec_excludes = table_rects + [f["rect"] for f in fig_items] + [e["rect"] for e in eq_items]
            if p_idx == 1:
                vec_excludes += p0_used_rects
            vec_rects = [] if in_references else _extract_vector_figure_rects(page, vec_excludes, p_top, p_bot)
            for vi, vr in enumerate(vec_rects, 1):
                vpath = tmp_img_dir / f"p{p_idx:02d}_vec{vi:02d}.png"
                vw, vh = _crop_page_region_png(page, vr, vpath, dpi=300)
                if vw >= 55 and vh >= 40:
                    fig_items.append({
                        "kind": "figure",
                        "rect": vr,
                        "path": vpath,
                        "w_pt": vw,
                        "h_pt": vh,
                        "is_wide": vr.width > pw * 0.56,
                        "caption": "",
                        "page": p_idx,
                    })

            raw_text_items: list[dict[str, Any]] = []
            cap_items: list[dict[str, Any]] = []
            exclude_text_rects = table_rects + [e["rect"] for e in eq_items] + [f["rect"] for f in fig_items]
            if p_idx == 1:
                exclude_text_rects += p0_used_rects

            for b in page.get_text("dict").get("blocks", []):
                if b.get("type") != 0:
                    continue
                bb = pymupdf.Rect(b["bbox"])
                if bb.x0 > pw - 35 or bb.y1 < p_top or bb.y0 > p_bot:
                    continue
                if p_idx == 1 and callout_rect is not None and bb.y0 < callout_rect.y1 - 2:
                    continue
                skip_blk = False
                b_area = max(1.0, bb.get_area())
                for ex in exclude_text_rects:
                    inter = bb & ex
                    if not inter.is_empty and (inter.get_area() / b_area) > 0.35:
                        skip_blk = True
                        break
                if skip_blk:
                    continue
                txt = _extract_block_text_with_scripts(b)
                if not txt or _is_editorial_noise(txt):
                    continue
                norm_band = _norm_band_text(txt)
                if norm_band in profile["repeated_band_norms"] and (bb.y1 < 64 or bb.y0 > ph - 58):
                    continue
                if p_idx == 1 and _DATE_META_RE.search(txt) and len(txt) < 180:
                    if not dates_raw:
                        dates_raw = txt
                    continue

                spans = [
                    s for ln in b.get("lines", []) if abs(ln.get("dir", (1, 0))[0]) >= 0.85
                    for s in ln.get("spans", []) if s.get("text", "").strip()
                ]
                if not spans:
                    continue
                main_span = max(spans, key=lambda s: len(s["text"].strip()))
                fsz = main_span.get("size", profile["body_size"])
                fn = main_span.get("font", "")
                is_bold = ("bold" in fn.lower()) or ("smbd" in fn.lower()) or ("semibold" in fn.lower()) or bool(main_span.get("flags", 0) & 16)
                hx = _int_rgb_to_hex(main_span.get("color", 0))
                is_accent = hx == accent_hex or (_color_saturation(hx) >= 0.25 and hx != link_hex)

                runin_chain = _split_runin_heading_chain(b, accent_hex, link_hex, profile["body_is_serif"], body_size=profile["body_size"])
                runin_h = runin_chain[-2][1] if len(runin_chain) >= 2 else None
                runin_rest = runin_chain[-1][1] if len(runin_chain) >= 2 and runin_chain[-1][0] == "body" else None
                item = {
                    "kind": "text",
                    "rect": bb,
                    "text": txt,
                    "runin_chain": runin_chain,
                    "runin_h": runin_h,
                    "runin_rest": runin_rest,
                    "size": fsz,
                    "is_bold": is_bold,
                    "is_accent": is_accent,
                    "is_wide": bb.width > pw * 0.56,
                    "page": p_idx,
                }
                if _CAPTION_RE.match(txt) and len(txt) < 900 and not in_references:
                    if re.match(r"^(?:Figure|Fig\.?|Scheme|Chart|Table|Tabla|Figura|Esquema)\s*\d+\s*[\.:]", txt, re.I) or (is_bold and len(txt) < 420):
                        # Separar subtítulos numerados pegados tras el pie de figura (ej. "Fig 1. ... 2.2. SWAT: ...")
                        m_emb = re.search(r"\s+(\d+\.\d+\.?\s+[A-ZÁÉÍÓÚÑ].*)$", txt)
                        if m_emb and m_emb.start() >= 12:
                            cap_only = txt[:m_emb.start()].strip()
                            tail_txt = m_emb.group(1).strip()
                            cap_item = dict(item)
                            cap_item["text"] = cap_only
                            cap_items.append(cap_item)
                            tail_item = dict(item)
                            tail_item["text"] = tail_txt
                            tail_item["rect"] = pymupdf.Rect(bb.x0, bb.y0 + 12.0, bb.x1, bb.y1)
                            tail_item["runin_chain"] = []
                            tail_item["runin_h"] = None
                            tail_item["runin_rest"] = None
                            m_th = re.match(r"^(\d+\.\d+\.?\s+[^.:]{2,45}[:.]?)\s+(.*)$", tail_txt)
                            if m_th:
                                tail_item["runin_chain"] = [("h2", m_th.group(1).strip()), ("body", m_th.group(2).strip())]
                                tail_item["runin_h"] = m_th.group(1).strip()
                                tail_item["runin_rest"] = m_th.group(2).strip()
                            raw_text_items.append(tail_item)
                        else:
                            cap_items.append(item)
                        continue
                raw_text_items.append(item)

            for fg in fig_items:
                if not fg.get("is_raster"):
                    continue
                fr = fg["rect"]
                clamped_y1 = fr.y1
                for cp in cap_items:
                    cr = cp["rect"]
                    x_ov = max(0.0, min(fr.x1, cr.x1) - max(fr.x0, cr.x0))
                    if x_ov >= 20.0 and cr.y0 - 2.0 <= fr.y1 <= cr.y0 + 18.0:
                        clamped_y1 = min(clamped_y1, cr.y0 - 1.5)
                if clamped_y1 < fr.y1 - 0.5 and clamped_y1 - fr.y0 >= 35.0:
                    new_r = pymupdf.Rect(fr.x0, fr.y0, fr.x1, clamped_y1)
                    fw, fh = _crop_page_region_png(page, new_r, fg["path"], dpi=300)
                    if fw >= 50 and fh >= 35:
                        fg["rect"] = new_r
                        fg["w_pt"] = fw
                        fg["h_pt"] = fh

            all_visuals = fig_items + page_tables
            paired_vis, used_cap_idxs = _pair_figures_and_captions(all_visuals, cap_items, pw)
            consumed_raw_idxs: set[int] = set()
            for vi, vis in enumerate(all_visuals):
                if vi in paired_vis:
                    cap_obj = paired_vis[vi]
                    cap_text_full = cap_obj["text"]
                    cr = cap_obj["rect"]
                    # Anexar continuación de 1 línea del pie de figura si PyMuPDF la separó en otro bloque
                    if not cap_text_full.rstrip().endswith((".", "!", "?")):
                        for ri, r_it in enumerate(raw_text_items):
                            if ri in consumed_raw_idxs:
                                continue
                            rr = r_it["rect"]
                            rt = r_it["text"].strip()
                            x_ov = max(0.0, min(cr.x1, rr.x1) - max(cr.x0, rr.x0))
                            dy = rr.y0 - cr.y1
                            if -2.0 <= dy <= 10.0 and x_ov >= 25.0 and 0 < len(rt) < 160 and not re.match(r"^\d+(\.\d+)*\.?\s+", rt):
                                cap_text_full = f"{cap_text_full} {rt}".strip()
                                consumed_raw_idxs.add(ri)
                                break
                    vis["caption"] = cap_text_full
                    if cap_obj["is_wide"]:
                        vis["is_wide"] = True
            if consumed_raw_idxs:
                raw_text_items = [r_it for ri, r_it in enumerate(raw_text_items) if ri not in consumed_raw_idxs]
            for ci, cp in enumerate(cap_items):
                if ci not in used_cap_idxs:
                    raw_text_items.append(cp)

            mid_x = pw / 2.0
            combined_page_items = fig_items + page_tables + eq_items + raw_text_items

            def _item_sort_key(it: dict[str, Any]) -> tuple[int, float, float]:
                r: pymupdf.Rect = it["rect"]
                if it.get("is_wide"):
                    return (0, round(r.y0, 1), round(r.x0, 1))
                if use_two_cols:
                    col_grp = 1 if (r.x0 + r.x1) / 2.0 < mid_x else 2
                    return (col_grp, round(r.y0, 1), round(r.x0, 1))
                return (0, round(r.y0, 1), round(r.x0, 1))

            combined_page_items.sort(key=_item_sort_key)

            for it in combined_page_items:
                kind = it["kind"]
                if kind in ("figure", "equation", "table"):
                    if not in_references:
                        elements.append(it)
                    continue
                txt = it["text"]
                if in_references:
                    clean_ref_chk = _SECTION_BULLET_PREFIX_RE.sub("", txt).strip()
                    if _POST_REF_HEADING_RE.match(clean_ref_chk) and (it.get("runin_chain") or it.get("runin_h") or len(clean_ref_chk) <= 60):
                        in_references = False
                        after_references = True
                    else:
                        ref_raw_blocks.append(txt)
                        continue
                m_ref = _REF_HEADING_RE.match(txt)
                if m_ref:
                    in_references = True
                    in_author_info = False
                    heading_only = _SECTION_BULLET_PREFIX_RE.sub("", m_ref.group(0)).strip() or "REFERENCES"
                    elements.append({"kind": "ref_heading", "text": heading_only, "page": p_idx})
                    after = txt[m_ref.end():].strip()
                    if len(after) > 4:
                        ref_raw_blocks.append(after)
                    continue

                post_flag = {"post_ref": True} if after_references else {}
                clean_txt = _SECTION_BULLET_PREFIX_RE.sub("", txt).strip()
                if _AUTHOR_INFO_HEADING_RE.match(clean_txt):
                    in_author_info = True
                    elements.append({"kind": "h1", "text": clean_txt, "page": p_idx, **post_flag})
                    continue

                if in_author_info:
                    if re.match(r"^(?:ACKNOWLEDGMENTS|ACKNOWLEDGEMENT|SUPPORTING|NOTES|REFERENCES)\b", clean_txt, re.I) or (
                        it["is_accent"] and clean_txt.isupper() and len(clean_txt) <= 40
                    ):
                        if not re.match(r"^(?:NOTES)\b", clean_txt, re.I):
                            in_author_info = False
                    elif it.get("runin_h"):
                        rh = it["runin_h"]
                        rr = it["runin_rest"] or ""
                        if rh.lower() in ("notes", "notas", "author contributions"):
                            in_author_info = False
                            elements.append({"kind": "h2", "text": rh, "page": p_idx, **post_flag})
                            if rr:
                                elements.append({"kind": "body", "text": rr, "page": p_idx, **post_flag})
                            continue
                        elements.append({"kind": "h2", "text": rh, "page": p_idx, **post_flag})
                        if rr:
                            elements.append({"kind": "author_item", "text": rr, "page": p_idx, **post_flag})
                        continue
                    elif clean_txt.lower() in ("corresponding authors", "corresponding author", "authors"):
                        elements.append({"kind": "h2", "text": clean_txt, "page": p_idx, **post_flag})
                        continue
                    else:
                        elements.append({"kind": "author_item", "text": clean_txt, "page": p_idx, **post_flag})
                        continue

                rchain = it.get("runin_chain") or []
                if len(rchain) >= 2:
                    for ck, ctxt in rchain:
                        elements.append({"kind": ck, "text": ctxt, "page": p_idx, **post_flag})
                    continue

                h_lvl = _classify_heading_level(clean_txt, it["size"], it["is_bold"], it["is_accent"], profile["body_size"])
                if h_lvl == 1:
                    elements.append({"kind": "h1", "text": clean_txt, "page": p_idx, **post_flag})
                elif h_lvl == 2:
                    elements.append({"kind": "h2", "text": clean_txt, "page": p_idx, **post_flag})
                else:
                    elements.append({"kind": "body", "text": clean_txt, "page": p_idx, **post_flag})

        elements = _merge_continuation_bodies(elements)

        # ------------------------------------------------------------------
        # FASE 2: Traducción por lotes con caché SHA-256
        # ------------------------------------------------------------------
        trans_slots: list[tuple[str, Any, str]] = []
        trans_texts: list[str] = []

        def _queue_trans(kind: str, target: Any, text: str) -> None:
            if not text or not text.strip():
                return
            trans_slots.append((kind, target, text))
            trans_texts.append(text.strip())

        abstract_full_raw = " ".join(abstract_parts).strip()
        t_trans_start = time.perf_counter()
        translated_ok = 0
        translated_fail = 0
        cache_hits = 0

        def _translate_single_cached(s: str) -> str:
            nonlocal translated_ok, translated_fail, cache_hits
            s_clean = (s or "").strip()
            if not s_clean:
                return s_clean
            vals, ok_c, fail_c, hit_c = translate_batch_cached(
                [s_clean],
                target_lang=target_lang,
                source_lang=source_lang,
                engine=engine,
                preferred_model=preferred_model,
                max_items=1,
                max_chars=3500,
            )
            translated_ok += ok_c
            translated_fail += fail_c
            cache_hits += hit_c
            return vals[0]

        title_tr = _translate_single_cached(title_raw)
        abstract_tr = _translate_single_cached(abstract_full_raw) if abstract_full_raw else ""
        keywords_tr = _translate_single_cached(keywords_raw) if keywords_raw else ""
        dates_tr = _translate_single_cached(dates_raw) if dates_raw else ""

        for el in elements:
            k = el["kind"]
            if k in ("h1", "h2", "body"):
                _queue_trans(k, el, el["text"])
            elif k == "ref_heading":
                _queue_trans("ref_heading", el, el["text"])
            elif k == "figure" and el.get("caption"):
                _queue_trans("caption", el, el["caption"])
            elif k == "table":
                if el.get("caption"):
                    _queue_trans("caption", el, el["caption"])
                for r_i, row in enumerate(el["rows"]):
                    for c_i, cell in enumerate(row):
                        if cell.strip() and not _is_table_code_cell(cell):
                            _queue_trans("cell", (el, r_i, c_i), cell)

        total_chars_est = sum(len(t) for t in trans_texts)
        if eng_type == "ollama":
            from .config import detect_nvidia_vram_mb

            cps = 78.0 if detect_nvidia_vram_mb() else 20.0
        elif eng_type == "gemini":
            cps = 500.0
        else:
            cps = 120.0
        est_secs = max(5, int(total_chars_est / cps) + 12)
        est_min, est_rem = divmod(est_secs, 60)
        est_txt = f"~{est_min} min {est_rem:02d} s" if est_min > 0 else f"~{est_rem} s"
        console.print(
            f"  [cyan]Tiempo estimado aproximado (sin caché):[/cyan] [bold]{est_txt}[/bold] "
            f"[dim]({len(trans_texts)} segmentos, ~{total_chars_est:,} caracteres; mucho más rápido si hay caché)[/dim]"
        )

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("[cyan]{task.completed}/{task.total}[/cyan]"),
            TimeElapsedColumn(),
            TextColumn("[dim]restante[/dim]"),
            TimeRemainingColumn(),
            console=console,
        ) as progress:
            task_id = progress.add_task(f"Traduciendo {len(trans_texts)} segmentos ({pdf_path.name})", total=max(1, len(trans_texts)))

            def _on_batch(bi: int, total_b: int, ok_c: int, fail_c: int, hits_c: int) -> None:
                progress.update(
                    task_id,
                    completed=min(ok_c + fail_c, len(trans_texts)),
                    description=f"Lote {bi}/{total_b} · OK:{ok_c} Caché:{hits_c} Err:{fail_c}",
                )

            trans_out, b_ok, b_fail, b_hits = translate_batch_cached(
                trans_texts,
                target_lang=target_lang,
                source_lang=source_lang,
                engine=engine,
                preferred_model=preferred_model,
                max_items=6,
                max_chars=1800,
                on_batch=_on_batch,
            )
            translated_ok += b_ok
            translated_fail += b_fail
            cache_hits += b_hits
            progress.update(task_id, completed=max(1, len(trans_texts)))

        t_trans_elapsed = time.perf_counter() - t_trans_start

        for (kind, target, _orig), tval in zip(trans_slots, trans_out):
            if kind in ("h1", "h2", "body", "ref_heading"):
                target["text_tr"] = tval
            elif kind == "caption":
                target["caption_tr"] = tval
            elif kind == "cell":
                el_tbl, ri, ci = target
                el_tbl["rows"][ri][ci] = tval

        # ------------------------------------------------------------------
        # FASE 3: Composición editorial ReportLab (multi-template, cero solapes)
        # ------------------------------------------------------------------
        page_templates: list[PageTemplate] = []
        hf_p1 = _make_fl_page_chrome(profile, target_lang, pdf_path.name, is_first_page=True)
        hf_later = _make_fl_page_chrome(profile, target_lang, pdf_path.name, is_first_page=False)
        margin_top_later = 52.0
        margin_bot_later = 38.0
        col_h_later = ph - margin_top_later - margin_bot_later

        front_story: list[Any] = []
        if p0_banner_path and p0_banner_path.exists():
            bw, bh = p0_banner_size
            b_scale = min(full_w / max(bw, 1.0), 108.0 / max(bh, 1.0))
            b_img = RLImage(str(p0_banner_path), width=bw * b_scale, height=bh * b_scale)
            b_img.hAlign = "CENTER"
            front_story.append(b_img)
            front_story.append(Spacer(1, 5))

        front_story.append(Paragraph(_format_scientific_rl(title_tr, link_hex=link_hex, highlight_refs=False), styles["title"]))
        if authors_raw:
            auth_html = _format_scientific_rl(authors_raw, link_hex=link_hex, highlight_refs=False)
            auth_html = re.sub(r"<super[^>]*>([^<]+)</super>", rf'<font color="{link_hex}"><super rise="2.8" size="6.5">\1</super></font>', auth_html)
            auth_html = re.sub(r"([*§†‡]+)", rf'<font color="{link_hex}"><super rise="2.8" size="6.5">\1</super></font>', auth_html)
            front_story.append(Paragraph(auth_html, styles["authors"]))

        if p0_affil_notes:
            aff_joined = " ".join(a.strip() for a in p0_affil_notes if a.strip())
            if aff_joined:
                front_story.append(Paragraph(_format_author_info_rl(aff_joined, link_hex=link_hex), styles["meta_dates"]))
                front_story.append(Spacer(1, 2.5))

        if p0_metabar_path and p0_metabar_path.exists():
            mw, mh = p0_metabar_size
            m_scale = min(full_w / max(mw, 1.0), 66.0 / max(mh, 1.0))
            m_img = RLImage(str(p0_metabar_path), width=mw * m_scale, height=mh * m_scale)
            m_img.hAlign = "CENTER"
            front_story.append(m_img)
            front_story.append(Spacer(1, 3))

        lbl_abs = "RESUMEN:" if target_lang == "es" else "ABSTRACT:"
        lbl_kw = "PALABRAS CLAVE:" if target_lang == "es" else "KEYWORDS:"
        box_pad_x = 8.0
        box_pad_y = 6.5
        inner_w = full_w - 2.0 * box_pad_x
        box_rows: list[list[Any]] = []
        if abstract_tr or p0_toc_path:
            if p0_toc_path and p0_toc_path.exists():
                tw, th = p0_toc_size
                toc_max_w = inner_w * 0.44
                t_scale = min(toc_max_w / max(tw, 1.0), 125.0 / max(th, 1.0))
                disp_tw, disp_th = tw * t_scale, th * t_scale
                left_col_w = inner_w - disp_tw - 10.0
                approx_ratio = min(0.82, max(0.35, (disp_th / 11.0 * 44.0) / max(len(abstract_tr), 1)))
                ab_left, ab_rest = _split_abstract_for_toc(abstract_tr, approx_ratio)
                abs_left_html = f'<font color="{accent_hex}"><b>{lbl_abs}</b></font> ' + _format_scientific_rl(ab_left, link_hex=link_hex, highlight_refs=False)
                top_tbl = Table(
                    [[Paragraph(abs_left_html, styles["abstract"]), RLImage(str(p0_toc_path), width=disp_tw, height=disp_th)]],
                    colWidths=[left_col_w, disp_tw + 10.0],
                )
                top_tbl.setStyle(
                    TableStyle(
                        [
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (0, 0), 0),
                            ("RIGHTPADDING", (0, 0), (0, 0), 8),
                            ("LEFTPADDING", (1, 0), (1, 0), 2),
                            ("RIGHTPADDING", (1, 0), (1, 0), 0),
                            ("TOPPADDING", (0, 0), (-1, -1), 0),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                        ]
                    )
                )
                box_rows.append([top_tbl])
                if ab_rest:
                    box_rows.append([Paragraph(_format_scientific_rl(ab_rest, link_hex=link_hex, highlight_refs=False), styles["abstract"])])
            else:
                abs_html = f'<font color="{accent_hex}"><b>{lbl_abs}</b></font> ' + _format_scientific_rl(abstract_tr, link_hex=link_hex, highlight_refs=False)
                box_rows.append([Paragraph(abs_html, styles["abstract"])])

        if keywords_tr:
            kw_html = f'<font color="{accent_hex}"><b>{lbl_kw}</b></font> ' + _format_scientific_rl(keywords_tr, link_hex=link_hex, highlight_refs=False)
            box_rows.append([Paragraph(kw_html, styles["keywords"])])

        if box_rows:
            abs_box = Table(box_rows, colWidths=[full_w])
            abs_box.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), callout_fill_color),
                        ("LEFTPADDING", (0, 0), (-1, -1), box_pad_x),
                        ("RIGHTPADDING", (0, 0), (-1, -1), box_pad_x),
                        ("TOPPADDING", (0, 0), (-1, 0), box_pad_y),
                        ("BOTTOMPADDING", (0, -1), (-1, -1), box_pad_y),
                        ("TOPPADDING", (0, 1), (-1, -1), 1.5),
                        ("BOTTOMPADDING", (0, 0), (-1, -2), 1.5),
                    ]
                )
            )
            front_story.append(abs_box)

        if dates_tr:
            d_html = re.sub(
                r"\b(Recibido|Revisado|Aceptado|Publicado|Received|Revised|Accepted|Published)(\s*:)",
                rf'<font color="{accent_hex}"><b>\1\2</b></font>',
                _format_scientific_rl(dates_tr, link_hex=link_hex, highlight_refs=False),
            )
            front_story.append(_EditorialRule(full_w, accent_color, thickness=0.65, space_before=3.0, space_after=1.5))
            front_story.append(Paragraph(d_html, styles["meta_dates"]))
            dates_inserted = True

        top_margin_p1 = 18.0
        front_h = 0.0
        for flw in front_story:
            _fw, fh_i = flw.wrap(full_w, ph)
            front_h += fh_i + getattr(flw, "spaceBefore", 0) + getattr(flw, "spaceAfter", 0)
        front_h = min(front_h + 24.0, ph - top_margin_p1 - margin_bot_later)
        p1_bot_h = ph - top_margin_p1 - front_h - margin_bot_later - 8.0

        f_p1_top = Frame(mx, ph - top_margin_p1 - front_h, full_w, front_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="p1_top")
        p1_frames = [f_p1_top]
        if p1_bot_h >= 120.0:
            if use_two_cols:
                p1_frames.append(Frame(mx, margin_bot_later, col_w, p1_bot_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="p1_left"))
                p1_frames.append(Frame(mx + col_w + gutter, margin_bot_later, col_w, p1_bot_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="p1_right"))
            else:
                p1_frames.append(Frame(mx, margin_bot_later, full_w, p1_bot_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="p1_body"))
        page_templates.append(PageTemplate(id="Page1", frames=p1_frames, onPage=hf_p1))

        if use_two_cols:
            std_frames = [
                Frame(mx, margin_bot_later, col_w, col_h_later, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="left"),
                Frame(mx + col_w + gutter, margin_bot_later, col_w, col_h_later, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="right"),
            ]
        else:
            std_frames = [
                Frame(mx, margin_bot_later, full_w, col_h_later, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="body"),
            ]
        page_templates.append(PageTemplate(id="BodyStd", frames=std_frames, onPage=hf_later))

        def _build_caption_para(cap_text: str) -> Paragraph:
            txt = cap_text.strip()
            m = _CAPTION_RE.match(txt)
            if m:
                head_raw = txt[:m.end()].rstrip(" .:") + "."
                rest_raw = txt[m.end():].lstrip(" .:")
                cap_html = f"<b>{html.escape(head_raw)}</b> " + _format_scientific_rl(rest_raw, link_hex=link_hex, highlight_refs=True, format_cites=True)
            else:
                cap_html = _format_scientific_rl(txt, link_hex=link_hex, highlight_refs=True, format_cites=True)
            return Paragraph(cap_html, styles["caption"])

        story: list[Any] = list(front_story)
        if p1_bot_h >= 120.0:
            story.append(FrameBreak())
            story.append(NextPageTemplate("BodyStd"))
        else:
            story.append(NextPageTemplate("BodyStd"))
            story.append(PageBreak())

        wide_tpl_idx = 0
        ref_heading_el: dict[str, Any] | None = None
        post_ref_els: list[dict[str, Any]] = []

        def _emit_element(el: dict[str, Any]) -> None:
            nonlocal wide_tpl_idx
            k = el["kind"]
            if k == "h1":
                txt_h = el.get("text_tr") or el["text"]
                story.append(Paragraph(_format_scientific_rl(txt_h, link_hex=link_hex, highlight_refs=False), styles["h1"]))
            elif k == "h2":
                txt_h = el.get("text_tr") or el["text"]
                story.append(Paragraph(_format_scientific_rl(txt_h, link_hex=link_hex, highlight_refs=False), styles["h2"]))
            elif k == "author_item":
                for a_entry in _split_author_info_entries(el["text"]):
                    story.append(Paragraph(_format_author_info_rl(a_entry, link_hex=link_hex), styles["meta_dates"]))
            elif k == "body":
                txt_b = el.get("text_tr") or el["text"]
                story.append(Paragraph(_format_scientific_rl(txt_b, link_hex=link_hex, highlight_refs=True, format_cites=True), styles["body"]))
            elif k == "equation":
                ep = el["path"]
                ew, eh = el["w_pt"], el["h_pt"]
                max_eq_w = full_w if (el.get("is_wide") and not use_two_cols) else col_w
                e_scale = min(1.0, max_eq_w / max(ew, 1.0))
                story.append(Spacer(1, 3.0))
                img_eq = RLImage(str(ep), width=ew * e_scale, height=eh * e_scale)
                img_eq.hAlign = "CENTER"
                story.append(img_eq)
                story.append(Spacer(1, 3.0))
            elif k == "figure":
                fp = el["path"]
                fw, fh = el["w_pt"], el["h_pt"]
                cap_txt = el.get("caption_tr") or el.get("caption") or ""
                is_tbl_img = bool(el.get("is_table_img"))
                is_wide_fig = bool(el.get("is_wide")) and use_two_cols

                if is_wide_fig:
                    wide_tpl_idx += 1
                    tpl_id = f"WideTop_{wide_tpl_idx}"
                    f_scale = min(full_w * 0.96 / max(fw, 1.0), (ph * 0.42) / max(fh, 1.0), 1.05)
                    disp_w, disp_h = fw * f_scale, fh * f_scale
                    img_flw = RLImage(str(fp), width=disp_w, height=disp_h)
                    img_flw.hAlign = "CENTER"
                    wide_block: list[Any] = []
                    if cap_txt and is_tbl_img:
                        wide_block.append(_build_caption_para(cap_txt))
                    wide_block.append(img_flw)
                    if cap_txt and not is_tbl_img:
                        wide_block.append(_build_caption_para(cap_txt))
                    wide_block.append(_EditorialRule(full_w, accent_color, thickness=0.75, space_before=1.5, space_after=5.0))
                    wh = 4.0
                    for wf in wide_block:
                        _w, h_i = wf.wrap(full_w, ph)
                        wh += h_i + getattr(wf, "spaceBefore", 0) + getattr(wf, "spaceAfter", 0)
                    wh = min(wh + 6.0, col_h_later - 120.0)
                    rem_h = col_h_later - wh
                    w_frames = [
                        Frame(mx, ph - margin_top_later - wh, full_w, wh, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id=f"wt_{wide_tpl_idx}"),
                        Frame(mx, margin_bot_later, col_w, rem_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id=f"wl_{wide_tpl_idx}"),
                        Frame(mx + col_w + gutter, margin_bot_later, col_w, rem_h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id=f"wr_{wide_tpl_idx}"),
                    ]
                    page_templates.append(PageTemplate(id=tpl_id, frames=w_frames, onPage=hf_later))
                    story.append(NextPageTemplate(tpl_id))
                    story.append(PageBreak())
                    story.extend(wide_block)
                    story.append(FrameBreak())
                    story.append(NextPageTemplate("BodyStd"))
                else:
                    f_scale = min(col_w * 0.98 / max(fw, 1.0), (col_h_later * 0.48) / max(fh, 1.0))
                    disp_w, disp_h = fw * f_scale, fh * f_scale
                    img_flw = RLImage(str(fp), width=disp_w, height=disp_h)
                    img_flw.hAlign = "CENTER"
                    grp: list[Any] = [Spacer(1, 3.0)]
                    if cap_txt and is_tbl_img:
                        grp.append(_build_caption_para(cap_txt))
                    grp.append(img_flw)
                    if cap_txt and not is_tbl_img:
                        grp.append(_build_caption_para(cap_txt))
                    grp.append(_EditorialRule(col_w, accent_color, thickness=0.65, space_before=1.0, space_after=4.5))
                    story.append(KeepTogether(grp))
            elif k == "table":
                rows = el["rows"]
                if rows:
                    n_cols = max(len(r) for r in rows)
                    norm_rows = [r + [""] * (n_cols - len(r)) for r in rows]
                    tbl_w = full_w if (el.get("is_wide") and not use_two_cols) else col_w
                    tbl_flw = _make_editorial_rl_table(norm_rows, tbl_w, styles, accent_hex, link_hex)
                    cap_txt = el.get("caption_tr") or el.get("caption") or ""
                    if cap_txt:
                        cap_p = _build_caption_para(cap_txt)
                        cap_p.keepWithNext = True
                        if len(norm_rows) <= 14:
                            story.append(KeepTogether([Spacer(1, 3.0), cap_p, tbl_flw, Spacer(1, 5.0)]))
                        else:
                            story.append(Spacer(1, 3.0))
                            story.append(cap_p)
                            story.append(tbl_flw)
                            story.append(Spacer(1, 5.0))
                    else:
                        if len(norm_rows) <= 14:
                            story.append(KeepTogether([Spacer(1, 3.5), tbl_flw, Spacer(1, 5.0)]))
                        else:
                            story.append(Spacer(1, 3.5))
                            story.append(tbl_flw)
                            story.append(Spacer(1, 5.0))

        for el in elements:
            if el.get("kind") == "ref_heading":
                ref_heading_el = el
                continue
            if el.get("post_ref"):
                post_ref_els.append(el)
                continue
            _emit_element(el)

        if dates_tr and not dates_inserted:
            story.append(_EditorialRule(col_w, accent_color, thickness=0.8, space_before=4.0, space_after=2.5))
            d_html = re.sub(
                r"\b(Recibido|Revisado|Aceptado|Publicado|Received|Revised|Accepted|Published)(\s*:)",
                rf'<font color="{accent_hex}"><b>\1\2</b></font>',
                _format_scientific_rl(dates_tr, link_hex=link_hex, highlight_refs=False),
            )
            story.append(Paragraph(d_html, styles["meta_dates"]))
            dates_inserted = True

        if ref_heading_el is not None:
            txt_rh = ref_heading_el.get("text_tr") or ref_heading_el["text"]
            story.append(Paragraph(_format_scientific_rl(txt_rh, link_hex=link_hex, highlight_refs=False), styles["h1"]))

        ref_entries = split_reference_entries(ref_raw_blocks)
        for r_entry in ref_entries:
            story.append(Paragraph(_format_scientific_rl(r_entry, link_hex=link_hex, highlight_refs=False), styles["ref_item"]))

        for pr_el in post_ref_els:
            _emit_element(pr_el)

        src.close()
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        doc = BaseDocTemplate(
            str(out_pdf),
            pagesize=(pw, ph),
            title=title_tr[:140],
            author=authors_raw[:140],
        )
        doc.addPageTemplates(page_templates)
        doc.build(story)
    finally:
        if not src.is_closed:
            src.close()
        shutil.rmtree(tmp_img_dir, ignore_errors=True)

    out_doc = pymupdf.open(str(out_pdf))
    out_pages = len(out_doc)
    out_doc.close()
    total_elapsed = time.perf_counter() - t_start
    console.print(
        f"  [dim]Segmentos OK: {translated_ok} (caché: {cache_hits}) | Fallidos: {translated_fail} | "
        f"Refs verbatim: {len(ref_entries)} | Traducción: {t_trans_elapsed:.1f}s | Total: {total_elapsed:.1f}s[/dim]"
    )
    if translated_fail > 0:
        console.print(f"[yellow]Aviso: {translated_fail} segmento(s) no se pudieron traducir y quedaron en original.[/yellow]")
    return out_pdf, orig_pages, out_pages
