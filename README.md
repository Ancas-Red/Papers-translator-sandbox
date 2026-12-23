# Papers Translator (Flujo Libre v3)

Traductor editorial de papers científicos en PDF pensado para conservar la estructura visual del artículo original mientras traduce el texto al español (u otro idioma ISO) sin solapes ni cajas rotas.

Combina **PyMuPDF** para analizar el documento (paleta editorial, tipografía, columnas, tablas, ecuaciones y gráficos raster o vectoriales) y **ReportLab** para recomponer un PDF limpio a partir del flujo traducido.

## Qué hace

- **Portada y cabecera editorial:** recorta a 300 DPI el encabezado o banner superior de la página 1 (logos, sellos Open Access, barras de metadatos) y respeta el tamaño de página de origen.
- **Paleta y tipografía dinámicas:** detecta los colores dominantes de títulos, enlaces y cajas de resumen, y distingue familias serif y sans-serif (fuentes TTF Unicode del sistema en Windows, macOS y Linux).
- **Maquetación adaptativa (1 o 2 columnas):** conserva artículos de 1 columna (p. ej. *Nature*, *MDPI*) y de 2 columnas (p. ej. *ACS*), filtrando encabezados/pies repetidos y marcas de agua verticales en el margen.
- **Ecuaciones, figuras y esquemas vectoriales:** recorta ecuaciones con notación matemática compleja, imágenes y esquemas vectoriales agrupados a 300 DPI, emparejando los pies de figura traducidos.
- **Tablas:** las tablas de texto se renderizan con ajuste de palabra natural (sin cortes en mitad de palabra); las tablas con alta densidad matemática se conservan como recorte nítido a 300 DPI.
- **Referencias intactas:** mantiene las citas bibliográficas en su idioma original y sin perder numeración en formatos `(1)`, `[1]` o `1.`.
- **Auditoría QA integrada (`--audit`):** detecta páginas vacías, desbordes, solapes de texto y fuentes demasiado pequeñas mediante PyMuPDF.
- **Caché persistente SHA-256:** evita retraducir segmentos ya procesados al repetir ejecuciones o ajustar parámetros.

## Galería comparativa (antes / después)

Portada original (izquierda) frente a la salida traducida al español con Flujo Libre v3 (derecha). Los tres ejemplos proceden de artículos científicos de acceso abierto (CC-BY 4.0).

### ACS *Engineering Au* (2 columnas, caja de resumen editorial)
![Comparativa ACS Engineering Au: original y traducción al español](docs/images/compare_acs.png)

### *Scientific Reports* — Nature Portfolio (1 columna, tablas y ecuaciones)
![Comparativa Scientific Reports: original y traducción al español](docs/images/compare_nature.png)

### *Land* — MDPI (1 columna, barra lateral de metadatos en portada)
![Comparativa Land MDPI: original y traducción al español](docs/images/compare_mdpi.png)

## Portabilidad real y motores de traducción

Este repositorio **no** depende de PyTorch/CUDA ni de herramientas externas como `pdf2zh`. Su `pyproject.toml` declara únicamente **5 dependencias directas de Python** (al instalar `pymupdf`, pip añade sus propias dependencias transitivas automáticamente):

- `pymupdf` (lectura, análisis geométrico, recortes a 300 DPI y auditoría QA)
- `reportlab` (composición editorial del PDF de salida)
- `pillow` (procesado de imágenes y recortes)
- `requests` (llamadas HTTP a Ollama, Gemini API o respaldo online)
- `rich` (interfaz CLI, diagnóstico `--doctor` y menú interactivo)

Respecto a los motores de traducción (`--engine auto`, comportamiento por defecto):

