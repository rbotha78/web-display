# Raspberry Pi Web Display

A 32-bit Raspberry Pi OS appliance for Raspberry Pi 2 and Raspberry Pi 3 that turns
them into networked displays running Chromium in kiosk mode. Features include a
configurable scene carousel (web pages, dashboards, video, weather, train
departures, now-playing music), authenticated HTTPS administration, Wi-Fi
provisioning with captive-portal discovery, signed application updates, and
PC/Android display managers.

An optional ESP32-2432S028R companion display shows the active scene with touch
controls for carousel and music transport.

## Quick Start

### Build the Image

```sh
./build-image.sh                              # development build
WPA_COUNTRY=US ./build-image.sh               # set Wi-Fi regulatory country
VARIANT=release ./build-image.sh              # hardened release build
```

Output goes to `deploy/`.

### Flash and First Use

1. Write the `.img.gz` (development) or `.img.xz` (release) to an SD card
2. Insert in the Pi, attach HDMI and optionally Ethernet, power on
3. The fallback screen shows the DHCP administration address or a setup AP
4. Open `https://<address>:8443/`, verify the TLS certificate fingerprint
5. Enter the pairing code and set an administrator password

### Deploy to Development Devices

```sh
tools/push-to-device.sh webdebug@DEVICE_IP          # copy source, restart services
tools/push-to-device.sh --restart-kiosk webdebug@DEVICE_IP  # also restart kiosk
```

Locate devices with: `avahi-browse -rpt _web-display._tcp`

## Build, Test and Deploy

See [docs/developer-guide.md](docs/developer-guide.md) for full command reference.

### Python Tests

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 -m compileall -q src tests
```

### React UI

```sh
cd ui && npm ci && npm run typecheck && npm test && npm run build
(cd ui && npm run dev)   # hot reload
```

### ESP32 Companion

```sh
cd cyd && pio run -e cyd    # production build
```

### Android Manager

```sh
cd android && ./gradlew testDebugUnitTest lintDebug assembleDebug
```

## Administration

### Per-Device Admin Page

Open the display's HTTPS address to access:

- **Overview** — device and network status
- **Display & carousel** — display defaults, ordered scenes (web, dashboard,
  video, train, weather and now-playing music), and sleep schedule
- **Audio & music** — Bluetooth speaker and background music
- **Integrations** — Plex, National Rail and OpenWeather credentials
- **Network** — hostname and Wi-Fi
- **Maintenance** — updates and access keys
- **Global display audio** — master volume for carousel video and background
  music, plus optional gain-limited loudness normalization for music. The display and
  both managers expose release-to-save volume controls in 5% steps.
- **Background music** — Plex library radio, internet radio, a smart playlist
  builder with decade, genre, mood, rating and play-count filters (including
  never-heard tracks), plus artist/album mixes; manual skips give unrated Plex tracks one star
  without overwriting existing ratings
- **Remote view** — live reconstruction of the current scene

The device admin and both managers group settings into the same categories and
follow the system light or dark theme. Each section saves separately. When
switching categories or leaving with unsaved edits, stay to save them or
explicitly discard them; edits are not saved automatically. Browser reload or
closing a tab can only be guarded by the browser's own leave warning.

### PC Manager

```sh
PYTHONPATH=src python3 -m webdisplay_manager
```

Manages multiple displays from one page. Discovers devices via mDNS, enrolls
with TLS fingerprint pinning, and provides inline controls for music, carousel,
and remote view. Available music and carousel controls are shown on each online
display card; diagnostics and maintenance are under **More actions**. The device
configuration view exposes separate Plex connection
and background music settings, including Plex sources, internet radio and
weekly music schedules. Expanded settings sections use the full configuration
width on both the display's own screen and in the PC manager.

### Android Manager

Build and sideload the debug APK from `android/`. The native Jetpack Compose
manager provides enrolled-display management, configuration, remote view and
music/carousel controls on the home cards. Device settings show a concise status
overview; connection and certificate details remain available under **Device
details**. Settings categories wrap onto multiple rows; select **Audio & music**
to configure background music. On Android 13 and newer, it requests notification
permission. The persistent music notification can be toggled from the app's
**More** menu; when enabled, it follows the preferred active music player over
the same certificate-pinned manager connection used in the app. **More →
Notification device** selects a preferred display while its music is active;
otherwise the current active display is retained where possible. Automatic
follows the last displayed device. Changes use cached status immediately and
refresh it in the background. The service uses adaptive
polling (faster while active with the screen on, slower when idle, screen-off
or unreachable, and paused off Wi-Fi/Ethernet/VPN until an eligible network
returns). From **More → Notification networks**, you can optionally save one or
more allowed network signatures (such as your home Wi-Fi and home VPN) without
location permissions so background polling pauses automatically on other
networks.

The notification provides Play/Pause, Skip (Plex sources only), Like (for an
unliked Plex track) and Stop. On Android 16 and newer it requests Live Update
promotion only while music is active or paused; promotion remains subject to
the user's Android Live Update setting and OEM support. Earlier Android
versions use a persistent `MediaStyle` notification. A volume slider is not
provided in either notification form; volume remains available in the app.

## Architecture

See [docs/architecture.md](docs/architecture.md) for system architecture details.

Key components:
- **`src/webdisplay/`** — Python HTTPS service, scene rendering, kiosk supervisor
- **`src/webdisplay_manager/`** — PC-side device management server
- **`ui/`** — React UI (shared by device admin and PC manager)
- **`cyd/`** — ESP32 companion firmware (PlatformIO/LovyanGFX)
- **`android/`** — Android manager (Kotlin/Jetpack Compose)
- **`image/stage-web-display/`** — pi-gen customisation stages
- **`tools/`** — build, deployment and bundle utilities

## Documentation

| File | Purpose |
|------|---------|  
| [docs/architecture.md](docs/architecture.md) | System architecture |
| [docs/implementation.md](docs/implementation.md) | Implementation conventions |
| [docs/developer-guide.md](docs/developer-guide.md) | Build, test, deploy commands |
| [docs/release-process.md](docs/release-process.md) | Release procedure |
| [docs/api/openapi.yaml](docs/api/openapi.yaml) | Device API specification (OpenAPI 3.0) |
| `HANDOFF.md` | Current implementation status, hardware observations |
| `PLAN.md` | Approved scope and designs |
| `.github/copilot-instructions.md` | Detailed workflow and invariants |

## License

Copyright (C) 2026 Robert Botha. Licensed under the GNU General Public License,
version 3 or (at your option) any later version. See `LICENSE`. The firmware
image also contains Raspberry Pi OS, Debian and Chromium, which keep their own
licenses.
