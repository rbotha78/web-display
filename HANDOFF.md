# Copilot Session Handoff

Last updated: 2026-12-22.

## Start Here

Read `AGENTS.md` and `.github/copilot-instructions.md` for workflow, commands
and invariants, `docs/architecture.md` and `docs/implementation.md` for
architecture and conventions, then this current-status section and `PLAN.md`
for approved scope. `README.md` documents user-facing operation. Do not depend
on session-local todos or artifacts to resume work. Distinguish tests, live API
checks, physical-display observations and endurance acceptance; historical
findings below are not current vitals or deployment instructions.

## Current Iteration: Cohesive Management UI (2026-12-22)

- Pre-push checks: the full Python suite passed (499 tests), Python compile and
  shell syntax checks passed, and `cd ui && npm run typecheck && npm test &&
  npm run build` passed (16 files, 128 tests) under Node 22.22.1. Android
  unit tests, lint and APK build passed again using the ParallelGC command
  below. A request to repeat web checks under CI's Node 24 was denied; CI
  Node 24 results are not locally verified.
- Android follow-up: the settings category row now wraps instead of hiding
  Audio & music and other categories off-screen horizontally. Reload remains
  separate; selected categories expose selection semantics. The music editor
  remains under Audio & music → Background music.
- Android validation passed with `ANDROID_HOME=$HOME/Android/Sdk ./gradlew
  --no-daemon --max-workers=2 '-Dorg.gradle.jvmargs=-Xmx2g -XX:+UseParallelGC
  -Dfile.encoding=UTF-8' testDebugUnitTest lintDebug assembleDebug`. An initial
  run's JVM crashed in G1 GC; the retry passed. APK SHA-256
  `199206ccac8b4838a2df9f4afaf10a807582ae5dce0df04273b20f7464607df2`.
  The updated APK has not been installed or visually checked on a device.
- Re-deployed the unchanged device package to the Pi 2 and Pi 3 development
  targets without kiosk restart. All four core services were active, `/health`
  returned OK/version `0.5.32`, and each deployed device HTML hash matched the
  local build. The pushes cleared signed-update state. The Zero 2 W was not
  discovered by mDNS.
- Device web, PC and Android management use a more consistent restrained
  palette and hierarchy. Manager home cards show available music and carousel
  controls without expansion; connection details and maintenance actions remain
  under More actions. Trust and music-sync errors remain visible. Configuration
  overview status is immediately visible; Android moves pinned certificate and
  connection details behind Device details, uses a wrapping category menu,
  and removes duplicate navigation and generic discovery text.
- Shared settings retain existing draft guards, transport gating and recovery
  operations. Web management styles are scoped so scene rendering is unchanged.
  `tools/push-to-device.sh` invokes remote sudo with `-A`.
- Validation: `cd ui && npm run typecheck && npm test -- --maxWorkers=2 &&
  npm run build` passed (16 files, 128 tests; existing React act warnings).
  Both static bundles were rebuilt. `cd android && ANDROID_HOME=$HOME/Android/Sdk
  ./gradlew --no-daemon testDebugUnitTest lintDebug assembleDebug` passed;
  APK SHA-256 `35beb12e55e7b83f3c80adbe87a7d4de46954006e50d02572086a7598f8d283f`.
  Fixture-based web manager inspection at 1280px light and 390px dark showed
  no page-level horizontal overflow. This is not a complete accessibility,
  Android touch/theme, or physical display acceptance.
- On 2026-12-22, after the user's retry request, deployed the final device
  bundle with kiosk restart to Pi 2 and Pi 3. All four core services reported
  active, `/health` returned OK/version `0.5.32`, and the deployed HTML, JS
  and CSS hashes matched the local build on both. Development pushes cleared
  installed signed-update state. Zero 2 W was not discovered by mDNS and was
  not deployed. The PC bundle is local; the Android APK was not installed. No
  release was published.

## Current Release

**Branch:** `main` | **Release:** v0.5.32 | **CYD firmware:** 0.2.27

