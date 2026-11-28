# CORVID

Desktop OSINT toolkit for Windows. Searches a username, e-mail, phone number, name, domain or IP across public sources and groups the results by whether they likely belong to the same person.

Built with Tauri + React for the UI and a Python engine that runs locally.

![Identity view](.github/screenshots/identity.png)

## Screenshots

| | |
|---|---|
| ![Start screen](.github/screenshots/home.png) | ![Username scan in progress](.github/screenshots/scan.png) |
| ![Domain lookup](.github/screenshots/domain.png) | ![Photo geolocation](.github/screenshots/geo.png) |

## Features

- **Username search** across ~12,000 sites (Sherlock, Maigret and WhatsMyName lists merged, plus a few Turkish sites). Every hit is re-checked with a random username to cut false positives; blocked pages are reported as unverified instead of "not found".
- **Identity resolution**: downloads profile photos, compares faces (OpenCV YuNet + SFace) and image hashes, looks at cross-links, e-mails, names and locations, then splits accounts into *same person / probably / namesakes*.
- **E-mail, phone, domain and IP lookups**, breach and infostealer checks (XposedOrNot, LeakCheck, Hudson Rock, optional HIBP key).
- **Images**: reverse image search links, EXIF/XMP forensics, error level analysis, photo geolocation (EXIF, OSM geocoding, Overpass, Mapillary, sun position).
- **Cases**: graph board, timeline, notes, HTML/PDF/JSON/CSV export.
- **Monitoring** of handles, e-mails, domains and pages.
- **Optional AI** through free-tier providers (Gemini, Groq, Cerebras, OpenRouter, Mistral) or a local Ollama model. Everything else works without a key.
- **MCP server** so the engine can be used from MCP clients.

## Running from source

Requirements: Python 3.11+, Node 20+, Rust (stable).

```bash
cd core
pip install -e .
corvid username someuser -p quick

cd ../apps/desktop
npm install
npm run tauri dev
```

In dev mode the app starts the engine with `python -m corvid serve`; set `CORVID_PYTHON` if your interpreter has a different name.

API keys are entered in the app's settings and stored in the Windows Credential Manager.

## Building

```bash
pip install pyinstaller
pyinstaller tools/release/corvid-engine.spec --distpath build/engine --workpath build/pyi
cd apps/desktop && npm run tauri build    # NSIS installer, bundles build/engine
```

## Tests

```bash
pip install -e "core[test]" && pytest core
cd apps/desktop && npm run typecheck
```

## Project layout

```
core/corvid/       engine: CLI, local API server, MCP server, modules
core/tests/        engine tests
apps/desktop/      Tauri + React app
tools/             site list builder, validator, benchmark, release spec
```

The site list is rebuilt with `tools/build_sites.py` and checked nightly by `tools/validate_sites.py` (GitHub Actions).

## Notes

The engine only listens on 127.0.0.1 and requires a per-launch token. Data stays in `%LOCALAPPDATA%\io.github.kozoukioden.corvid`.

Use it only for lawful purposes and on targets you are allowed to investigate.

## License

MIT. Site data comes from Sherlock (MIT), Maigret (MIT) and WhatsMyName (CC BY-SA 4.0); see `core/corvid/data/ATTRIBUTION.md`.
