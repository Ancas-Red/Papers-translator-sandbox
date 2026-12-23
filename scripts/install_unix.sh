#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "==========================================================="
echo " Papers Translator (Flujo Libre v3) - Instalador Linux/macOS"
echo "==========================================================="

PY_BIN="${PYTHON:-python3}"
if ! command -v "$PY_BIN" >/dev/null 2>&1; then
  echo "[ERROR] No se encontró $PY_BIN. Instala Python 3.10+."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo "Creando entorno virtual .venv..."
  "$PY_BIN" -m venv .venv
fi

source .venv/bin/activate
echo "Instalando Papers Translator y dependencias..."
python -m pip install --upgrade pip
python -m pip install .

echo ""
echo "Ejecutando asistente de configuración inicial (--setup)..."
if [ -t 0 ]; then
  papers-translator --setup || papers-translator --doctor
else
  echo "[AVISO] Terminal no interactiva: omitiendo --setup. Ejecútalo después con: papers-translator --setup"
  papers-translator --doctor
fi

echo ""
echo "Listo! Ejecuta: source .venv/bin/activate && papers-translator"
echo "(Puedes repetir el asistente cuando quieras con: papers-translator --setup)"