1. **Ollama local (recomendado, gratuito y sin conexión):** el comando `--doctor` y la selección automática detectan tu VRAM NVIDIA (si existe) y sugieren un modelo adecuado (por ejemplo `qwen2.5:3b` para equipos sin GPU dedicada o hasta 6 GB de VRAM, y `qwen2.5:7b` para 8–10 GB o más). Si Ollama está instalado pero cerrado, el programa intenta arrancarlo automáticamente. No se descarga ningún modelo sin que tú lo pidas (`ollama pull ...`).
2. **Gemini API (opcional):** útil si no tienes GPU dedicada y prefieres traducir en la nube. Copia `.env.example` como `.env` y define tanto `GEMINI_API_KEY` como `GEMINI_MODEL`. Si falta alguna de las dos variables, el motor se considera no configurado (el modelo nunca va fijado en el código fuente).
3. **Respaldo online gratuito (Google / MyMemory):** si no hay Ollama local activo ni Gemini configurado, la herramienta recurre automáticamente a estos servicios públicos para que funcione tras instalar las 5 dependencias. Ten en cuenta que estos servicios pueden aplicar límites de uso (`429`) y ofrecen menor coherencia terminológica que un LLM local o Gemini.

> **Limitación honesta:** con modelos pequeños locales (3B) pueden persistir pequeños matices léxicos en español que no impiden la lectura pero conviene revisar en textos finales de publicación. Los tiempos reales dependen de la GPU/CPU disponible y del tamaño del PDF.

## Instalación en 2 pasos

Requiere **Python 3.10 o superior**.

### Windows (PowerShell o doble clic)

1. Clona el repositorio y ejecuta el instalador automático:
   ```powershell
   git clone https://github.com/Ancas-Red/Papers-translator-sandbox.git
   cd Papers-translator-sandbox
   .\scripts\install_windows.bat
   ```
2. *(Opcional, recomendado)* Instala [Ollama](https://ollama.com/download) y descarga el modelo sugerido por `--doctor`, por ejemplo:
   ```powershell
   ollama pull qwen2.5:3b
   ```

### Linux / macOS

1. Clona el repositorio y ejecuta el instalador:
   ```bash
   git clone https://github.com/Ancas-Red/Papers-translator-sandbox.git
   cd Papers-translator-sandbox
   chmod +x scripts/install_unix.sh
   ./scripts/install_unix.sh
   ```
2. *(Opcional, recomendado)* Instala [Ollama](https://ollama.com/download) y descarga el modelo sugerido por `--doctor`, por ejemplo:
   ```bash
   ollama pull qwen2.5:3b
   ```

### Instalación manual alternativa (cualquier sistema)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install .
```

## Uso

### Menú interactivo

Si ejecutas el comando sin argumentos, se abre un menú guiado con `rich` (elegir PDF o carpeta, idioma destino, motor y auditoría):

```bash
papers-translator
```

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
| `--doctor` | Diagnostica el entorno y recomienda configuración | — |
| `--version` | Muestra la versión instalada | — |

### Diagnóstico del sistema (`--doctor`)

Antes de traducir por primera vez (o al cambiar de ordenador), ejecuta:

```bash
papers-translator --doctor
```

Comprueba la versión de Python, el sistema operativo, las fuentes Unicode disponibles para ReportLab, la GPU/VRAM NVIDIA detectada, el estado de Ollama local y los modelos instalados, la configuración opcional de Gemini API en `.env` y la ruta multiplataforma de caché.

## Configuración opcional con `.env`

Copia `.env.example` como `.env` si quieres fijar parámetros sin pasar flags (el archivo `.env` está ignorado en `.gitignore`):

```env
OLLAMA_HOST=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:3b

GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.8-flash
```

Para cambiar la ubicación de la caché de traducciones, puedes definir `PAPERS_TRANSLATOR_CACHE_DIR`.

## Estructura del proyecto

```text
Papers-translator-sandbox/
├── pyproject.toml
├── .env.example
├── scripts/
│   ├── install_windows.bat
│   └── install_unix.sh
├── docs/images/
│   ├── compare_acs.png
│   ├── compare_nature.png
│   └── compare_mdpi.png
├── src/papers_translator/
│   ├── cli.py        # CLI y menú interactivo Rich + --doctor
│   ├── config.py     # Carga de .env, rutas de caché y detección de GPU/VRAM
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