Release v0.5.31 pins the CYD PlatformIO Espressif platform and direct libraries
after the unpinned registry release of Espressif 32 9.0.0 broke the CYD release
build. The previous v0.5.30 release adds Plex smart-playlist play-count filters across the display,
PC manager and Android manager, keeps expanded settings sections full width,
exposes the PC manager's Plex and background-music settings independently, and
corrects unrated Plex matching to use its `-1` sentinel. Manual Plex skips also
give previously unrated tracks a one-star rating without overwriting existing
ratings. Live physical preview/create acceptance for the play-count filters
remains open.

The CYD build now requires `platformio/espressif32@8.0.0`,
`lovyan03/LovyanGFX@1.3.1` and `bblanchon/ArduinoJson@7.4.3`, avoiding the
Arduino 4.0 / Espressif 9.0.0 incompatibilities while preserving CYD 0.2.27.
Validation passed on 2026-12-01: both `cyd` and `cyd-dev` PlatformIO builds plus
the full 497-test Python suite.

### Recent Features

- **CYD companion** — captive-portal enrollment, touch controls, signed OTA
  with manifest verification, SHA-256 payload check, health-confirm rollback
- **Background music** — Plex stations/playlists/mixes, internet radio,
  weekday sources, smart-playlist builder with rating and play-count filters
  (including never-heard), bounded loudness normalization for music playback,
  music sync groups, automatic one-star skip rating
  (best-effort, never overwrites existing ratings)
- **PC manager settings** — separate Plex connection and background-music cards
  in device configuration, matching the independent Android settings sections
- **Carousel transport** — Pause/Resume/Next via manager, heartbeat-gated
- **Remote view** — display-shaped reconstruction with sleep state
- **Android manager** — native settings editors, compact home cards,
  interactive preview with guarded controls, plus persistent background music
  notification/Live Update transport actions
- **Bluetooth speakers** — pair/connect, live output switching, wired fallback
- **Weekly sleep** — per-day schedule with temporary wake override

## Current Iteration: Management UI Modernization (Implemented)

- The device admin, PC manager configuration and Android manager now group
  settings into Overview, Display & carousel, Audio & music, Integrations,
  Network and Maintenance. Web navigation is responsive; Android follows the
  system light/dark theme. Manager home shows an online count and surfaces
  certificate, key and firmware problems on collapsed device cards.
- Category changes and configuration exit guard unsaved drafts. Sections save
  individually; stay retains edits, and discard is explicit. Web drafts
  include Wi-Fi, Bluetooth, playlist builders and selected update files;
  Android retains Wi-Fi credentials on failed connection and keeps smart
  playlist edits in the settings session. In-flight saves preserve later
  Android edits and disable web fields while saving.
- On 2026-12-07, `cd ui && npm run typecheck && npm test && npm run build`
  passed using Node 22.22.1 (16 test files, 126 tests; React act warnings were
  emitted). Both web bundles were rebuilt. The full Python suite passed (499
  tests), as did `compileall` and shell syntax checks. `cd android && ANDROID_HOME=/home/flash/Android/Sdk
  ./gradlew --no-daemon testDebugUnitTest lintDebug assembleDebug` passed. The
  debug APK SHA-256 is
  `88cbaf41a1ad162fd01557c0ccab9f51e50fb4d563f17fb14d97aff5f0096fb9`.
- Deployed the device package with `tools/push-to-device.sh --restart-kiosk`
  to the confirmed development Pi 2, Pi 3 and Zero 2 W using pinned SSH.
  All four core services were active, `/health` reported OK and version
  `0.5.32`, and the deployed device HTML, JavaScript and CSS hashes matched
  the local build. Development pushes cleared installed signed-update state.
  The PC manager bundle is built locally; the Android APK was not installed.
  No release or published update was created.
- Responsive visual, keyboard, large-text and Android touch/theme acceptance,
  as well as physical scene and remote-preview checks, remain open. No Android
  device was attached for this iteration.
