# Desktop UI

Requires Node.js 20+, Rust, and the operating-system prerequisites in the [Tauri guide](https://v2.tauri.app/start/prerequisites/). Install FFmpeg and ffprobe separately.

## Browser development

Run the API separately from `services/api` and start Vite:

```powershell
npm install
npm run dev
```

## Tauri development

The debug shell does not start the API. In a separate terminal, from `services/api`, install the desktop extra and run the API:

```powershell
python -m pip install -e ".[desktop]"
uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Then run:

```powershell
npm run tauri:dev
```

The Tauri hook builds a host-native API sidecar when source files change and generates platform icons from `src-tauri/app-icon.svg` on a clean checkout. Its runtime code includes faster-whisper; model weights remain external and are never downloaded by the application.

## Build

`npm run tauri:build` builds the frontend and sidecar for the current host, generates platform icons from `src-tauri/app-icon.svg`, and creates a native installer. FFmpeg/ffprobe remain system dependencies. CI builds a Debian package and installs/removes it. It builds and validates the Windows MSI and macOS DMG, including mounting the DMG and checking that the app bundle is present. These checks validate the package artifacts and the local API sidecar, but they do not launch the installed GUI. FFmpeg/ffprobe remain system dependencies.
