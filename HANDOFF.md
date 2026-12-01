# Copilot Session Handoff

Last updated: 2026-12-01.

## Start Here

Read `AGENTS.md` and `.github/copilot-instructions.md` for workflow, commands
and invariants, `docs/architecture.md` and `docs/implementation.md` for
architecture and conventions, then this current-status section and `PLAN.md`
for approved scope. `README.md` documents user-facing operation. Do not depend
on session-local todos or artifacts to resume work. Distinguish tests, live API
checks, physical-display observations and endurance acceptance; historical
findings below are not current vitals or deployment instructions.

## Current Release

**Branch:** `main` | **Release:** v0.5.29 | **CYD firmware:** 0.2.27

Release v0.5.29 includes signed CYD OTA updates with runtime controls, NTP-based
time on the CYD, TLS handshake isolation to prevent listener blocking, matching
sleeping remote views in both managers, Android remote view improvements, CYD
enrollment/scene layout refinements, and the GroupPlayer Like button.
Validation passed: 497 Python tests plus successful `cyd` and `cyd-dev`
PlatformIO builds.

### Recent Features

- **CYD companion** — captive-portal enrollment, touch controls, signed OTA
  with manifest verification, SHA-256 payload check, health-confirm rollback
- **Background music** — Plex stations/playlists/mixes, internet radio,
  weekday sources, smart-playlist builder, music sync groups, automatic
  one-star skip rating (best-effort, never overwrites existing ratings)
- **PC manager settings** — separate Plex connection and background-music cards
  in device configuration, matching the independent Android settings sections
- **Carousel transport** — Pause/Resume/Next via manager, heartbeat-gated
- **Remote view** — display-shaped reconstruction with sleep state
- **Android manager** — native settings editors, compact home cards,
  interactive preview with guarded controls
- **Bluetooth speakers** — pair/connect, live output switching, wired fallback
- **Weekly sleep** — per-day schedule with temporary wake override

## Current Iteration: Skip-Rating (Implemented and Deployed)

**Status:** Backend implemented, documented, tested (497 Python tests), and
deployed to all three development displays. Physical acceptance remains open.

**Changes made:**
- `src/webdisplay/plex.py` — added `rate_track(rating_key, rating)` method; kept
  `like_track()` as a wrapper calling `rate_track(key, 10)`.
- `src/webdisplay/music.py` — added `import logging`, `LOG = logging.getLogger(__name__)`
  and `_rate_skip()` helper. Called from:
  - standalone/follower branch of `request_playback("skip")`, after radio/sleeping/
    track checks, before `self.skip_request` is set.
  - `_group_command("skip")` skip branch, after validation, before `self._advance()`.
- `tests/test_plex.py` — added `test_rate_track_sends_the_given_rating_and_sanitizes_plex_errors`
  and `test_skip_rates_unrated_song_once_and_keeps_existing_ratings`.
- `tests/test_music_sync.py` — added
  `test_leader_skip_rates_unrated_track_once_and_keeps_existing_ratings`.

**Behavior:**
- Manual skip from any UI triggers a best-effort 1-star Plex rating (`rating=2`).
- Skipped songs with an existing rating (e.g. Liked, `userRating > 0`) are **not
  overwritten** — no Plex write is attempted.
- In sync groups, only the leader performs the single Plex rating write.
- A failed rate request logs a warning but does not block or fail the skip.
- Live radio and queue-end auto-advance do not trigger ratings.

**Validation and deployment:**
- `README.md` documents one-star rating on manual skip without overwriting
  existing Plex ratings.
- Full Python suite passed on 2026-12-01: 497 tests.
- Deployed with `tools/push-to-device.sh --restart-kiosk` to Pi 2, Pi 3 and
  Zero 2 W. All four core services are active, `/health` is OK, and deployed
  `music.py`/`plex.py` hashes match the repository.

### PC manager Plex/music visibility fix

- Root cause: the 2026-11-28 UI composition change added a “Background music”
  heading but kept `MusicCard` inside the collapsed `PlexCard`; the manager did
  not expose background music as an independent configuration card.
- Fixed by rendering separate `Plex` and `Background music` cards. Plex
  configuration state is propagated to the music editor after load/save/clear.
- Added a manager integration regression assertion that both card summaries are
  available and background music controls open independently.
- UI typecheck, all 119 UI tests and both production builds passed. The new
  shared admin bundle was deployed to Pi 2, Pi 3 and Zero 2 W with
  `--restart-kiosk`; all four core services and `/health` are healthy, and the
  deployed `index-DrZ5l_s9.js` hash matches the repository build. Restart an
  already-running local PC manager to load its rebuilt package assets.

