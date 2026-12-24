"""CLI y menú interactivo Rich multiplataforma para Papers Translator."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table as RichTable

from . import __version__
from .backends import list_ollama_models
from .config import (
    detect_nvidia_vram_mb,
    find_ollama_executable,
    get_cache_dir,
    get_gemini_config,
    get_ollama_host,
    get_user_env_path,
    is_setup_done,
    load_dotenv_simple,
    mark_setup_done,
    recommend_ollama_model,
    save_user_env_vars,
)
from .fonts import register_unicode_fonts
from .layout import translate_paper_pdf
from .qa import audit_pdf

console = Console()


def _open_path(path: Path) -> None:
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as exc:
        console.print(f"[yellow]No se pudo abrir automáticamente ({exc}). Ruta: {path}[/yellow]")


def _pick_path_powershell(kind: str = "file", initial_dir: Path | None = None) -> Path | None:
    """Fallback nativo de Windows usando PowerShell WinForms (funciona en Python embeddable sin tkinter)."""
    if os.name != "nt":
        return None
    init = str(initial_dir) if initial_dir and initial_dir.exists() else str(Path.cwd())
    init_escaped = init.replace("'", "''")
    if kind == "folder":
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$d.Description = 'Selecciona una carpeta'; "
            f"$d.SelectedPath = '{init_escaped}'; "
            "if ($d.ShowDialog() -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }"
        )
    else:
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.OpenFileDialog; "
            "$d.Title = 'Selecciona un archivo PDF'; "
            f"$d.InitialDirectory = '{init_escaped}'; "
            "$d.Filter = 'Archivos PDF (*.pdf)|*.pdf|Todos los archivos (*.*)|*.*'; "
            "if ($d.ShowDialog() -eq 'OK') { [Console]::Out.Write($d.FileName) }"
        )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        chosen = (res.stdout or "").strip()
        if res.returncode == 0 and chosen:
            return Path(chosen)
    except Exception:
        pass
    return None


def _pick_path_dialog(kind: str = "file", initial_dir: Path | None = None) -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        init = str(initial_dir) if initial_dir and initial_dir.exists() else str(Path.cwd())
        if kind == "folder":
            chosen = filedialog.askdirectory(title="Selecciona una carpeta", initialdir=init)
        else:
            chosen = filedialog.askopenfilename(
                title="Selecciona un archivo PDF",
                initialdir=init,
                filetypes=[("Archivos PDF", "*.pdf"), ("Todos los archivos", "*.*")],
            )
        root.destroy()
        return Path(chosen) if chosen else None
    except Exception:
        return _pick_path_powershell(kind=kind, initial_dir=initial_dir)


def _open_url(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception as exc:
        console.print(f"[yellow]No se pudo abrir el navegador ({exc}). Abre manualmente: {url}[/yellow]")


def _start_ollama_daemon(exe: Path) -> bool:
    """Intenta arrancar `ollama serve` en segundo plano si no responde."""
    host = get_ollama_host()
    if list_ollama_models(host):
        return True
    try:
        kwargs: dict[str, object] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([str(exe), "serve"], **kwargs)  # type: ignore[arg-type]
        import time

        for _ in range(10):
            time.sleep(0.6)
            try:
                import requests

                r = requests.get(f"{host}/api/tags", timeout=1.5)
                if r.status_code == 200:
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def run_setup(force: bool = False) -> int:
    """Asistente interactivo inicial (--setup) para configurar Ollama local y Gemini API (opcional)."""
    load_dotenv_simple()
    if not sys.stdin.isatty():
        console.print(
            "[dim]Entrada no interactiva detectada: se omite el asistente --setup. "
            "Ejecútalo en una terminal interactiva con: papers-translator --setup[/dim]"
        )
        return 0

    console.print(
        Panel.fit(
            f"[bold cyan]ASISTENTE DE CONFIGURACIÓN INICIAL · Papers Translator v{__version__}[/bold cyan]\n"
            "Te ayudaré en menos de 1 minuto a dejar listo el mejor motor de traducción.\n"
            "[dim]Puedes repetir este asistente en cualquier momento con: papers-translator --setup[/dim]",
            border_style="cyan",
        )
    )

    vram = detect_nvidia_vram_mb()
    rec_model, rec_reason = recommend_ollama_model(vram)

    # --- Paso 1: Ollama local ---
    console.print("\n[bold cyan]1/2 · Ollama local (recomendado, gratuito y sin conexión)[/bold cyan]")
    console.print(
        Panel.fit(
            "[bold]¿Por qué instalar Ollama en tu ordenador?[/bold]\n"
            "  • [green]Mayor calidad científica[/green]: coherencia terminológica superior a traductores web gratuitos.\n"
            "  • [green]100 % privado[/green]: tus artículos PDF no salen de tu equipo.\n"
            "  • [green]Funciona sin internet[/green] y sin límites diarios ni bloqueos (error 429).\n"
            f"  • [bold]Modelo recomendado para tu equipo:[/bold] [cyan]{rec_model}[/cyan] ({rec_reason}).",
            border_style="green",
        )
    )

    exe = find_ollama_executable()
    host = get_ollama_host()
    models = list_ollama_models(host)

    if not exe and not models:
        console.print("[yellow]Estado actual:[/yellow] Ollama no está instalado en este equipo.")
        if Confirm.ask("¿Quieres instalar o descargar Ollama ahora?", default=False):
            if os.name == "nt" and shutil.which("winget"):
                console.print("  [bold][1][/bold] Abrir la página oficial (https://ollama.com/download)")
                console.print("  [bold][2][/bold] Instalar automáticamente con winget (Ollama.Ollama)")
                console.print("  [bold][0][/bold] Omitir por ahora")
                inst_pick = Prompt.ask("Opción", choices=["1", "2", "0"], default="1")
                if inst_pick == "1":
                    _open_url("https://ollama.com/download")
                    console.print(
                        f"[dim]Cuando termine la instalación, abre una terminal nueva y ejecuta: ollama pull {rec_model}[/dim]"
                    )
                elif inst_pick == "2":
                    console.print("[cyan]Ejecutando: winget install Ollama.Ollama ...[/cyan]")
                    res = subprocess.run(["winget", "install", "Ollama.Ollama"], check=False)
                    if res.returncode == 0:
                        exe = find_ollama_executable()
                        if exe:
                            console.print(f"[green]Ollama instalado.[/green] Ahora puedes descargar el modelo: [cyan]ollama pull {rec_model}[/cyan]")
                    else:
                        console.print("[yellow]winget no completó la instalación. Descárgalo en https://ollama.com/download[/yellow]")
            elif os.name == "nt":
                console.print("Descarga el instalador oficial de Ollama para Windows en [cyan]https://ollama.com/download[/cyan].")
                if Confirm.ask("¿Abrir la página oficial de descarga en el navegador?", default=True):
                    _open_url("https://ollama.com/download")
                    console.print(
                        f"[dim]Cuando termine la instalación, abre una terminal nueva y ejecuta: ollama pull {rec_model}[/dim]"
                    )
            elif platform.system() == "Darwin":
                console.print("En macOS puedes descargar Ollama desde [cyan]https://ollama.com/download[/cyan].")
                if Confirm.ask("¿Abrir la página oficial de descarga en el navegador?", default=True):
                    _open_url("https://ollama.com/download")
            else:
                console.print(
                    "En Linux puedes instalar Ollama con el comando oficial:\n"
                    "  [cyan]curl -fsSL https://ollama.com/install.sh | sh[/cyan]\n"
                    "O descargarlo desde [cyan]https://ollama.com/download[/cyan]."
                )
                if Confirm.ask("¿Abrir la página oficial de descarga en el navegador?", default=False):
                    _open_url("https://ollama.com/download")
    elif exe and not models:
        console.print(f"[yellow]Estado actual:[/yellow] Ollama está instalado ({exe}), pero no hay modelos listos/activos.")
        if Confirm.ask(f"¿Descargar ahora el modelo recomendado ({rec_model})?", default=True):
            _start_ollama_daemon(exe)
            console.print(f"[cyan]Ejecutando: ollama pull {rec_model} ...[/cyan]")
            res = subprocess.run([str(exe), "pull", rec_model], check=False)
            if res.returncode == 0:
                models = list_ollama_models(host)
                console.print(f"[green]Modelo {rec_model} descargado correctamente.[/green]")
            else:
                console.print(
                    f"[yellow]No se pudo descargar {rec_model} ahora. Reintenta más tarde con:[/yellow] ollama pull {rec_model}"
                )
    else:
        console.print(f"[green]Estado actual:[/green] Ollama activo con modelos: {', '.join(models)}")
        if rec_model not in models and exe:
            if Confirm.ask(f"¿Quieres descargar también el modelo recomendado ({rec_model})?", default=False):
                subprocess.run([str(exe), "pull", rec_model], check=False)
                models = list_ollama_models(host)

    # --- Paso 2: Gemini API (opcional) ---
    console.print("\n[bold cyan]2/2 · Gemini API (completamente opcional)[/bold cyan]")
    console.print(
        Panel.fit(
            "[bold]¿Cuándo merece la pena añadir Gemini API?[/bold]\n"
            "  • Ideal si [yellow]no tienes GPU dedicada[/yellow] o prefieres traducir más rápido en la nube.\n"
            "  • Puedes obtener una clave en la capa gratuita de [cyan]Google AI Studio[/cyan] (https://aistudio.google.com/apikey).\n"
            "  • Es [bold]totalmente opcional[/bold]: puedes omitirlo y usar Ollama local o el respaldo online gratuito.\n"
            f"  • Si la configuras, se guarda solo en tu equipo en: [dim]{get_user_env_path()}[/dim]",
            border_style="blue",
        )
    )

    g_key, g_model = get_gemini_config()
    gemini_configured = bool(g_key and g_model)
    should_ask_gemini = True
    if gemini_configured:
        console.print(f"[green]Gemini API ya está configurada[/green] (modelo: [cyan]{g_model}[/cyan]; clave oculta por seguridad).")
        should_ask_gemini = Confirm.ask("¿Quieres actualizar la configuración de Gemini API?", default=False)
    else:
        should_ask_gemini = Confirm.ask("¿Quieres configurar ahora una clave de Gemini API (opcional)?", default=False)

    if should_ask_gemini:
        entered_key = Prompt.ask(
            "Pega tu GEMINI_API_KEY (entrada oculta; deja en blanco para omitir)",
            password=True,
            default="",
            show_default=False,
        ).strip()
        if entered_key:
            entered_model = Prompt.ask(
                "Introduce tu GEMINI_MODEL (copia el ID exacto desde Google AI Studio, ej. tu modelo Flash; en blanco para omitir)",
                default="",
                show_default=False,
            ).strip()
            if entered_model:
                saved_to = save_user_env_vars(
                    {"GEMINI_API_KEY": entered_key, "GEMINI_MODEL": entered_model}
                )
                gemini_configured = True
                console.print(
                    f"[green]Gemini API guardada correctamente[/green] en [dim]{saved_to}[/dim] "
                    f"(modelo: [cyan]{entered_model}[/cyan]; la clave nunca se muestra ni se sube a GitHub)."
                )
            else:
                console.print(
                    "[yellow]No se guardó Gemini API porque falta GEMINI_MODEL. "
                    "Ambas variables son necesarias; puedes reintentarlo con --setup.[/yellow]"
                )
        else:
            console.print("[dim]Gemini API omitida.[/dim]")

    marker = mark_setup_done(
        {
            "version": __version__,
            "ollama_installed": bool(exe or models),
            "ollama_models_count": len(models),
            "gemini_configured": gemini_configured,
        }
    )
    console.print(f"\n[green]Configuración inicial guardada.[/green] Marcador: [dim]{marker}[/dim]\n")
    run_doctor()
    return 0


def run_doctor() -> int:
    """Diagnostica Python, fuentes, GPU/VRAM, Ollama y configuración opcional de Gemini."""
    load_dotenv_simple()
    tbl = RichTable(title=f"Papers Translator v{__version__} — Diagnóstico del sistema")
    tbl.add_column("Componente", style="cyan")
    tbl.add_column("Estado")
    tbl.add_column("Detalle")

    py_ok = sys.version_info >= (3, 10)
    tbl.add_row("Python", "[green]OK[/green]" if py_ok else "[red]Antiguo[/red]", sys.version.split()[0])
    tbl.add_row("Sistema operativo", "[green]OK[/green]", f"{platform.system()} {platform.release()}")

    fams = register_unicode_fonts()
    tbl.add_row(
        "Fuentes Unicode",
        "[green]OK[/green]",
        f"serif={fams['serif']['normal']} | sans={fams['sans']['normal']}",
    )

    vram = detect_nvidia_vram_mb()
    rec_model, rec_reason = recommend_ollama_model(vram)
    tbl.add_row(
        "GPU / VRAM NVIDIA",
        "[green]Detectada[/green]" if vram else "[yellow]No detectada[/yellow]",
        f"{vram / 1024:.1f} GB VRAM" if vram else "Usará CPU/Metal u otro motor",
    )

    exe = find_ollama_executable()
    host = get_ollama_host()
    models = list_ollama_models(host)
    if models:
        tbl.add_row("Ollama local", "[green]Activo[/green]", f"{host} · Modelos: {', '.join(models)}")
    elif exe:
        tbl.add_row(
            "Ollama local",
            "[yellow]Instalado (apagado)[/yellow]",
            f"{exe} — ejecuta: ollama pull {rec_model}",
        )
    else:
        tbl.add_row(
            "Ollama local",
            "[yellow]No instalado[/yellow]",
            f"Opcional pero recomendado ({rec_reason}). Descarga: https://ollama.com/download",
        )

    g_key, g_model = get_gemini_config()
    if g_key and g_model:
        tbl.add_row("Gemini API (opcional)", "[green]Configurada[/green]", f"Modelo: {g_model}")
    elif g_key and not g_model:
        tbl.add_row("Gemini API (opcional)", "[yellow]Incompleta[/yellow]", "Define GEMINI_MODEL en .env")
    else:
        tbl.add_row("Gemini API (opcional)", "[dim]No configurada[/dim]", "Opcional si no tienes GPU")

    tbl.add_row("Carpeta de caché", "[green]OK[/green]", str(get_cache_dir()))
    console.print(tbl)

    if not models:
        console.print(
            Panel.fit(
                f"[bold]Guía rápida de 1 paso para Ollama local:[/bold]\n"
                f"1) Instala Ollama desde https://ollama.com/download\n"
                f"2) Ejecuta: [cyan]ollama pull {rec_model}[/cyan]\n"
                f"Si no quieres instalar nada local, el programa usa automáticamente\n"
                f"Gemini API (si defines GEMINI_API_KEY y GEMINI_MODEL) o respaldo online gratuito.",
                border_style="yellow",
            )
        )
    return 0


def _interactive_translate() -> None:
    console.print("\n[bold cyan]Origen del documento:[/bold cyan]")
    console.print("  [bold][1][/bold] Elegir 1 archivo PDF (ventana gráfica)")
    console.print("  [bold][2][/bold] Elegir una carpeta de PDFs (ventana gráfica)")
    console.print("  [bold][3][/bold] Pegar ruta manualmente")
    console.print("  [bold][0][/bold] Volver")
    pick = Prompt.ask("Opción", choices=["1", "2", "3", "0"], default="1")
    if pick == "0":
        return
    if pick == "1":
        path = _pick_path_dialog("file", Path.home() / "Downloads")
        if path is None:
            raw = Prompt.ask("No se abrió ventana gráfica. Pega la ruta del PDF").strip().strip('"')
            path = Path(raw) if raw else None
    elif pick == "2":
        path = _pick_path_dialog("folder", Path.home() / "Downloads")
        if path is None:
            raw = Prompt.ask("No se abrió ventana gráfica. Pega la ruta de la carpeta").strip().strip('"')
            path = Path(raw) if raw else None
    else:
        raw = Prompt.ask("Pega la ruta del PDF o carpeta").strip().strip('"')
        path = Path(raw) if raw else None

    if not path or not path.exists():
        console.print("[yellow]Operación cancelada o ruta no válida.[/yellow]")
        return

    pdfs = [path] if path.is_file() else sorted(path.glob("*.pdf"))
    if not pdfs:
        console.print("[yellow]No se encontraron PDFs en esa ubicación.[/yellow]")
        return

    console.print("\n[bold cyan]Idioma destino:[/bold cyan]")
    console.print("  [bold][1][/bold] Español (es)  [bold][2][/bold] Inglés (en)  [bold][3][/bold] Portugués (pt)  [bold][4][/bold] Otro ISO")
    l_pick = Prompt.ask("Opción", choices=["1", "2", "3", "4"], default="1")
    lang = {"1": "es", "2": "en", "3": "pt"}.get(l_pick) or Prompt.ask("Código ISO (ej. fr, de, it)").strip().lower()

    console.print("\n[bold cyan]Motor de traducción:[/bold cyan]")
    console.print("  [bold][1][/bold] Automático (Ollama local → Gemini API si está en .env → Online gratuito)")
    console.print("  [bold][2][/bold] Ollama local")
    console.print("  [bold][3][/bold] Gemini API (.env)")
    console.print("  [bold][4][/bold] Online gratuito (Google / MyMemory)")
    e_pick = Prompt.ask("Opción", choices=["1", "2", "3", "4"], default="1")
    engine = {"1": "auto", "2": "ollama", "3": "gemini", "4": "online"}[e_pick]

    out_dir = (path.parent if path.is_file() else path) / f"traducidos_{lang}"
    out_dir.mkdir(parents=True, exist_ok=True)
    for pdf in pdfs:
        out_pdf = out_dir / f"{pdf.stem}-{lang}-flujo-libre.pdf"
        _, orig_p, new_p = translate_paper_pdf(pdf, out_pdf, target_lang=lang, engine=engine)
        qa = audit_pdf(out_pdf, render_png=False)
        console.print(
            Panel.fit(
                f"[bold green]PDF TRADUCIDO (FLUJO LIBRE v3)[/bold green]\n"
                f"Ruta: {out_pdf}\n"
                f"Páginas: {orig_p} → {new_p} | QA: {'[green]OK[/green]' if qa['ok'] else '[yellow]Revisar[/yellow]'}",
                border_style="green",
            )
        )
        if Confirm.ask("¿Abrir el PDF generado?", default=True):
            _open_path(out_pdf)


def _interactive_audit() -> None:
    raw = Prompt.ask("Ruta de archivo PDF o carpeta a auditar").strip().strip('"')
    target = Path(raw) if raw else None
    if not target or not target.exists():
        console.print("[yellow]Ruta inválida.[/yellow]")
        return
    pdfs = [target] if target.is_file() else sorted(target.rglob("*.pdf"))
    tbl = RichTable(title="Auditoría QA")
    tbl.add_column("Archivo", style="cyan")
    tbl.add_column("Págs", justify="right")
    tbl.add_column("Vacías")
    tbl.add_column("Desborde")
    tbl.add_column("Solape")
    tbl.add_column("Estado")
    for p in pdfs:
        qa = audit_pdf(p, render_png=False)
        tbl.add_row(
            p.name,
            str(qa["pages"]),
            str(qa["empty_pages"] or "-"),
            str(qa["overflow_pages"] or "-"),
            str(qa["overlap_pages"] or "-"),
            "[green]OK[/green]" if qa["ok"] else "[red]REVISAR[/red]",
        )
    console.print(tbl)


def _warn_if_ollama_missing(context_label: str = "modo sin internet") -> None:
    """Avisa claramente si Ollama o el modelo recomendado no están listos para traducir offline."""
    host = get_ollama_host()
    if list_ollama_models(host, timeout=1.0):
        return
    rec_model, _reason = recommend_ollama_model()
    exe = find_ollama_executable()
    if exe:
        msg = (
            f"[bold yellow]Aviso ({context_label}):[/bold yellow] Ollama está instalado, pero no tiene ningún modelo activo.\n"
            f"Para traducir [bold]100 % sin internet[/bold] con buena calidad, ejecuta:\n"
            f"  [cyan]ollama pull {rec_model}[/cyan]\n"
            f"O abre el asistente guiado con: [cyan]papers-translator --setup[/cyan]"
        )
    else:
        msg = (
            f"[bold yellow]Aviso ({context_label}):[/bold yellow] No se detectó Ollama en este equipo.\n"
            f"Para traducir [bold]100 % sin internet[/bold] (y con mejor calidad y privacidad), necesitas:\n"
            f"  1) Instalar Ollama: [cyan]https://ollama.com/download[/cyan]\n"
            f"  2) Descargar el modelo recomendado: [cyan]ollama pull {rec_model}[/cyan]\n"
            f"O ejecuta [cyan]papers-translator --setup[/cyan] (opción [bold][4][/bold] del menú) para configurarlo.\n"
            f"[dim]Sin Ollama puedes seguir traduciendo con internet (Gemini API opcional o respaldo online gratuito).[/dim]"
        )
    console.print(Panel.fit(msg, border_style="yellow"))


def _interactive_menu() -> None:
    _warn_if_ollama_missing("arranque / modo offline")
    while True:
        console.print(
            Panel.fit(
                f"[bold cyan]PAPERS TRANSLATOR v{__version__} · FLUJO LIBRE v3[/bold cyan]\n"
                "[dim]Preserva portada, colores, tipografía, tablas, figuras y ecuaciones a 300 DPI[/dim]",
                border_style="cyan",
            )
        )
        console.print("  [bold][1][/bold] Traducir un paper o carpeta de PDFs")
        console.print("  [bold][2][/bold] Diagnóstico del sistema (--doctor)")
        console.print("  [bold][3][/bold] Auditar PDFs existentes (solapes/desbordes)")
        console.print("  [bold][4][/bold] Asistente de configuración inicial (--setup)")
        console.print("  [bold][0][/bold] Salir\n")
        choice = Prompt.ask("Elige una opción", choices=["1", "2", "3", "4", "0"], default="1")
        if choice == "0":
            break
        if choice == "1":
            _interactive_translate()
        elif choice == "2":
            run_doctor()
        elif choice == "3":
            _interactive_audit()
        elif choice == "4":
            run_setup(force=True)
        Prompt.ask("\nPulsa Enter para volver al menú", default="")


def main(argv: list[str] | None = None) -> None:
    load_dotenv_simple()
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        if sys.stdin.isatty() and not is_setup_done():
            run_setup()
        _interactive_menu()
        return

    parser = argparse.ArgumentParser(
        prog="papers-translator",
        description="Traductor editorial de papers científicos en PDF (Flujo Libre v3).",
    )
    parser.add_argument("input_pdf", nargs="?", help="Ruta al PDF de entrada")
    parser.add_argument("--out", default="", help="Ruta al PDF de salida")
    parser.add_argument("--lang", default="es", help="Idioma destino ISO (por defecto: es)")
    parser.add_argument("--source-lang", default="en", help="Idioma origen ISO (por defecto: en)")
    parser.add_argument(
        "--engine",
        choices=["auto", "ollama", "gemini", "online"],
        default="auto",
        help="Motor de traducción (por defecto: auto)",
    )
    parser.add_argument("--model", default=None, help="Modelo Ollama preferido (opcional)")
    parser.add_argument("--max-pages", type=int, default=None, help="Límite opcional de páginas")
    parser.add_argument("--audit", action="store_true", help="Ejecutar auditoría QA al finalizar")
    parser.add_argument("--doctor", action="store_true", help="Ejecutar diagnóstico del sistema")
    parser.add_argument(
        "--setup",
        action="store_true",
        help="Ejecutar el asistente interactivo de configuración inicial (Ollama y Gemini API opcional)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    ns = parser.parse_args(args)
    if ns.setup:
        sys.exit(run_setup(force=True))
    if ns.doctor:
        sys.exit(run_doctor())

    if not ns.input_pdf:
        parser.print_help()
        sys.exit(1)

    in_pdf = Path(ns.input_pdf)
    if not in_pdf.exists():
        console.print(f"[red]No existe el archivo:[/red] {in_pdf}")
        sys.exit(1)

    out_pdf = (
        Path(ns.out)
        if ns.out
        else (in_pdf.parent / f"traducidos_{ns.lang}" / f"{in_pdf.stem}-{ns.lang}-flujo-libre.pdf")
    )
    if ns.engine == "ollama":
        _warn_if_ollama_missing("motor ollama")

    out_path, orig_p, new_p = translate_paper_pdf(
        in_pdf,
        out_pdf,
        target_lang=ns.lang,
        source_lang=ns.source_lang,
        engine=ns.engine,
        preferred_model=ns.model,
        max_pages=ns.max_pages,
    )
    console.print(f"[green]LISTO:[/green] {out_path} ({orig_p} -> {new_p} págs)")
    if ns.audit:
        qa = audit_pdf(out_path, render_png=False)
        console.print(f"[cyan]AUDIT:[/cyan] {json.dumps(qa, ensure_ascii=False)}")
