@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."

echo ========================================================
echo  Papers Translator (Flujo Libre v3) - Instalador Windows
echo ========================================================

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] No se encontro Python en PATH. Instala Python 3.10+ desde python.org.
    pause
    exit /b 1
)

if not exist ".venv" (
    echo Creando entorno virtual .venv...
    python -m venv .venv
)

call ".venv\Scripts\activate.bat"
echo Instalando Papers Translator y dependencias...
python -m pip install --upgrade pip
python -m pip install .

echo.
echo Ejecutando diagnostico (--doctor)...
papers-translator --doctor

echo.
echo Listo! Ejecuta: .venv\Scripts\papers-translator.exe
pause