### PC manager expanded-section layout

- Expanded device-configuration cards now span the full manager settings grid;
  collapsed cards retain the multi-column layout.
- UI typecheck, all 119 UI tests and both production builds passed. Deployed
  with `--restart-kiosk` to Pi 2, Pi 3 and Zero 2 W; all four core services and
  `/health` are healthy, and deployed `style-BZ_0HfSs.css` matches the local
  build hash.

## Current Development Deployment

All three targets received the latest iteration with pinned SSH and
`--restart-kiosk`:

| Target | Address | Notes |
|--------|---------|-------|
| Pi 2 | `192.168.0.249` | Development target |
| Pi 3 | `192.168.0.247` | Development target |
| Zero 2 W | `192.168.0.246` | Development target |

Confirm addresses via mDNS before each deployment:
```sh
avahi-browse -rpt _web-display._tcp
```

Services are active, `/health` is OK, and deployed `app.py` hashes match the
repository. Private configuration, API keys and carousel playlists are preserved
across development pushes.

## Outstanding Work And Acceptance

### Completed, Acceptance Open

- **Skip-rating** — automatic one-star rating on manual skip (backend implemented
  and tested; deployed to all development displays; Plex visibility and
  persistence across restarts remain to be physically verified)

### Open

- **CYD physical acceptance** — weather/dashboard/music layout visual checks,
  touch button edge/corner/duplicate suppression, OTA repeated power-loss
  recovery, heap under repeated train payloads
- **Endurance** — long-duration TLS stall recurrence, Pi 2 dashboard
  acknowledgment, sync group audible accuracy, Pi 2 CPU cost, leader-loss
  behavior, skip-rating persistence across device restarts
- **Android phone** — portrait/landscape layout, weather glyph quality,
  control feedback, native settings interaction
- **Music audio** — physical listening on Bluetooth speakers, video-audio
  over Bluetooth, sustained endurance with background music enabled,
  skip-rating visibility in Plex

### Known Issues

- **Pi 3 TLS handshake stall** — isolated without service restart; a slow-lossy
  TLS client hangs the accept backlog. Fixed in `app.py` with bounded
  handshake threads. Long-duration recurrence acceptance remains open.
- **Pi 2 dashboard retries** — `verify-persistent-scenes` still open; dashboard
  acknowledgment retries are implemented but multi-cycle/endurance checks
  have not proven the recurrence fixed.
- **Pi 3 built-in AP** — WPA2 authentication fails with Android/iPhone clients.
  Use a compatible USB adapter; never substitute an open AP.

### Deferred

- A/B root images (Phase B)
- Image uploads, native manager playlist editing, general-purpose overlays,
  animated transitions

## Architecture Reference

See `docs/architecture.md` for full system architecture. Key files:

| Area | Files |
|------|-------|
| Device service | `src/webdisplay/app.py` |
| Carousel/playlist | `src/webdisplay/carousel.py`, `src/webdisplay/scene_player.py`, `src/webdisplay/browser.py` |
| Music | `src/webdisplay/plex.py`, `src/webdisplay/music.py`, `src/webdisplay/music_player.py` |
| Providers | `src/webdisplay/raildata.py`, `src/webdisplay/weather.py` |
| Network/Wi-Fi | `src/webdisplay/netmonitor.py`, `src/webdisplay/network.py`, `src/webdisplay/wifi_helper.py` |
| Updates | `src/webdisplay/updater.py`, `src/webdisplay/releases.py` |
| Remote view | `src/webdisplay/remote_view.py`, `src/webdisplay/sleep.py` |
| Manager | `src/webdisplay_manager/` |
| UI | `ui/` (device + manager) |
| CYD | `cyd/` |
| Android | `android/` |
| Image | `image/stage-web-display/` |

## API Specification

The device API is documented in `docs/api/openapi.yaml` (OpenAPI 3.0). Update
it whenever the API surface changes. Always validate with both tools:

```sh
npx @redocly/cli lint docs/api/openapi.yaml
npx @apidevtools/swagger-cli validate docs/api/openapi.yaml
```

## Quick Commands

See `docs/developer-guide.md` for full reference.

```sh
# Tests
PYTHONPATH=src python3 -m unittest discover -s tests -v
(cd ui && npm ci && npm run typecheck && npm test && npm run build)

# Build
./build-image.sh                          # development
VARIANT=release ./build-image.sh          # release
(cd cyd && pio run -e cyd)               # CYD firmware

# Deploy
tools/push-to-device.sh webdebug@DEVICE_IP
tools/push-to-device.sh --restart-kiosk webdebug@DEVICE_IP
```