- Earlier Pi 3 music investigation restored reported playback by restarting
  the kiosk. Actual audible playback and the underlying stalled-relay cause
  remain unverified; no music settings were changed.

## Current Iteration: Repository Review Fixes (Implemented and Deployed)

**Status:** Implemented, locally validated, and deployed to all three
development displays. Physical Android/UI interaction acceptance remains open.

**Changes made:**
- `src/webdisplay/app.py`, `src/webdisplay/kiosk.py` — added
  `publish_target(reset_carousel=False)` for `PUT /api/config` and removed
  `audio_output`, `audio_volume` and `safe_area_percent` from the kiosk carousel
  `revision` check. Those settings are applied to the renderer every tick so
  live display-config updates no longer reset or unpause the active carousel;
  ensured `Application.install_update` always closes `process.stdout` on
  aborted/oversized uploads (eliminating the `ResourceWarning` fd leak).
- `android/` — added `RequestScope(background = true)` in `PinnedHttp` so
  `MainActivity.onStop()` / `PinnedHttp.pauseNetwork()` cancels and blocks only
  foreground UI traffic without disrupting `MusicNotificationService`; deferred
  the `POST_NOTIFICATIONS` prompt until at least one device is enrolled; moved
  `androidx.core:core` from `1.17.0-rc01` to stable `1.17.0`.
- `ui/src/manager/ManagerApp.tsx` — avoided mutating the `devices` React state
  array in place when sorting leaders first; rebuilt UI bundles
  (`manager-Bu6Pa44w.js`).
- `.github/copilot-instructions.md`, `docs/developer-guide.md`, `HANDOFF.md` —
  aligned Android JDK requirement (JDK 21) and current release header
  (`v0.5.32`).

**Validation and deployment:**
- `PYTHONPATH=src python3 -m unittest discover -s tests` passed on 2026-12-04:
  499 tests (`test_app.py` and `test_kiosk.py` include regression coverage for
  carousel preservation during live audio, output and safe-area updates).
- `python3 -m compileall -q src tests` and `bash -n` on build/deploy/install
  scripts passed.
- `cd ui && npm run typecheck && npm test && npm run build` passed (16 test
  files, 123 Vitest tests; rebuilt `manager-Bu6Pa44w.js`).
- `cd android && ./gradlew --no-daemon testDebugUnitTest lintDebug assembleDebug`
  passed; debug APK `android/app/build/outputs/apk/debug/web-display-manager.apk`
  SHA-256 `b78b3d81c94fba3242b61491ceb02ae48ab08faf9949de12fb223302de4a252b`.
- The 2026-12-04 review follow-up corrected safe-area update handling and
  corrected the normalization documentation from 60 to 93 seconds. It also
  restored foreground network admission after the background-scope unit test.
  Full Python, UI and Android validation passed again. This follow-up is not
  deployed: `avahi-browse` returned no displays and the stable mDNS hostnames
  did not resolve.
- Deployed with `tools/push-to-device.sh --restart-kiosk` to Pi 2
  (`192.168.0.249`), Pi 3 (`192.168.0.247`), and Zero 2 W (`192.168.0.246`). All
  four core services are active, `/health` reports OK/version `0.5.32`, and
  deployed `app.py` (`3bdc5dccc384bf996ad796d5225c23027da91d02977c1ad7a3bf5aac3bf6e7ed`),
  `kiosk.py` (`1ad5d33cea9a1f5409d087e04803e65e2a4f1b14dc30445231c218a7babb1212`),
  and `music_player.py` (`9f5f028ef75a23d8b6f556f83df214d622395219798a8bfdf84544b641f9e2ed`)
  SHA-256 hashes match the repository.

## Current Iteration: Android Battery Optimization & Persistent Music Notification (Implemented)

**Status:** Implemented and locally validated. No physical Android interaction
or battery/endurance acceptance has been performed.

