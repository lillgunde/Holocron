# MPV WebUI for Windows

A self-contained, phone-first Web UI for controlling **mpv** on Windows in real time over mpv's JSON IPC named pipe. The UI is modeled after the visual feel/UX of the Tesseract VP demo (dark control panel, pills/sliders, live telemetry, pinned controls) and mapped to real **mpv/libplacebo (`vo=gpu-next`)** properties.

<img src="Assets/webui_preview_1.png" alt="App demo screenshot" width="1080">

<img src="Assets/webui_preview_2.png" alt="App demo screenshot" width="1080">

## What this does

- Runs a local Python web server (`http://127.0.0.1:8080`) with an embedded frontend.
- Connects to mpv via Windows named pipe JSON IPC (`\\.\pipe\mpvsocket`).
- Sends `set_property` changes immediately (throttled ~30ms for sliders).
- Polls mpv state for live telemetry (signal, peaks, fps, codec, VO, drops, etc.).
- Saves named profiles and auto-applies profiles by signal type (HDR10/PQ, DV heuristic, HLG, SDR).
- Can write managed settings into your real `mpv.conf` while preserving unrelated lines/comments (creates a timestamped `.bak-*` backup first).

## Files

All files are in this folder:

- `server.py` — Python stdlib HTTP server + mpv IPC bridge + embedded UI
- `start_webui.bat` — one-click Windows launcher (shows local LAN URL)
- `mpv.conf.example` — example mpv config tuned for HTPC + `gpu-next` + IPC
- `config.json` — runtime config (created automatically)
- `profiles.json` — saved profiles + auto-load rules (created automatically)

## Requirements

- Windows
- Python 3.8+ installed (`py` launcher recommended)
- mpv for Windows (with `gpu-next` / libplacebo support)

No Node.js, no npm, no pip packages.

## 1) Configure mpv

Copy the relevant settings from `mpv.conf.example` into your mpv config.

### Where `mpv.conf` usually lives

- `%APPDATA%\mpv\mpv.conf` (most common)
- or `portable_config\mpv.conf` next to `mpv.exe`

The important line for this WebUI is:

```ini
input-ipc-server=\\.\pipe\mpvsocket
```

The example also includes:

```ini
osc=no
osd-level=0
vo=gpu-next
gpu-api=vulkan
hwdec=d3d11va-copy
scale=ewa_lanczossharp
tone-mapping=bt.2390
video-aspect-override=2.35
sub-use-margins=yes
```

Adjust the CIH margin values to your actual screen/mask.

## 2) Install `autocrop.lua` (for "Strip Black Bars Now")

The Aspect tab's **Strip Black Bars Now** button triggers:

- mpv command: `script-binding autocrop/toggle_crop`

To make that work, place `autocrop.lua` in one of these locations:

- `%APPDATA%\mpv\scripts\autocrop.lua`
- or `portable_config\scripts\autocrop.lua`

You can use the common mpv autocrop script (community script) named `autocrop.lua` that exposes the `autocrop/toggle_crop` script binding. If the script is missing, the button will not have an effect (other UI controls still work).

## 3) Start mpv (with IPC enabled)

Start mpv normally after updating `mpv.conf`. For a quick manual test, you can also run:

```bat
mpv --input-ipc-server=\\.\pipe\mpvsocket --vo=gpu-next --gpu-api=vulkan "C:\path\to\movie.mkv"
```

If mpv is not running, the WebUI will stay in **Disconnected (preview mode)** and still let you browse the interface.

## 4) Start the WebUI

Double-click:

- `start_webui.bat`

Or run manually:

```bat
py -3 server.py
```

Then open:

- On the same PC: `http://127.0.0.1:8080`
- On phone/tablet (same LAN): `http://<your-pc-ip>:8080`

The launcher prints the local LAN URL.

## UI overview (mapped to mpv)

