"""Registro multiplataforma de fuentes TTF Unicode para ReportLab."""

from __future__ import annotations

import os
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

_FONTS_REGISTERED = False
_FONT_FAMILIES: dict[str, dict[str, str]] = {}


def _first_existing_quad(quads: list[tuple[Path, Path, Path, Path]]) -> tuple[Path, Path, Path, Path] | None:
    for quad in quads:
        if all(p.exists() for p in quad):
            return quad
    return None


def register_unicode_fonts() -> dict[str, dict[str, str]]:
    """Registra familias TTF serif/sans/mono en Windows, macOS o Linux con respaldo nativo."""
    global _FONTS_REGISTERED, _FONT_FAMILIES
    if _FONTS_REGISTERED:
        return _FONT_FAMILIES

    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    linux_fonts = [
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/liberation"),
        Path("/usr/share/fonts/truetype/liberation2"),
        Path("/usr/share/fonts/truetype/noto"),
        Path("/usr/share/fonts/liberation"),
        Path("/usr/share/fonts/TTF"),
    ]
    mac_fonts = [Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts"), Path("/System/Library/Fonts")]

    serif_quads = [
        (win_fonts / "times.ttf", win_fonts / "timesbd.ttf", win_fonts / "timesi.ttf", win_fonts / "timesbi.ttf"),
        (win_fonts / "georgia.ttf", win_fonts / "georgiab.ttf", win_fonts / "georgiai.ttf", win_fonts / "georgiaz.ttf"),
    ]
    sans_quads = [
        (win_fonts / "arial.ttf", win_fonts / "arialbd.ttf", win_fonts / "ariali.ttf", win_fonts / "arialbi.ttf"),
        (win_fonts / "segoeui.ttf", win_fonts / "segoeuib.ttf", win_fonts / "segoeuii.ttf", win_fonts / "segoeuiz.ttf"),
    ]
    mono_quads = [
        (win_fonts / "consola.ttf", win_fonts / "consolab.ttf", win_fonts / "consolai.ttf", win_fonts / "consolaz.ttf"),
        (win_fonts / "cour.ttf", win_fonts / "courbd.ttf", win_fonts / "couri.ttf", win_fonts / "courbi.ttf"),
    ]

    for d in mac_fonts:
        serif_quads.append((d / "Times New Roman.ttf", d / "Times New Roman Bold.ttf", d / "Times New Roman Italic.ttf", d / "Times New Roman Bold Italic.ttf"))
        sans_quads.append((d / "Arial.ttf", d / "Arial Bold.ttf", d / "Arial Italic.ttf", d / "Arial Bold Italic.ttf"))
        mono_quads.append((d / "Courier New.ttf", d / "Courier New Bold.ttf", d / "Courier New Italic.ttf", d / "Courier New Bold Italic.ttf"))

    for d in linux_fonts:
        serif_quads.append((d / "LiberationSerif-Regular.ttf", d / "LiberationSerif-Bold.ttf", d / "LiberationSerif-Italic.ttf", d / "LiberationSerif-BoldItalic.ttf"))
        serif_quads.append((d / "DejaVuSerif.ttf", d / "DejaVuSerif-Bold.ttf", d / "DejaVuSerif-Italic.ttf", d / "DejaVuSerif-BoldItalic.ttf"))
        sans_quads.append((d / "LiberationSans-Regular.ttf", d / "LiberationSans-Bold.ttf", d / "LiberationSans-Italic.ttf", d / "LiberationSans-BoldItalic.ttf"))
        sans_quads.append((d / "DejaVuSans.ttf", d / "DejaVuSans-Bold.ttf", d / "DejaVuSans-Oblique.ttf", d / "DejaVuSans-BoldOblique.ttf"))
        mono_quads.append((d / "LiberationMono-Regular.ttf", d / "LiberationMono-Bold.ttf", d / "LiberationMono-Italic.ttf", d / "LiberationMono-BoldItalic.ttf"))
        mono_quads.append((d / "DejaVuSansMono.ttf", d / "DejaVuSansMono-Bold.ttf", d / "DejaVuSansMono-Oblique.ttf", d / "DejaVuSansMono-BoldOblique.ttf"))

    specs = {
        "serif": (
            "PT_Serif",
            serif_quads,
            {"normal": "Times-Roman", "bold": "Times-Bold", "italic": "Times-Italic", "boldItalic": "Times-BoldItalic"},
        ),
        "sans": (
            "PT_Sans",
            sans_quads,
            {"normal": "Helvetica", "bold": "Helvetica-Bold", "italic": "Helvetica-Oblique", "boldItalic": "Helvetica-BoldOblique"},
        ),
        "mono": (
            "PT_Mono",
            mono_quads,
            {"normal": "Courier", "bold": "Courier-Bold", "italic": "Courier-Oblique", "boldItalic": "Courier-BoldOblique"},
        ),
    }

    families: dict[str, dict[str, str]] = {}
    for key, (fam_name, quads, fallback) in specs.items():
        found = _first_existing_quad(quads)
        if found:
            f_reg, f_bd, f_it, f_bi = found
            try:
                names = {
                    "normal": fam_name,
                    "bold": f"{fam_name}-Bold",
                    "italic": f"{fam_name}-Italic",
                    "boldItalic": f"{fam_name}-BoldItalic",
                }
                pdfmetrics.registerFont(TTFont(names["normal"], str(f_reg)))
                pdfmetrics.registerFont(TTFont(names["bold"], str(f_bd)))
                pdfmetrics.registerFont(TTFont(names["italic"], str(f_it)))
                pdfmetrics.registerFont(TTFont(names["boldItalic"], str(f_bi)))
                pdfmetrics.registerFontFamily(
                    fam_name,
                    normal=names["normal"],
                    bold=names["bold"],
                    italic=names["italic"],
                    boldItalic=names["boldItalic"],
                )
                families[key] = names
                continue
            except Exception:
                pass
        families[key] = fallback

    _FONT_FAMILIES = families
    _FONTS_REGISTERED = True
    return families