**Notification-device review follow-up (2026-12-22):** The Android chooser
uses labeled selectable radio rows, applies a changed preference to cached
statuses immediately, and retains the current active fallback when the
configured display is inactive. The Android Gradle test/lint/APK command could
not run locally because the Android Gradle plugin was unavailable and
`dl.google.com` did not resolve; hosted Android CI must verify the changes.
No APK was deployed and TalkBack/device acceptance remains open.

**Changes made:**
- Added `MusicNotificationService`, a permission-gated Android foreground service
  that polls enrolled, certificate-pinned displays through the existing device
  transport and shows the selected player's title, artist, state and display name.
- Made the persistent music notification optional from the app's **More** menu
  (`Enable/Disable music notification`), stopping the service when disabled.
- Replaced fixed 5 s background polling with adaptive polling: 10 s while active
  with the screen on, 30 s active with the screen off, 45 s idle with the screen
  on, 120 s idle with the screen off, exponential backoff (30 s–5 min) when
  displays are unreachable, and paused when not on an eligible network (waking
  on screen-on or network/link-property changes). Notification updates are
  deduplicated so unchanged content is not re-posted, and notification commands
  refresh the target display immediately.
- Added `NetworkMatcher` and **More → Notification networks** so users can
  optionally restrict background polling to one or more saved Wi-Fi, Ethernet,
  or VPN network signatures (derived from `LinkProperties` subnet, gateway, DNS
  and domain without requiring location permissions). When no networks are
  saved, any Wi-Fi, Ethernet, or VPN connection is eligible.
- Cached pinned `SSLSocketFactory` instances per fingerprint in `PinnedHttp` to
  avoid rebuilding `SSLContext` on every poll, and relaxed home-screen
  `PlayerSession` polling from 2 s to 4 s.
- The notification prefers an active player, otherwise retains the remembered
  display when possible. It offers Play/Pause, Skip (Plex only), Like (for an
  unliked Plex track with a valid rating key) and Stop. Like is ordered before
  Stop so it remains in the limited expanded action row. Failed, untrusted or
  rejected connections remove stale controls.
- Android 16+ requests Live Update promotion only during active or paused
  playback, using a standard eligible notification style. Actual promotion
  depends on the user's Live Update setting and OEM support; earlier Android
  versions use `MediaStyle`. The notification has no volume slider; volume
  adjustment remains in the in-app player.
- Added Android 13+ notification permission handling, foreground/media-playback
  manifest declarations, startup after enrollment and focused selection/content/
  adaptive-polling unit coverage. The service stops when enrollment is empty,
  disabled in-app, or notification permission is revoked.
- `README.md` documents the Android background controls.

**Validation:** `cd android && ./gradlew --no-daemon testDebugUnitTest lintDebug
assembleDebug` passed on 2026-12-08. The debug APK is
`android/app/build/outputs/apk/debug/web-display-manager.apk` (SHA-256
`292f61585ec208c648f458ba2ac8499bb6053d7f23ef1d012c52ebb855de595b`).
Installation, notification permission and Live Update UX, Android vendor
background-service behavior, actual action visibility/promotion, and
long-running/battery acceptance remain open.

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

### Shared expanded-section layout

- Expanded device-configuration cards span the full settings grid on both the
  display administration screen and in the PC manager; collapsed cards retain
  the multi-column layout. The previous manager-only selector caused the
  display's own screen to expand only within its original column.
- UI typecheck, all 120 UI tests and both production builds passed. The shared
  correction was deployed with `--restart-kiosk` to Pi 2, Pi 3 and Zero 2 W;
  all four core services and `/health` are healthy, and each deployed
  `style-sWTGA42f.css` matches the local device and manager build hash
  `ce86e2db62fd8b8f277f212fd5f55a74ba9f28209804ddf51fa2c28a4b00103f`.

### Plex smart-playlist rating filters

- Smart playlists accept a rating criterion alongside decade, genre and mood:
  `unrated` or a minimum of one to five Plex user-rating stars. Rating-only
  playlists are valid.
