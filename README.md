# Papers Translator (Flujo Libre v3)

Traductor editorial de papers científicos en PDF pensado para conservar la estructura visual del artículo original mientras traduce el texto al español (u otro idioma ISO) sin solapes ni cajas rotas.

Combina **PyMuPDF** para analizar el documento (paleta editorial, tipografía, columnas, tablas, ecuaciones y gráficos raster o vectoriales) y **ReportLab** para recomponer un PDF limpio a partir del flujo traducido.

## Arquitectura y entorno portable

![Arquitectura del entorno Papers Translator (Flujo Libre v3)](docs/images/arquitectura_entorno.png)

```mermaid
flowchart LR
    A["Python 3.10+"] --> B["Entorno aislado (.venv)"]
    B --> C["5 deps ligeras:<br/>pymupdf · reportlab<br/>pillow · requests · rich"]
    C --> D{"Motor (--engine auto)"}
    D -->|"1. Sin internet"| E["Ollama local<br/>(qwen2.5:3b / 7b)"]
    D -->|"2. Opcional nube"| F["Gemini API<br/>(.env del usuario)"]
    D -->|"3. Respaldo web"| G["Google / MyMemory"]
    E --> H["Motor Flujo Libre v3<br/>+ Caché SHA-256"]
    F --> H
    G --> H
    H --> I["PDF traducido<br/>+ audit_pdf() QA"]
```

## Qué hace cada parte del proyecto

| Módulo | Función principal |
| --- | --- |
| `cli.py` | Menú interactivo con `rich`, asistente inicial `--setup`, diagnóstico `--doctor` y comandos por línea de comandos. |
| `config.py` | Rutas multiplataforma de caché, lectura/escritura segura del `.env` global del usuario, marcador `setup_done.json` y detección de GPU/VRAM NVIDIA. |
| `fonts.py` | Detección y registro automático de fuentes TTF Unicode del sistema (Windows, macOS y Linux) para tildes, eñes y símbolos científicos. |
| `backends.py` | Motores de traducción (Ollama local, Gemini API REST opcional y respaldo Google/MyMemory), lotes `<<<k>>>`, limpieza de respuestas y caché persistente SHA-256. |
| `layout.py` | Motor **Flujo Libre v3**: portada y cabecera editorial a 300 DPI, paleta dinámica, 1 o 2 columnas, tablas, ecuaciones/figuras vectoriales y referencias intactas. |
| `qa.py` | Auditoría automática (`audit_pdf()`) que comprueba páginas vacías, desbordes de margen, solapes de texto/imagen y tamaños de fuente mínimos. |

## Las 5 dependencias directas (y qué NO se instala)

En `pyproject.toml` solo hay **5 dependencias directas de Python** (`pip` añade automáticamente las subdependencias ligeras necesarias):

| Paquete | Para qué sirve |
| --- | --- |
| `pymupdf` | Lee el PDF original, extrae texto/geometría/dibujos vectoriales, genera recortes a 300 DPI y ejecuta la auditoría QA. |
| `reportlab` | Construye el nuevo PDF traducido con estilos editoriales, columnas, tablas y fluidez de texto sin solapes. |
| `pillow` | Procesa y optimiza los recortes de imágenes, portadas, gráficos y esquemas vectoriales. |
| `requests` | Realiza las peticiones HTTP hacia Ollama local (`127.0.0.1:11434`), Gemini API o los traductores web gratuitos. |
| `rich` | Dibuja el menú interactivo, las tablas de diagnóstico (`--doctor`), el asistente inicial (`--setup`) y el progreso. |

### Por qué **NO** incluye `pdf2zh`, PyTorch ni CUDA

Herramientas como `pdf2zh` arrastran **PyTorch, CUDA, modelos pesados de layout y gigabytes de descargas** que suelen fallar entre distintas versiones de Windows, macOS (Apple Silicon) o Linux y requieren configuración compleja de controladores. Flujo Libre v3 prescinde intencionadamente de todo eso para ofrecer una instalación ligera, reproducible y portable en cualquier ordenador con Python 3.10+.

## Con internet vs Sin internet

El modo por defecto (`--engine auto`) sigue este orden automático:

| Modo | Motor | ¿Necesita internet? | Privacidad | Calidad / Velocidad / Límites |
| --- | --- | --- | --- | --- |
| **Offline (recomendado)** | **Ollama local** (`qwen2.5:3b` hasta 6 GB VRAM o CPU/Metal; `qwen2.5:7b` con más VRAM) | **No** (solo para descargar el modelo la primera vez) | **100 % privado** (el PDF no sale de tu equipo) | Buena coherencia científica, **sin límites diarios ni bloqueos 429**. |
| **Online (opcional)** | **Gemini API** (clave propia de Google AI Studio) | **Sí** | Se envía el texto a la API de Google | Ideal si **no tienes GPU dedicada** y quieres traducción rápida en la nube (según cuota de tu clave). |
| **Online (respaldo automático)** | **Google / MyMemory** | **Sí** | Se envía el texto a servicios públicos gratuitos | Funciona sin instalar nada extra, pero tiene menor coherencia terminológica y puede sufrir límites de uso (`429`). |

