# Holocron
**Holocron** is a self-contained, zero-dependency WebUI and Windows system tray controller for [mpv](https://mpv.io). Designed with home theaters and projectors in mind, it connects to mpv's Windows named-pipe JSON IPC server to provide live HDR tone-mapping telemetry, pixel-accurate screen masking, automatic display refresh-rate and Windows HDR switching, and real-time `vo=gpu-next` image processing.

*(Tip: Add a screenshot or GIF of the WebUI right here!)*

---

## Key Features

* **Zero External Dependencies:** Built entirely with the Python 3 standard library—no `pip install`, Node.js, or external web frameworks required.
* **Live HDR Tone-Mapping & Telemetry:**
  * Real-time SVG tone-curve visualization mapping source mastering peaks (`max-luma` / `MaxCLL`) to your display's target peak nits.
  * Live switching between **Tone Map HDR** and **Passthrough HDR** (automatically toggling Windows Advanced Color / HDR on the monitor running mpv).
  * Full control over `bt.2390`, `spline`, `st2094-40`, `reinhard`, and `clip` curves, knee/slope tuning, dynamic peak detection (`hdr-compute-peak`), and contrast recovery presets.
* **Projector & Screen Aspect Controls:**
  * Pixel-accurate Top, Bottom, Left, and Right screen masking using scale/pan transforms with an interactive screen preview diagram.
  * **Stretch to Fill** toggle for anamorphic setups and subtitle margin locking (`sub-use-margins`).
  * One-click black-bar removal via `autocrop.lua`.
* **Display Automation (Windows):**
  * **Auto Refresh Rate Switching:** Matches the active monitor's refresh rate (e.g., 23.976, 24, 25, 50, 59.94, 60 Hz) to the video's frame rate and restores the desktop rate when playback stops.
  * **Auto Gamut Switching:** Automatically switches `target-prim` between BT.2020 and BT.709 based on the incoming signal.
* **Image Processing & Output:** Live tuning for luma/chroma upscalers (`ewa_lanczossharp`, `ewa_lanczos`), anti-ringing, debanding, dithering algorithms (`fruit`, `ordered`, `error-diffusion`), target TRC (`Gamma 2.2` / `BT.1886`), and 3D `.cube` LUTs.
* **HTPC Playback & Diagnostics:** Remote playback controls, audio/subtitle track switching, live input/output stream metadata, and a real-time performance monitor (render times, CPU/GPU load & temps, and 10-minute frame-drop counters).
* **Windows System Tray Mode:** Runs quietly in the Windows notification area (similar to madVR) with single-instance protection.

---

## Prerequisites

* **Windows 10 / 11** (Windows APIs are used for named-pipe IPC, display refresh-rate switching, Windows HDR toggling, and system tray integration; basic console mode works cross-platform).
* **Python 3.10+** (no third-party packages required).
* **mpv** configured with `vo=gpu-next` and the JSON IPC server enabled.
* *(Optional)* [`autocrop.lua`](https://github.com) in your mpv `scripts` folder to use the **Remove black bars** button.

---

## Setup

### 1. Configure `mpv.conf`
Add the following lines to your `mpv.conf` (typically located at `%APPDATA%\mpv\mpv.conf` or `portable_config\mpv.conf`) so Holocron can communicate with mpv:

```ini
input-ipc-server=\\.\pipe\mpvsocket
```

### 2. Clone the Repository
```bash
git clone https://github.com<your-username>/holocron.git
cd holocron
```

---

## Usage

### Quick Start (Windows)
Double-click **`start_webui.bat`** in the project folder to launch Holocron.

By default, the WebUI runs on **`http://127.0.0.1:8080`** (and is also accessible from a phone or tablet on your local network via `http://<YOUR-PC-IP>:8080`).

### Advanced Launch Options
If you prefer running the Python script directly from a terminal or shortcut:

* **Windows System Tray Mode** (launches in the notification area and opens your browser):
  ```bash
  python server.py --tray
  ```
* **Silent Background Tray Mode** (ideal for a Windows Startup shortcut):
  ```bash
  pythonw.exe server.py --tray --no-browser
  ```
* **Console / Debug Mode**:
  ```bash
  python server.py
  ```

---

## Configuration & Saved Files

Holocron automatically creates and manages three JSON files in its root directory:

* `webui_settings.json` — Stores your saved settings when clicking **Save settings** in the top bar and automatically reapplies them whenever mpv connects.
* `config.json` — Stores the IPC pipe path (`\\.\pipe\mpvsocket`), `mpv.conf` path, and profile preferences.
* `profiles.json` — Stores custom profiles and signal-based auto-apply rules (`HDR10 / PQ`, `Dolby Vision`, `HLG`, `SDR`).

---

## License

[MIT](LICENSE)
