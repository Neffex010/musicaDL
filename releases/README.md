# Releases

`latest.json` es el manifiesto que consulta la app para auto-actualizarse.
Genera el ZIP y el manifiesto con:

```powershell
.\.venv\Scripts\python.exe release.py --version 2.2.0 --changelog "Notas"
```

Despues:

1. Sube `releases/MusicaDL-2.2.0.zip` a GitHub Releases (o a tu hosting).
2. Ejecuta otra vez con `--url` (o `--base-url`) apuntando al ZIP publico.
3. Publica `releases/latest.json` en la URL configurada en Ajustes
   (por defecto, `raw.githubusercontent.com/<usuario>/musicaDL/main/releases/latest.json`).

El bloque `engines` del manifiesto es opcional: si dejas `url`/`sha256`
vacios, la app consulta GitHub para actualizar yt-dlp y ffmpeg.