> **Limitación honesta:** con modelos locales pequeños (3B) pueden persistir pequeños matices léxicos en español que no impiden la lectura pero conviene revisar en textos finales de publicación. Los tiempos reales dependen de la GPU/CPU disponible y del tamaño del PDF.

## Galería comparativa (antes / después)

Portada original (izquierda) frente a la salida traducida al español con Flujo Libre v3 (derecha). Los tres ejemplos proceden de artículos científicos de acceso abierto (CC-BY 4.0).

### ACS *Engineering Au* (2 columnas, caja de resumen editorial)
![Comparativa ACS Engineering Au: original y traducción al español](docs/images/compare_acs.png)

### *Scientific Reports* — Nature Portfolio (1 columna, tablas y ecuaciones)
![Comparativa Scientific Reports: original y traducción al español](docs/images/compare_nature.png)

### *Land* — MDPI (1 columna, barra lateral de metadatos en portada)
![Comparativa Land MDPI: original y traducción al español](docs/images/compare_mdpi.png)

## Instalación manual paso a paso (sin necesitar IA)

El único requisito previo es **Python 3.10 o superior**. Comprueba si ya lo tienes abriendo una terminal y escribiendo `python --version` (en macOS/Linux suele ser `python3 --version`). Si no está instalado, descárgalo desde [python.org/downloads](https://www.python.org/downloads/) *(en Windows marca la casilla **"Add python.exe to PATH"**)*.

### Opción A — Windows (PowerShell)

1. Crea una carpeta para la herramienta, crea un entorno aislado `.venv` y actívalo:
   ```powershell
   mkdir papers-translator
   cd papers-translator
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   *(Si PowerShell bloquea `Activate.ps1`, usa `cmd` y ejecuta `.venv\Scripts\activate.bat`, o ejecuta `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` una sola vez.)*
2. Instala el programa directamente desde GitHub:
   ```powershell
   python -m pip install --upgrade pip
   pip install git+https://github.com/Ancas-Red/Papers-translator-sandbox.git
   ```
3. Ejecuta el asistente de configuración inicial:
   ```powershell
   papers-translator --setup
   ```
4. Comprueba el estado de tu equipo:
   ```powershell
   papers-translator --doctor
   ```
5. Abre el programa:
   ```powershell
   papers-translator
   ```

### Opción B — macOS (Terminal)

1. Crea la carpeta, el entorno aislado `.venv` y actívalo:
   ```bash
   mkdir -p ~/papers-translator
   cd ~/papers-translator
   python3 -m venv .venv
   source .venv/bin/activate
   ```
2. Instala desde GitHub:
   ```bash
   python -m pip install --upgrade pip
   pip install git+https://github.com/Ancas-Red/Papers-translator-sandbox.git
   ```
3. Configura, verifica y abre:
   ```bash
   papers-translator --setup
   papers-translator --doctor
   papers-translator
   ```

### Opción C — Linux (Terminal)

1. Crea la carpeta, el entorno aislado `.venv` y actívalo *(en Ubuntu/Debian puede hacer falta `sudo apt install python3-venv python3-tk`)*:
   ```bash
   mkdir -p ~/papers-translator
   cd ~/papers-translator
   python3 -m venv .venv
   source .venv/bin/activate
   ```
2. Instala desde GitHub:
   ```bash
   python -m pip install --upgrade pip
   pip install git+https://github.com/Ancas-Red/Papers-translator-sandbox.git
   ```
3. Configura, verifica y abre:
   ```bash
   papers-translator --setup
   papers-translator --doctor
   papers-translator
   ```

### Alternativa con instalador del repositorio clonado

Si prefieres clonar el repositorio completo (para consultar pruebas o scripts):

- **Windows:** `git clone https://github.com/Ancas-Red/Papers-translator-sandbox.git`, entra en la carpeta y ejecuta `.\scripts\install_windows.bat` (o haz doble clic sobre el archivo).
- **Linux / macOS:** `git clone https://github.com/Ancas-Red/Papers-translator-sandbox.git`, entra en la carpeta y ejecuta `chmod +x scripts/install_unix.sh && ./scripts/install_unix.sh`.

Ambos instaladores crean `.venv`, instalan el paquete y lanzan automáticamente `papers-translator --setup`.

## ¿Qué pregunta el asistente `papers-translator --setup`?

Se ejecuta **automáticamente una sola vez** la primera vez que abres `papers-translator` sin argumentos en una terminal interactiva (y nunca molesta en comandos automáticos como `papers-translator paper.pdf` o `--doctor`). También puedes repetirlo cuando quieras con `papers-translator --setup` o desde la opción `[4]` del menú principal.

Solo hace **2 preguntas claras**:

1. **Ollama local (recomendado):** explica por qué mejora la calidad, la privacidad y el uso sin internet, y te recomienda el modelo adecuado para tu GPU/CPU (por ejemplo `qwen2.5:3b`).
   - Si no está instalado, te ofrece abrir `https://ollama.com/download` (o usar `winget install Ollama.Ollama` en Windows / mostrar el comando `curl` en Linux).
   - Si ya está instalado pero sin el modelo recomendado, te ofrece ejecutar `ollama pull <modelo>`.
2. **Gemini API (totalmente opcional):** pensado para quien **no tiene GPU dedicada** y prefiere traducir en la nube con la capa gratuita de [Google AI Studio](https://aistudio.google.com/apikey).
   - Puedes dejarlo en blanco para omitirlo.
   - Si introduces tu `GEMINI_API_KEY` (entrada oculta) y tu `GEMINI_MODEL`, se guardan **solo en tu ordenador** en el archivo global `.env` de la carpeta de caché (`%LOCALAPPDATA%\papers-translator\.env` en Windows, `~/Library/Caches/papers-translator/.env` en macOS o `~/.cache/papers-translator/.env` en Linux). Nunca se muestra la clave por pantalla ni se sube a GitHub.

Al terminar guarda `setup_done.json` en esa misma carpeta de caché y muestra `papers-translator --doctor`.

## Uso diario

### Menú interactivo

```bash
papers-translator
```

Desde el menú puedes:
- `[1]` Traducir un archivo PDF o una carpeta entera de PDFs (con ventana gráfica o pegando ruta).
- `[2]` Ejecutar el diagnóstico del sistema (`--doctor`).
- `[3]` Auditar PDFs ya traducidos (páginas vacías, desbordes, solapes).
- `[4]` Repetir el asistente de configuración inicial (`--setup`).

### Línea de comandos (CLI)

```bash
# Traducción automática al español con auditoría QA
papers-translator ruta/al/paper.pdf --audit

# Elegir ruta de salida, idioma y motor concreto
papers-translator ruta/al/paper.pdf --out salida_es.pdf --lang es --engine ollama --model qwen2.5:3b --audit

# Probar rápidamente solo las primeras 2 páginas
papers-translator ruta/al/paper.pdf --max-pages 2 --out prueba.pdf --audit
```

Opciones disponibles:

| Opción | Descripción | Valor por defecto |
| --- | --- | --- |
| `input_pdf` | Ruta al PDF de entrada | *(abre menú interactivo si se omite)* |
| `--out` | Ruta al PDF de salida | `<carpeta>/traducidos_<lang>/<nombre>-<lang>-flujo-libre.pdf` |
| `--lang` | Idioma destino (código ISO) | `es` |
| `--source-lang` | Idioma origen (código ISO) | `en` |
| `--engine` | `auto`, `ollama`, `gemini` u `online` | `auto` |
| `--model` | Modelo de Ollama preferido | detección automática |
| `--max-pages` | Límite opcional de páginas a procesar | todas |
| `--audit` | Ejecuta la auditoría QA al finalizar e imprime el JSON | desactivado |
| `--setup` | Ejecuta el asistente interactivo de configuración inicial (Ollama y Gemini API opcional) | — |
| `--doctor` | Diagnostica el entorno y recomienda configuración | — |
| `--version` | Muestra la versión instalada | — |

## Configuración manual opcional con `.env`

Además del asistente `--setup`, puedes copiar `.env.example` como `.env` en tu carpeta de trabajo (está ignorado por `.gitignore`) o editar el `.env` global en la carpeta de caché:

```env
OLLAMA_HOST=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:3b

GEMINI_API_KEY=
GEMINI_MODEL=
```

*(Escribe en `GEMINI_MODEL` el identificador exacto del modelo disponible en tu cuenta de Google AI Studio.)*

Para cambiar la ubicación de la caché de traducciones, define `PAPERS_TRANSLATOR_CACHE_DIR`.

## Estructura del proyecto

```text
Papers-translator-sandbox/
├── pyproject.toml
├── .env.example
├── scripts/
│   ├── install_windows.bat
│   └── install_unix.sh
├── docs/images/
│   ├── arquitectura_entorno.png
│   ├── compare_acs.png
│   ├── compare_nature.png
│   └── compare_mdpi.png
├── src/papers_translator/
│   ├── cli.py        # CLI, menú interactivo Rich, --setup y --doctor
│   ├── config.py     # Carga/guardado de .env, caché, setup_done.json y GPU/VRAM
│   ├── fonts.py      # Registro multiplataforma de fuentes TTF Unicode
│   ├── backends.py   # Ollama local, Gemini REST opcional, respaldo online y caché SHA-256
│   ├── layout.py     # Motor Flujo Libre v3 (PyMuPDF + ReportLab)
│   └── qa.py         # Auditoría QA automática (vacías, desbordes, solapes, fuentes)
└── tests/
    └── test_core.py
```

## Pruebas

```bash
python -m unittest discover -s tests -v
```

## Licencia

Distribuido bajo licencia [MIT](LICENSE).
