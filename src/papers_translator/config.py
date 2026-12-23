"""Configuración multiplataforma, carga ligera de .env y detección de GPU/VRAM."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ENV_LOADED = False


def get_cache_dir() -> Path:
    """Devuelve un directorio de caché multiplataforma apropiado para el usuario."""
    custom = os.environ.get("PAPERS_TRANSLATOR_CACHE_DIR", "").strip()
    if custom:
        d = Path(custom)
    elif os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData" / "Local")
        d = base / "papers-translator"
    elif platform.system() == "Darwin":
        d = Path.home() / "Library" / "Caches" / "papers-translator"
    else:
        xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
        base = Path(xdg) if xdg else (Path.home() / ".cache")
        d = base / "papers-translator"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_user_env_path() -> Path:
    """Ruta global del archivo .env del usuario dentro del directorio de caché."""
    return get_cache_dir() / ".env"


def get_setup_done_path() -> Path:
    """Archivo marcador que indica que el asistente inicial (--setup) ya se ejecutó."""
    return get_cache_dir() / "setup_done.json"


def is_setup_done() -> bool:
    return get_setup_done_path().exists()


def mark_setup_done(meta: dict[str, object] | None = None) -> Path:
    """Guarda el marcador setup_done.json sin almacenar nunca claves ni secretos."""
    payload: dict[str, object] = {
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    if meta:
        for k, v in meta.items():
            if "key" in k.lower() or "secret" in k.lower() or "token" in k.lower():
                continue
            payload[k] = v
    target = get_setup_done_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def save_user_env_vars(updates: dict[str, str], env_path: Path | None = None) -> Path:
    """Actualiza pares KEY=VALUE en el .env global del usuario sin imprimir ni filtrar secretos."""
    target = env_path or get_user_env_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    clean_updates = {k.strip(): str(v).strip() for k, v in updates.items() if k and k.strip()}
    lines: list[str] = []
    if target.exists():
        lines = target.read_text(encoding="utf-8").splitlines()

    seen: set[str] = set()
    new_lines: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in clean_updates:
                new_lines.append(f"{key}={clean_updates[key]}")
                seen.add(key)
                continue
        new_lines.append(raw)

    for key, val in clean_updates.items():
        if key not in seen:
            new_lines.append(f"{key}={val}")

    content = "\n".join(new_lines).rstrip("\n") + "\n"
    target.write_text(content, encoding="utf-8")
    if os.name != "nt":
        try:
            os.chmod(target, 0o600)
        except Exception:
            pass

    for key, val in clean_updates.items():
        if val:
            os.environ[key] = val
    return target


def load_dotenv_simple(env_path: Path | None = None) -> None:
    """Carga pares KEY=VALUE desde .env sin dependencias externas (no pisa variables existentes).

    Orden de prioridad:
    1) env_path explícito (si se proporciona)
    2) .env en el directorio actual
    3) .env en la raíz del proyecto
    4) .env global en get_cache_dir() / ".env"
    """
    global ENV_LOADED
    candidates: list[Path] = []
    if env_path:
        candidates.append(env_path)
    candidates.extend([
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
        get_user_env_path(),
    ])

    for p in candidates:
        if not p.exists() or not p.is_file():
            continue
        try:
            for raw in p.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = val
            ENV_LOADED = True
        except Exception:
            continue


def get_translation_cache_path() -> Path:
    return get_cache_dir() / "translation_cache.json"


def get_ollama_host() -> str:
    return os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").strip().rstrip("/")


def get_default_ollama_model() -> str | None:
    val = os.environ.get("OLLAMA_MODEL", "").strip()
    return val or None


def get_gemini_config() -> tuple[str, str]:
    """Devuelve (api_key, model_name) leídos estrictamente del entorno (sin hardcodear el modelo)."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", "").strip()
    return api_key, model


def find_ollama_executable() -> Path | None:
    """Localiza el ejecutable `ollama` en PATH o rutas habituales de Windows/macOS/Linux."""
    in_path = shutil.which("ollama")
    if in_path:
        return Path(in_path)
    candidates: list[Path] = []
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidates.append(Path(local_app) / "Programs" / "Ollama" / "ollama.exe")
        candidates.append(Path(r"C:\Program Files\Ollama\ollama.exe"))
    elif platform.system() == "Darwin":
        candidates.extend([
            Path("/Applications/Ollama.app/Contents/Resources/ollama"),
            Path("/usr/local/bin/ollama"),
            Path("/opt/homebrew/bin/ollama"),
        ])
    else:
        candidates.extend([Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama")])
    for c in candidates:
        if c.exists():
            return c
    return None


def detect_nvidia_vram_mb() -> int | None:
    """Consulta VRAM total vía nvidia-smi si está disponible. Devuelve MiB o None."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            first_line = res.stdout.strip().splitlines()[0].strip()
            return int(float(first_line))
    except Exception:
        pass
    return None


def recommend_ollama_model(vram_mb: int | None = None) -> tuple[str, str]:
    """Recomienda un modelo Ollama adecuado según la VRAM detectada."""
    if vram_mb is None:
        vram_mb = detect_nvidia_vram_mb()
    if vram_mb is None:
        return "qwen2.5:3b", "sin GPU NVIDIA detectada (ligero y compatible con CPU/Metal)"
    if vram_mb <= 6144:
        return "qwen2.5:3b", f"GPU de ~{vram_mb / 1024:.1f} GB VRAM (cabe 100 % en GPU)"
    if vram_mb <= 10240:
        return "qwen2.5:7b", f"GPU de ~{vram_mb / 1024:.1f} GB VRAM (equilibrio calidad/velocidad)"
    return "qwen2.5:7b", f"GPU de ~{vram_mb / 1024:.1f} GB VRAM"