### Tone Mapping tab
- **Target Peak Brightness** -> `target-peak` (50-300 nits, step 5)
- **Tone Mapping Curve** -> `tone-mapping` (`bt.2390`, `spline`, `st2094-40`, `reinhard`, `clip`)
- **Tone Mapping Param** -> `tone-mapping-param`
- **Dynamic Peak Detection** -> `hdr-compute-peak`
- **Peak Percentile** -> `hdr-peak-percentile`
- **Scene thresholds** -> `hdr-scene-threshold-low` / `hdr-scene-threshold-high`
- **Gamut Mapping** -> `gamut-mapping-mode`
- **Deband** -> `deband`, `deband-iterations`, `deband-threshold`
- Live SVG curve preview + measured peak (`video-params/sig-peak` / `max-luma`) vs `target-peak`
- SDR banner when playing SDR (`video-params/gamma` indicates SDR)

### Aspect tab (2.35:1 CIH / masking)
- **Margins** -> `video-margin-ratio-top/bottom/left/right` (0.0000-0.2500, step 0.0005)
- **Aspect mode** -> `video-aspect-override` (`2.35`, `-1` native, `1.7778`)
- **Strip Black Bars Now** -> `script-binding autocrop/toggle_crop`
- **Reset Crop** -> sets `video-crop` to `""`
- **Subtitle margin lock** -> `sub-use-margins`
- Live SVG diagram showing panel, 2.35 frame guide, active picture, black bars, and masks

### Calibration tab
- **Scale** -> `scale`
- **Chroma scale** -> `cscale`
- **Anti-ringing** -> `scale-antiring`
- **Downscale** -> `dscale`
- **3D LUT** -> `lut` (path to `.cube`) + clear
- **Brightness/Contrast/Saturation/Gamma** -> mpv properties
- Built-in `lavfi://` test patterns:
  - 2.35:1 geometry/mask alignment grid
  - White/black clipping bars
  - HDR/PQ-style grayscale ramp (visual pattern)
  - 50% gray field
- **Stop Pattern / Resume** attempts `playlist-prev` (weak)

### Profiles tab
- Save/load/rename/delete profiles in `profiles.json`
- Auto-load rules by signal type (polled by backend)
- Configurable `mpv.conf` path
- **Save Current Settings to mpv.conf** (preserves unrelated lines/comments, creates `.bak-*` backup)
- Download/restore backup JSON

### Info tab
- Signal chain readout (codec, resolution/FPS, primaries/matrix/transfer, VO, hwdec, drops)
- Playback controls: play/pause, seek +/-30s, chapter prev/next
- Audio/subtitle track selectors (`aid` / `sid`)

## Auto-start WebUI at Windows login (optional)

### Option A: Startup folder (simple)

1. Press `Win + R`, type `shell:startup`, press Enter.
2. Create a shortcut to `start_webui.bat` in that folder.

The WebUI will start when you log in.

### Option B: Task Scheduler (more control)

Create a task that runs:

- Program: `cmd.exe`
- Arguments: `/c "%USERPROFILE%\Documents\Default Project\MPV webUI\start_webui.bat"`
- Trigger: At log on

You can also start mpv the same way (with your preferred script/launcher) so both are ready for HTPC use.

## Notes / troubleshooting

- **Disconnected**: make sure mpv was started with `input-ipc-server=\\.\pipe\mpvsocket` and that the pipe name matches the UI/config.
- **Firewall**: to open from a phone/tablet, allow inbound Python on port `8080` on your private network.
- **"Strip Black Bars" does nothing**: install `autocrop.lua` in `mpv\scripts` and confirm it provides `autocrop/toggle_crop`.
- **Some properties unavailable**: when no file is playing, mpv may report unknown properties; the UI handles this and will update once playback starts.
- **HDR peak readout is "—"**: not all files expose `video-params/sig-peak`/`max-luma`. The UI still controls tone mapping settings.

## Safety / scope

This project is intentionally small and local:

- No external dependencies
- No cloud services
- No build step
- Uses only stdlib Python and mpv IPC

It is designed for local HTPC control on a trusted LAN.