- Smart playlists also accept a per-account track play count with
  below/at-most/exactly/at-least/above comparisons. At most zero selects
  never-heard tracks, encoded as Plex's `track.viewCount<<=0` filter.
- Play-count filtering is implemented in the backend, display/PC React builder,
  Android manager, and OpenAPI contract. Validation passed on 2026-12-01:
  497 Python tests, UI typecheck plus 121 Vitest tests and both Vite builds,
  Android unit tests/lint/APK build, and valid OpenAPI (122 existing Redocly
  warnings, zero errors).
- The backend translates `unrated` to Plex's `track.userRating=-1` sentinel and an N-star
  minimum to Plex's strict `track.userRating>>` operator on the `2N-1`
  half-point threshold.
- The React builder, PC manager package, Android manager and OpenAPI contract
  use the same rating values. Android and React tests cover unrated-only and
  minimum-rating payloads; Python tests cover validation and Plex query output.
- The initial live trial exposed that Plex does not match missing user ratings
  with numeric zero. The unrated query was corrected to Plex's smart-filter
  sentinel `track.userRating=-1`; the regression test and 497-test Python suite
  pass after the correction.
- Deployed with `--restart-kiosk` to Pi 2, Pi 3 and Zero 2 W. All four core
  services and `/health` are healthy. Deployed `plex.py` and
  `index-BPeabGDA.js` hashes match the repository. Restart a running local PC
  manager and install the newly built Android APK to load their rebuilt clients.
  Live play-count preview/create acceptance against the configured Plex server
  remains open; deployment did not create or modify a Plex playlist.

### Player volume controls

- The display's floating player and the PC manager's floating and inline
  players now include a 0-100% master volume slider in 5% steps. It controls
  carousel video as well as background music and is configured in Global
  display settings, not the background-music editor.
  Dragging only updates the local preview; releasing the pointer or completing a
  keyboard adjustment saves once after a 200 ms debounce. Cancelled gestures
  revert to the last server value, and failed saves report the error without
  claiming the volume changed.
- The save targets `PUT /api/config` so background-music settings are not
  rewritten, and is covered by the manager gateway integration test.
- Android's home-card, sync-group and remote-view players expose the same
  release-only 200 ms debounce and 5% steps. Volume commands send only
  `audio_volume` to the validated `PUT /api/config` display-settings payload.
- Full validation passed on 2026-12-02: UI typecheck, all 123 Vitest tests and
  both Vite builds; Android unit tests, lint and debug APK assembly. The player tests cover PC gateway writes,
  one debounced write after release, rollback/reporting after a rejected save,
  and the Android volume PUT payload.
- The rebuilt `index-C9_i2bro.js` and `style-Df1VfdPv.css` device assets were
  deployed to Pi 2, Pi 3 and Zero 2 W with `--restart-kiosk`. Administration,
  kiosk, network-supervisor and Bluetooth services are active and `/health`
  reports OK/version 0.5.31 on every target; deployed SHA-256 hashes match the
  repository. The matching manager JS is `manager-MwkyHTD6.js`, and the Android
  debug APK includes the native controls. Browser drag/touch and Android touch
  acceptance remain open.

### Display audio settings

- Global display settings own `audio_volume` and `audio_normalize`; existing
  `music.volume` files migrate to the canonical display volume and old music
  configuration writes remain compatible. The master volume is applied live to
  carousel mpv and background music, while normalization remains music-only.
- The persistent audio-only music mpv process conditionally applies
  `dynaudnorm=f=3000:g=31:p=0.9:m=1.25`, using a roughly 93-second analysis
  window and about 2 dB maximum gain to avoid the repeated fade/pump behavior
  reported with the shorter window. Carousel/video audio is unchanged.
- Unit coverage asserts that normalization is present in the music-player
  launch arguments. The full Python suite passed (497 tests), all three
  development displays were redeployed, core services and `/health` are healthy,
  and deployed `music_player.py` hashes match
  `5d5bd0f09d0c76d8aae6a252d5f37bd4129d708c3f37ae8cc8fc061b477f6597`.
  A generated two-second audio sample completed through the filter with mpv's
  null output on Pi 2. Subjective listening, Bluetooth and music-sync
  latency/quality acceptance remains open.
