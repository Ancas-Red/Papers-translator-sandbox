"""Auditoría QA automática de PDFs con PyMuPDF."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf


def audit_pdf(
    pdf_path: Path,
    render_png: bool = False,
    png_dir: Path | None = None,
    max_png_pages: int = 4,
    dpi: int = 130,
) -> dict[str, Any]:
    """Audita páginas vacías, desbordes, solapes y fuentes minúsculas con PyMuPDF."""
    doc = pymupdf.open(str(pdf_path))
    empty_pages: list[int] = []
    overflow_pages: list[int] = []
    overlap_pages: list[int] = []
    tiny_font_pages: list[int] = []
    png_paths: list[str] = []

    out_dir: Path | None = None
    if render_png:
        out_dir = (png_dir or (pdf_path.parent / "_qa_png")) / pdf_path.stem
        out_dir.mkdir(parents=True, exist_ok=True)

    for idx, page in enumerate(doc):
        pnum = idx + 1
        rect = page.rect
        txt = page.get_text("text").strip()
        if len(txt) < 15:
            empty_pages.append(pnum)

        blocks = page.get_text("blocks")
        text_rects: list[pymupdf.Rect] = []
        for b in blocks:
            x0, y0, x1, y1, btxt, _bnum, btype = b
            if btype != 0 or not str(btxt).strip():
                continue
            if x1 > rect.width + 2 or y1 > rect.height + 2 or x0 < -2 or y0 < -2:
                if pnum not in overflow_pages:
                    overflow_pages.append(pnum)
            text_rects.append(pymupdf.Rect(x0, y0, x1, y1))

        for a_i in range(len(text_rects)):
            for b_i in range(a_i + 1, len(text_rects)):
                inter = text_rects[a_i] & text_rects[b_i]
                if not inter.is_empty:
                    min_area = min(text_rects[a_i].get_area(), text_rects[b_i].get_area())
                    if min_area > 0 and (inter.get_area() / min_area) > 0.35:
                        if pnum not in overlap_pages:
                            overlap_pages.append(pnum)
                        break

        try:
            d = page.get_text("dict")
            tiny_count = 0
            total_spans = 0
            for blk in d.get("blocks", []):
                for ln in blk.get("lines", []):
                    for sp in ln.get("spans", []):
                        stxt = (sp.get("text") or "").strip()
                        if len(stxt) < 3:
                            continue
                        total_spans += 1
                        if sp.get("size", 10) < 5.8:
                            tiny_count += 1
            if total_spans > 10 and (tiny_count / total_spans) > 0.15:
                tiny_font_pages.append(pnum)
        except Exception:
            pass

        if render_png and out_dir is not None and idx < max_png_pages:
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            p_out = out_dir / f"page_{pnum:02d}.png"
            pix.save(str(p_out))
            png_paths.append(str(p_out))

    page_count = len(doc)
    doc.close()
    ok = not (empty_pages or overflow_pages or overlap_pages or tiny_font_pages)
    return {
        "file": str(pdf_path),
        "size_bytes": pdf_path.stat().st_size,
        "pages": page_count,
        "ok": ok,
        "empty_pages": empty_pages,
        "overflow_pages": overflow_pages,
        "overlap_pages": overlap_pages,
        "tiny_font_pages": tiny_font_pages,
        "png_samples": png_paths,
    }
