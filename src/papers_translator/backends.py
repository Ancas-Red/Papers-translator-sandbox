"""Motores de traducción: Ollama local (principal), Gemini API (opcional REST) y respaldo online gratuito."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

import requests
from rich.console import Console

from .config import (
    find_ollama_executable,
    get_default_ollama_model,
    get_gemini_config,
    get_ollama_host,
    get_translation_cache_path,
    recommend_ollama_model,
)

console = Console()

_PROMPT_VER = "pt-sci-v5"
_GOOGLE_BLOCKED = False
_OLLAMA_MODEL_CACHE: str | None = None
_OLLAMA_CHECKED = False
_HTTP_SESSION: requests.Session | None = None

_CTRL_PUA_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b\ue000-\uf8ff□■▪●•]+")
_MARKER_RE = re.compile(r"<{2,4}\s*(\d+)\s*>{1,4}")
_STRAY_MARKER_RE = re.compile(r"<{2,4}\s*\d*\s*>{1,4}|>{2,}|<<<")
_NO_TRANSLATE_RE = re.compile(
    r"^(?:[\d\s\.,;:()\-\+\*/=%°±≤≥<>–—·×]+|https?://\S+|doi:\S+|10\.\d{4,}/\S+|[\w.\-+]+@[\w\-]+\.[\w.\-]+)$",
    flags=re.IGNORECASE,
)

LANG_NAMES = {
    "es": "Spanish",
    "en": "English",
    "pt": "Portuguese",
    "fr": "French",
    "de": "German",
    "it": "Italian",
}

STD_HEADINGS_ES: dict[str, str] = {
    "ACKNOWLEDGMENTS": "AGRADECIMIENTOS",
    "ACKNOWLEDGEMENT": "AGRADECIMIENTOS",
    "ACKNOWLEDGEMENTS": "AGRADECIMIENTOS",
    "ASSOCIATED CONTENT": "CONTENIDO ASOCIADO",
    "AUTHOR INFORMATION": "INFORMACIÓN DE LOS AUTORES",
    "REFERENCES": "REFERENCIAS",
    "BIBLIOGRAPHY": "BIBLIOGRAFÍA",
    "INTRODUCTION": "INTRODUCCIÓN",
    "METHODS": "MÉTODOS",
    "MATERIALS AND METHODS": "MATERIALES Y MÉTODOS",
    "ADDITIONAL INFORMATION": "Información Adicional",
    "PUBLISHER'S NOTE": "Nota del Editor",
    "EXPERIMENTAL SECTION": "SECCIÓN EXPERIMENTAL",
    "EXPERIMENTAL": "EXPERIMENTAL",
    "RESULTS AND DISCUSSION": "RESULTADOS Y DISCUSIÓN",
    "RESULTS": "RESULTADOS",
    "DISCUSSION": "DISCUSIÓN",
    "CONCLUSIONS": "CONCLUSIONES",
    "CONCLUSION": "CONCLUSIÓN",
    "CORRESPONDING AUTHORS": "Autores Correspondientes",
    "CORRESPONDING AUTHOR": "Autor de Correspondencia",
    "AUTHORS": "Autores",
    "AUTHOR CONTRIBUTIONS": "Contribuciones de los Autores",
    "FUNDING": "Financiamiento",
    "DATA AVAILABILITY": "Disponibilidad de Datos",
    "CONFLICTS OF INTEREST": "Conflictos de Interés",
    "COMPETING INTERESTS": "Intereses en Competencia",
    "NOTES": "Notas",
    "SUPPORTING INFORMATION": "Información de Soporte",
    "SUPPLEMENTARY MATERIAL": "Material Suplementario",
    "ABBREVIATIONS": "Abreviaturas",
    "ABSTRACT": "Resumen",
    "KEYWORDS": "Palabras clave",
}

_PORTUGUESE_LEAK_RE = re.compile(
    r"\b(?:Avaliando|Avaliação|Desempenho|Análise|População|Bacia|Água|Múltiplas|Escalas|Não|São|Você)\b"
)

_ES_TERM_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bpolímeros\s+amin[óo]\b", re.I), "aminopolímeros"),
    (re.compile(r"\bamin[óo]\s*pol[íi]meros?\b", re.I), "aminopolímeros"),
    (re.compile(r"\bamin[óo]polares\b", re.I), "aminopolímeros"),
    (re.compile(r"\beficiencia\s+femenina\b", re.I), "eficiencia de aminas"),
    (re.compile(r"\bplotea\b", re.I), "grafica"),
    (re.compile(r"\bplotean\b", re.I), "grafican"),
    (re.compile(r"\bplotead(o|a|os|as)\b", re.I), r"graficad\1"),
    (re.compile(r"\bploteando\b", re.I), "graficando"),
    (re.compile(r"\bworkflow\b", re.I), "flujo de trabajo"),
    (re.compile(r"\bframeworks\b", re.I), "marcos"),
    (re.compile(r"\binsights\b", re.I), "hallazgos"),
    (re.compile(r"\binconsistent\b", re.I), "inconsistente"),
    (re.compile(r"\blumped\b", re.I), "agrupado"),
    (re.compile(r"\bAQUISICI[ÓO]N\b", re.I), "AGRADECIMIENTOS"),
    (re.compile(r"\bBeyond\s+", re.I), "Más allá de "),
    (re.compile(r"\bTiempo-temperatura\b"), "Tiempo-Temperatura"),
    (re.compile(r"\bAvaliando\b", re.I), "Evaluando"),
    (re.compile(r"\bAvaliação\b", re.I), "Evaluación"),
    (re.compile(r"\bDesempenho\b", re.I), "Desempeño"),
    (re.compile(r"\bAnálise\b", re.I), "Análisis"),
    (re.compile(r"\bPopulação\b", re.I), "Población"),
    (re.compile(r"\bBacia\b", re.I), "Cuenca"),
]


def _get_session() -> requests.Session:
    global _HTTP_SESSION
    if _HTTP_SESSION is None:
        _HTTP_SESSION = requests.Session()
    return _HTTP_SESSION


def load_trans_cache(cache_path: Path | None = None) -> dict[str, str]:
    target = cache_path or get_translation_cache_path()
    try:
        if target.exists():
            data = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_trans_cache(cache: dict[str, str], cache_path: Path | None = None) -> None:
    target = cache_path or get_translation_cache_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=0), encoding="utf-8")
        os.replace(tmp, target)
    except Exception:
        pass


def make_cache_key(text: str, source_lang: str, target_lang: str, engine_id: str) -> str:
    return hashlib.sha256(
        f"{_PROMPT_VER}|{source_lang}|{target_lang}|{engine_id}|{text}".encode("utf-8")
    ).hexdigest()


def clean_llm_out(t: str) -> str:
    t = _CTRL_PUA_RE.sub("", (t or "").strip())
    t = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", t).strip()
    t = re.sub(
        r"^(?:Here is the translation|Here's the translation|Aquí está la traducción|Traducción(?: al español)?)\s*:\s*",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip()
    t = _STRAY_MARKER_RE.sub("", t).strip()
    t = re.sub(r"\s{2,}", " ", t).strip()
    if len(t) >= 2 and ((t[0] == '"' and t[-1] == '"') or (t[0] == "“" and t[-1] == "”")):
        t = t[1:-1].strip()
    return t


def polish_scientific_text(text: str, target_lang: str = "es", orig: str = "") -> str:
    if target_lang != "es" or not text:
        return text
    out = text
    if orig and not re.match(r"^\s*[\(\[]?\d", orig):
        out = re.sub(r"^\s*\d{1,2}\s+(?=[A-ZÁÉÍÓÚÑa-záéíóúñ])", "", out)
    out = re.sub(r"(\([A-Z]{2,6}\))\s*\1", r"\1", out)
    for pat, repl in _ES_TERM_FIXES:
        out = pat.sub(repl, out)
    return out


def translation_looks_corrupt(orig: str, tr: str, target_lang: str = "es") -> bool:
    o = (orig or "").strip()
    t = (tr or "").strip()
    if not t:
        return True
    if "<<<" in t or ">>" in t:
        return True
    if target_lang == "es" and _PORTUGUESE_LEAK_RE.search(t) and not _PORTUGUESE_LEAK_RE.search(o):
        return True
    if len(o) >= 40:
        if len(t) > max(140, int(len(o) * 1.90)):
            return True
        if len(t) < int(len(o) * 0.36):
            return True
    elif len(o) >= 12 and len(t) > max(110, int(len(o) * 3.0)):
        return True
    return False


def _parse_markers_partial(raw: str, n: int) -> dict[int, str]:
    ms = list(_MARKER_RE.finditer(raw))
    out: dict[int, str] = {}
    for i, m in enumerate(ms):
        num = int(m.group(1))
        if 1 <= num <= n:
            end = ms[i + 1].start() if i + 1 < len(ms) else len(raw)
            val = clean_llm_out(raw[m.end():end])
            if val:
                out[num] = val
    return out


def _build_system_prompt(source_lang: str, target_lang: str) -> str:
    lang_name = LANG_NAMES.get(target_lang, target_lang)
    return (
        f"You are an expert scientific translator ({source_lang} -> formal academic {lang_name}). "
        f"Translate EVERY numbered segment faithfully and completely into natural, precise {lang_name}. "
        "Strict rules: "
        "1) Keep ALL chemical formulas, acronyms, equation numbers (eq 1..eq N), numbers, units, ranges, "
        "author names, journal names, ORCID URLs, DOIs, and citations intact. "
        "NEVER invent acronym expansions or alter numerical values. "
        "2) Use exact academic terminology and NEVER leave ordinary English words untranslated. "
        "3) Translate each <<<k>>> segment SEPARATELY and keep its exact <<<k>>> marker on its own line. "
        "NEVER emit leading digits like '1 ' before a translated sentence, NEVER merge two segments, "
        "NEVER drop a marker, and NEVER add notes, explanations, markdown fences, or surrounding quotes."
    )


def list_ollama_models(host: str | None = None, timeout: float = 2.0) -> list[str]:
    base = (host or get_ollama_host()).rstrip("/")
    try:
        r = _get_session().get(f"{base}/api/tags", timeout=timeout)
        if r.status_code == 200:
            return [m.get("name") for m in r.json().get("models", []) if m.get("name")]
    except Exception:
        pass
    return []


def detect_ollama_model(preferred: str | None = None, auto_start: bool = True) -> str | None:
    """Detecta (y opcionalmente arranca) Ollama local priorizando el modelo adecuado a la VRAM."""
    global _OLLAMA_CHECKED, _OLLAMA_MODEL_CACHE
    env_pref = preferred or get_default_ollama_model()
    if _OLLAMA_CHECKED and _OLLAMA_MODEL_CACHE and not preferred:
        return _OLLAMA_MODEL_CACHE
    _OLLAMA_CHECKED = True

    host = get_ollama_host()
    models = list_ollama_models(host)

    if not models and auto_start:
        exe = find_ollama_executable()
        if exe:
            try:
                kwargs: dict[str, Any] = {
                    "stdout": subprocess.DEVNULL,
                    "stderr": subprocess.DEVNULL,
                }
                if os.name == "nt":
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.Popen([str(exe), "serve"], **kwargs)
                for _ in range(12):
                    time.sleep(0.75)
                    models = list_ollama_models(host)
                    if models:
                        break
            except Exception:
                pass

    if not models:
        _OLLAMA_MODEL_CACHE = None
        return None
    if env_pref and env_pref in models:
        _OLLAMA_MODEL_CACHE = env_pref
        return env_pref
    rec_model, _reason = recommend_ollama_model()
    for candidate in (rec_model, "qwen2.5:3b", "gemma3:4b"):
        if candidate in models:
            _OLLAMA_MODEL_CACHE = candidate
            return candidate
    _OLLAMA_MODEL_CACHE = models[0]
    return _OLLAMA_MODEL_CACHE


def _ollama_chat_batch(
    texts: list[str],
    model: str,
    target_lang: str = "es",
    source_lang: str = "en",
) -> dict[int, str]:
    host = get_ollama_host()
    sys_msg = _build_system_prompt(source_lang, target_lang)
    payload = "\n\n".join(f"<<<{i}>>>\n{t[:3500]}" for i, t in enumerate(texts, 1))
    est_ch = sum(len(t[:3500]) for t in texts)
    r = _get_session().post(
        f"{host}/api/chat",
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": payload},
            ],
            "stream": False,
            "keep_alive": "10m",
            "options": {
                "temperature": 0.1,
                "repeat_penalty": 1.05,
                "num_ctx": 4096,
                "num_predict": min(max(384, int(est_ch * 0.72) + 256), 3072),
            },
        },
        timeout=120,
    )
    r.raise_for_status()
    raw = ((r.json().get("message") or {}).get("content") or "").strip()
    if len(texts) == 1 and not _MARKER_RE.search(raw):
        cleaned = clean_llm_out(raw)
        return {1: cleaned} if cleaned else {}
    return _parse_markers_partial(raw, len(texts))


def _gemini_chat_batch(
    texts: list[str],
    api_key: str,
    model: str,
    target_lang: str = "es",
    source_lang: str = "en",
) -> dict[int, str]:
    """Llamada REST directa a Gemini API (sin dependencias extra ni modelo hardcodeado)."""
    sys_msg = _build_system_prompt(source_lang, target_lang)
    payload = "\n\n".join(f"<<<{i}>>>\n{t[:3500]}" for i, t in enumerate(texts, 1))
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    r = _get_session().post(
        url,
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json={
            "system_instruction": {"parts": [{"text": sys_msg}]},
            "contents": [{"role": "user", "parts": [{"text": payload}]}],
            "generationConfig": {"temperature": 0.1},
        },
        timeout=60,
    )
    r.raise_for_status()
    data = r.json()
    cands = data.get("candidates") or []
    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
    raw = "".join(p.get("text", "") for p in parts).strip()
    if len(texts) == 1 and not _MARKER_RE.search(raw):
        cleaned = clean_llm_out(raw)
        return {1: cleaned} if cleaned else {}
    return _parse_markers_partial(raw, len(texts))


def _split_chunks(text: str, max_len: int = 430) -> list[str]:
    if len(text) <= max_len:
        return [text]
    sentences = re.split(r"(?<=[.!?])\s+", text)
    chunks: list[str] = []
    current = ""
    for s in sentences:
        if len(s) > max_len:
            if current:
                chunks.append(current)
                current = ""
            for i in range(0, len(s), max_len):
                chunks.append(s[i : i + max_len])
        elif len(current) + len(s) + 1 <= max_len:
            current = f"{current} {s}".strip()
        else:
            chunks.append(current)
            current = s
    if current:
        chunks.append(current)
    return chunks


def _translate_online_fallback(text: str, target_lang: str = "es", source_lang: str = "en") -> tuple[str, bool]:
    global _GOOGLE_BLOCKED
    clean = text.strip()
    if not clean or len(clean) <= 3 or _NO_TRANSLATE_RE.match(clean):
        return clean, True

    sess = _get_session()
    if not _GOOGLE_BLOCKED:
        try:
            r = sess.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client": "gtx", "sl": source_lang, "tl": target_lang, "dt": "t", "q": clean[:4500]},
                timeout=15,
            )
            if r.status_code == 429:
                _GOOGLE_BLOCKED = True
            elif r.status_code == 200:
                data = r.json()
                out = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
                if out:
                    return out, True
        except Exception:
            pass

    try:
        chunks = _split_chunks(clean, max_len=430)
        translated_parts: list[str] = []
        ok_all = True
        for chunk in chunks:
            r = sess.get(
                "https://api.mymemory.translated.net/get",
                params={"q": chunk, "langpair": f"{source_lang}|{target_lang}"},
                timeout=15,
            )
            if r.status_code == 200:
                data = r.json()
                t_txt = ((data.get("responseData") or {}).get("translatedText") or "").strip()
                if t_txt and "MYMEMORY WARNING" not in t_txt.upper():
                    translated_parts.append(t_txt)
                    continue
            ok_all = False
            translated_parts.append(chunk)
        if translated_parts and (ok_all or any(a != b for a, b in zip(translated_parts, chunks))):
            return " ".join(translated_parts), True
    except Exception:
        pass
    return clean, False


def resolve_engine(engine: str = "auto", preferred_model: str | None = None) -> tuple[str, str]:
    """Resuelve el motor activo y devuelve (tipo_motor, identificador_modelo)."""
    eng = (engine or "auto").strip().lower()
    gemini_key, gemini_model = get_gemini_config()

    if eng == "ollama":
        m = detect_ollama_model(preferred=preferred_model)
        if m:
            return "ollama", m
        return "online", "online-fallback"

    if eng == "gemini":
        if gemini_key and gemini_model:
            return "gemini", gemini_model
        return "online", "online-fallback"

    if eng == "online":
        return "online", "online-fallback"

    # auto: Ollama local -> Gemini API (si ambas env vars existen) -> Online gratuito
    m = detect_ollama_model(preferred=preferred_model)
    if m:
        return "ollama", m
    if gemini_key and gemini_model:
        return "gemini", gemini_model
    return "online", "online-fallback"


def translate_batch_cached(
    texts: list[str],
    target_lang: str = "es",
    source_lang: str = "en",
    engine: str = "auto",
    preferred_model: str | None = None,
    max_items: int = 6,
    max_chars: int = 1800,
    on_batch: Any = None,
) -> tuple[list[str], int, int, int]:
    """Traduce una lista de textos con caché SHA-256 persistente, deduplicación y lotes <<<k>>>."""
    eng_type, eng_model = resolve_engine(engine=engine, preferred_model=preferred_model)
    cache_engine_id = f"{eng_type}:{eng_model}"
    gemini_key, _gemini_model = get_gemini_config()
    cache = load_trans_cache()

    results: list[str | None] = [None] * len(texts)
    ok_cnt = 0
    fail_cnt = 0
    cache_hits = 0
    unique_map: dict[str, list[int]] = {}

    for idx, t in enumerate(texts):
        s = (t or "").strip()
        if not s or len(s) <= 3 or _NO_TRANSLATE_RE.match(s):
            results[idx] = s
            ok_cnt += 1
            continue
        if target_lang == "es":
            m_std = re.match(r"^(\d+(?:\.\d+)*\.?\s+)?([A-Za-z][A-Za-z\s]+?)\s*$", s)
            if m_std and m_std.group(2).strip().upper() in STD_HEADINGS_ES:
                prefix = m_std.group(1) or ""
                results[idx] = f"{prefix}{STD_HEADINGS_ES[m_std.group(2).strip().upper()]}"
                ok_cnt += 1
                continue
        if eng_type in ("ollama", "gemini"):
            ck = make_cache_key(s, source_lang, target_lang, cache_engine_id)
            if ck in cache and not translation_looks_corrupt(s, cache[ck], target_lang=target_lang):
                results[idx] = polish_scientific_text(cache[ck], target_lang, orig=s)
                ok_cnt += 1
                cache_hits += 1
                continue
        unique_map.setdefault(s, []).append(idx)

    unique_keys = list(unique_map.keys())

    def _assign(s: str, val: str, ok: bool) -> None:
        nonlocal ok_cnt, fail_cnt
        final_val = polish_scientific_text(clean_llm_out(val), target_lang, orig=s)
        for orig_idx in unique_map[s]:
            results[orig_idx] = final_val
            if ok:
                ok_cnt += 1
            else:
                fail_cnt += 1

    def _run_slice(slice_keys: list[str]) -> None:
        if not slice_keys:
            return
        remaining = slice_keys
        if eng_type in ("ollama", "gemini"):
            try:
                if eng_type == "ollama":
                    got = _ollama_chat_batch(slice_keys, eng_model, target_lang=target_lang, source_lang=source_lang)
                else:
                    got = _gemini_chat_batch(slice_keys, gemini_key, eng_model, target_lang=target_lang, source_lang=source_lang)
                missing: list[str] = []
                for pos, s in enumerate(slice_keys, 1):
                    val = got.get(pos, "")
                    if val and not translation_looks_corrupt(s, val, target_lang=target_lang):
                        val_p = polish_scientific_text(val, target_lang, orig=s)
                        _assign(s, val_p, True)
                        cache[make_cache_key(s, source_lang, target_lang, cache_engine_id)] = val_p
                    else:
                        missing.append(s)
                if len(missing) < len(slice_keys):
                    save_trans_cache(cache)
                if missing and len(slice_keys) > 1:
                    if len(missing) <= 2:
                        for ms_s in missing:
                            _run_slice([ms_s])
                    else:
                        mid = max(1, len(missing) // 2)
                        _run_slice(missing[:mid])
                        _run_slice(missing[mid:])
                    return
                remaining = missing
            except Exception as exc:
                console.print(f"[yellow]Aviso {eng_type} ({exc}); dividiendo lote o usando respaldo...[/yellow]")
                if len(slice_keys) > 1:
                    mid = max(1, len(slice_keys) // 2)
                    _run_slice(slice_keys[:mid])
                    _run_slice(slice_keys[mid:])
                    return

        for s in remaining:
            out, ok = _translate_online_fallback(s, target_lang=target_lang, source_lang=source_lang)
            _assign(s, out, ok)

    cur: list[str] = []
    cur_len = 0
    batches: list[list[str]] = []
    for s in unique_keys:
        ln = len(s)
        if cur and (len(cur) >= max_items or cur_len + ln > max_chars):
            batches.append(cur)
            cur, cur_len = [], 0
        cur.append(s)
        cur_len += ln
    if cur:
        batches.append(cur)

    for bi, b in enumerate(batches, 1):
        _run_slice(b)
        if on_batch:
            on_batch(bi, len(batches), ok_cnt, fail_cnt, cache_hits)

    final_out = [results[i] if results[i] is not None else texts[i] for i in range(len(texts))]
    return final_out, ok_cnt, fail_cnt, cache_hits
