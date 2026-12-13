# MusicaDL

Descargador de música de escritorio para Windows, portable y con interfaz propia.

- Descarga audio de YouTube (y otros sitios compatibles con `yt-dlp`) en MP3, M4A, FLAC u Opus.
- Cola con varios trabajos en paralelo: pausar y reanudar, reordenar, reintentos y detalle de errores.
- Reintento automático de fallos temporales, con espera configurable y opción de adelantarlo.
- Límite de velocidad global (o por perfil) para no saturar la conexión.
- Perfiles de descarga reutilizables (calidad, carpeta de salida, formato).
- Buscador y filtros por estado, con historial que se conserva entre sesiones.
- Biblioteca local con búsqueda, orden por fecha o tamaño, apertura de la carpeta y borrado de archivos.
- Aviso de enlaces duplicados o no válidos antes de encolar.
- Interfaz cálida y legible: navegación lateral con acento, contadores, estados vacíos y tarjetas claras.
- Atajos de teclado, enlaces `musicaDL://` y una sola instancia de la app.
- Actualizaciones automáticas de la app y de los motores (`yt-dlp`, `ffmpeg`).

## Atajos

- `Ctrl+V`: pegar y encolar la URL del portapapeles.
- `Ctrl+Enter`: añadir la URL escrita.
- `Ctrl+F`: buscar en Descargas.
- `Espacio`: pausar o reanudar las tareas seleccionadas.
- `Supr`: cancelar las tareas seleccionadas.
- `Ctrl+L`: limpiar las tareas terminadas.

## Requisitos

- Windows 10 u 11 (64 bits).
- Para ejecutar desde el código: Python 3.10 o superior.

## Ejecutar desde el código

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python.exe launcher.py
```

Los motores (`yt-dlp` y `ffmpeg`) se descargan la primera vez:

```powershell
.\.venv\Scripts\python.exe bootstrap.py
```

## Compilar

```powershell
.\.venv\Scripts\pip install pyinstaller
.\.venv\Scripts\python.exe release.py --version 2.5.0 --changelog "Notas de la version"
```

El resultado queda en `dist\MusicaDL` y el paquete en `releases\MusicaDL-2.5.0.zip`.
El manifiesto de actualización se escribe en `releases\latest.json`; revisa
[`releases/README.md`](releases/README.md) para publicarlo.

## Datos

La app es portable: `data`, `cache`, `logs` y `engines` viven junto al ejecutable.
Ninguno de esos directorios se sube al repositorio.
