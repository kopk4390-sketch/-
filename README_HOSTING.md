# Render Hosting

This folder now includes a Flask web app that is ready for Render.

## Local run

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## Files used by Render

- `app.py` : Flask entry point
- `subtitle_core.py` : shared SRT and translation logic
- `templates/index.html` : web UI
- `requirements.txt` : Python dependencies
- `render.yaml` : Render service config
- `Procfile` : fallback process command

## Deploy to Render

1. Create a new GitHub repository.
2. Upload this project to that repository.
3. In Render, click `New +` -> `Web Service`.
4. Connect your GitHub repository.
5. Render should read `render.yaml` automatically.
6. If Render asks for commands manually, use:
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `gunicorn app:app`

## What the hosted version includes

- Paste or upload `.srt`
- Preview subtitle rows
- Translate subtitle text
- Download the output as `.srt`

## What is not included in the hosted version

- The old PyQt desktop UI in `pov.py`
- MP3 clip export
- Desktop-only drag and timeline editing features