- Completed 2026-12-02. Validation passed: 498 Python tests, UI typecheck and
  all 123 Vitest tests, both Vite builds, and Android unit tests, lint and debug
  APK assembly. Deployed with `--restart-kiosk` to Pi 2 `192.168.0.249`, Pi 3
  `192.168.0.247` and Zero 2 W `192.168.0.246`. All four services are active and
  `/health` reports OK/version 0.5.31. Deployed `app.py`, `music_player.py`,
  `index-D3jyIxO6.js` and `style-Df1VfdPv.css` hashes match the repository.
  The rebuilt manager bundle is `manager-Isn-5AOh.js`; Android APK validation is
  complete, but browser/Android interaction, audible video/music level changes,
  normalization quality and music-sync endurance remain open.
- 2026-12-02 normalization follow-up: after audible reports of certain tracks
  repeatedly fading in/out, changed the optional filter from a 5-second window
  with 2x maximum gain to a 93-second window with 1.25x maximum gain. The full
  498-test Python suite passed, mpv processed a generated WAV through the filter
  on Pi 2, and all three development displays were redeployed and verified with
  matching `music_player.py` hash `9f5f028ef75a23d8b6f556f83df214d622395219798a8bfdf84544b641f9e2ed`.
  Listening acceptance for the affected tracks remains open.
- Release 0.5.32 contains the centralized display-audio settings and manager
  volume controls. Release metadata matches in `pyproject.toml` and
  `web-display-release`; the required full Python, UI and Android validation
  passed before publication.
- 2026-12-16 radio/music stall fix: Pi 2 and Pi 3 were both looping
  "Music playback interrupted (OSError: Audio playback stalled)" every
  ~60-90 s (kiosk watchdog: no `time-pos` progress for 30 s). Root cause:
  the 2026-12-04 normalization change (`dynaudnorm=f=3000:g=31`) decodes
  below real time on the 32-bit Pis — measured with ffmpeg/mpv on Pi 3:
  f=3000 ≈ 0.49x, f=1000 ≈ 0.50x, f=500 ≈ 0.94x, g=31 ≈ 0.93x at f=250,
  while `f=250:g=15:m=1.25` runs 1.78x — so the audio output starves, mpv's
  clock freezes at 0 and the watchdog restarts the player endlessly. The
  station streams and network paths were healthy (streams reachable from
  both Pis and the PC); the earlier offline WAV test passed because slow
  processing still completes. Reverted the analysis window to `f=250` while
  keeping the 1.25x gain cap: `MUSIC_NORMALIZATION_FILTER` is now
  `dynaudnorm=f=250:g=15:p=0.9:m=1.25` (the launch-argument unit test was
  updated; the full 499-test suite passed). Deployed with `--restart-kiosk`
  to Pi 2 `192.168.0.249`, Pi 3 `192.168.0.251` and Zero 2 W
  `192.168.0.246` (mDNS-resolved); deployed `music_player.py` hash
  `3b82ff4268a869914dc043bc60f6d63a8bc26f9a573ce048d556b232e973fe24`
  matches on Pi 2/Pi 3, no stall lines after the restarts, and live
  `time-pos` advances in real time on both. Whether the reduced-gain short
  window still avoids the reported fade/pump behavior needs listening
  acceptance; `f>=500` is not viable on these Pis.

## Current Development Deployment

All three targets received the latest iteration with pinned SSH and
`--restart-kiosk`:

| Target | Address | Notes |
|--------|---------|-------|
| Pi 2 | `192.168.0.249` | Development target |
| Pi 3 | `192.168.0.251` | Development target |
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
- **Smart-playlist ratings** — unrated-only and minimum-star criteria are
  implemented and deployed; live preview/create behavior against Plex remains
  to be accepted without changing user playback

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
