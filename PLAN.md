# Raspberry Pi Web Display

## Management UI Redesign (Approved 2026-12-22)

- Use a cohesive, restrained management style across device web, PC and Android;
  leave display scenes and the CYD interface unchanged.
- Show available music and carousel controls on manager home cards; keep
  diagnostics and maintenance secondary, but retain recovery actions and
  meaningful warnings. Simplify redundant explanatory text and settings chrome.
- Show useful status immediately in configuration, preserve per-section saves,
  draft guards and all existing security and playback-support checks.
- Android settings categories wrap onto visible rows rather than requiring an
  undisclosed horizontal swipe.
- Implementation and automated validation are complete. The final device bundle
  was deployed and verified on Pi 2 and Pi 3; Zero 2 W was not discovered.
  Physical Android and broader responsive/accessibility acceptance remain open;
  see `HANDOFF.md`.

## Management UI Modernization (Approved 2026-12-07)

- Group device, PC manager and Android settings into Overview, Display &
  carousel, Audio & music, Integrations, Network and Maintenance.
- Use responsive navigation and system light/dark themes, while keeping display
  scenes and reconstructed previews unchanged. Keep device controls and
  recovery actions available on manager home.
- Save sections individually. Guard category switches and configuration exit
  when drafts exist, with an explicit stay or discard choice; retain drafts
  across failed saves and refreshes.
- Implemented and automatically validated; the device UI is deployed to the
  three development displays. Responsive visual, accessibility and physical
  Android/display acceptance remain separate checks.

## ESP32-2432S028R Companion (Approved 2026-11-20)

- Implement a PlatformIO/LovyanGFX companion, not an ESP32 copy of the Linux
  renderer. The Pi retains Chromium, mpv, credentials, providers and playback.
- The first implementation provides captive-portal provisioning, SHA-256
  certificate pinning, bearer-key enrollment, dashboard/weather/train/music
  remote views and carousel/music touch controls.
- Release firmware is pinned HTTPS. A separate development-only `cyd-dev`
  environment permits explicitly selected HTTP.
- ESP32 UI, networking and enrollment remain under `cyd/`; Pi-side changes are
  limited to the sanitized remote-view contract.
- Landscape orientation is persisted in NVS and can be selected during
  provisioning or toggled 180 degrees with a short BOOT press. A five-second
  hold remains the destructive enrollment reset gesture.
- USB/serial remains the development flashing path. Native signed OTA is
  implemented with manifest-signature and SHA-256 verification, inactive-slot
  installation, remote-health confirmation and explicit previous-partition
  rollback. Signed swap and rollback were accepted on the development board;
  repeated power-loss/endurance rollback remains open.
- Automatic OTA remains opt-in. A 2-second BOOT hold toggles and persists it
  without clearing enrollment; a short press retains orientation control and a
  5-second hold retains factory reset.
- Physical touch, enrollment, reconnect and endurance acceptance remain open
  until checked on the attached board and a real Pi.
- Playback controls are enabled by default but can be disabled during
  enrollment. Control-free scenes expand into the 62-pixel lower control area.
  Weather icons use smooth layered vector-like primitives at runtime.

## Goal

Produce a bootable appliance image that displays a configurable web page on an
attached screen without a Linux login. Administration must be web authenticated.

## Confirmed Requirements

- Support Raspberry Pi 2 and Raspberry Pi 3 with a shared 32-bit image where practical.
- Prefer Ethernet with verified internet access over Wi-Fi.
- Support the Pi 2 Edimax EW-7811Un USB adapter, USB ID 7392:7811,
  Realtek RTL8188CUS, subject to on-device driver and access-point validation.
- Use the Pi 3 built-in Wi-Fi for wireless setup.
- When no usable internet connection exists and an AP-capable adapter is present,
  offer a temporary password-protected setup access point.
- Display the setup SSID, password and configuration address on the screen.
- Provide authenticated HTTPS administration and remote firmware updates.
- Develop in WSL; validate display and Wi-Fi behaviour on actual Raspberry Pis.

## Milestone 1: Approved

Deliver a flashable Raspberry Pi 2 prototype with HDMI kiosk display and
authenticated Ethernet administration. This milestone establishes the local
management path needed for subsequent Wi-Fi and update testing.

### Scope

- Reproducible image build based on a pinned, supported 32-bit Raspberry Pi OS.
- DHCP Ethernet connectivity; show the device's administration address on-screen.
- Automatic startup of a minimal graphical session and Chromium kiosk browser.
- Dedicated unprivileged kiosk account; no interactive Linux login required.
- Local fallback screen when no URL is configured or the target cannot load.
- HTTPS administration with an explicit self-signed certificate trust procedure.
- First-use pairing code displayed on-screen to establish an administrator password.
- Authenticated URL configuration, status and reboot controls.
- Secure password hashing, protected sessions, CSRF protection and login throttling.
- Persist configuration atomically and restart failed services through systemd.
- Include network diagnostics tools and applicable Wi-Fi drivers/firmware for
  later hardware validation; do not claim AP compatibility before testing.
- Disable SSH by default; exclude secrets from logs and diagnostics.

### Acceptance Checks

- Pi 2 cold-boots to the HDMI display without a keyboard or Linux login.
- Administrator onboarding works from another device on Ethernet.
- Unauthenticated page and API requests cannot read protected settings or mutate them.
- Authenticated URL changes affect the display and survive a reboot.
- Invalid URLs and unreachable pages yield a useful local fallback and recovery path.
- Browser and administration service crashes recover automatically.
- A representative target webpage renders acceptably on Pi 2; record memory use
  and results from an extended unattended run.
- Record the image version, OS, kernel, browser and tested hardware.

### Boundaries

Automatic Wi-Fi setup, remote image updates, A/B rollback, off-site administration
and full read-only-system hardening are not milestone 1 deliverables. The prototype
is not production-ready until the later security and recovery gates pass.

## Later Milestones

1. Wireless validation and recovery: verify client and WPA2 AP operation on the
   EW-7811Un and Pi 3; implement Ethernet preference, connectivity probes,
   outage grace periods and automatic recovery. Failed Wi-Fi connection tests
   must restore setup mode even when a single adapter requires mode switching.
2. Remote updates: authenticated signed-image upload, compatibility checks,
   configuration migrations, inactive-partition installation and boot rollback.
3. Appliance hardening: bounded writable storage, browser isolation, firewall,
   physical reset, power-loss recovery and reproducible release artifacts.
4. Release acceptance: both Pi models, prolonged operation, network flapping,
   full storage, interrupted updates, rollback and factory-reset testing.
5. iPhone/iPad manager: move the Android manager to Kotlin Multiplatform with
   Compose Multiplatform, sharing models, settings rules, music sync, remote view
   and screens. Platform code for iOS: Bonjour discovery (`NSBonjourServices`
   `_web-display._tcp`, local-network permission), certificate-fingerprint pinning
   via `URLSession` and Keychain key storage. Needs a Mac/Xcode, an Apple Developer
   account, TestFlight distribution and macOS CI runners; keep Android/PC parity.

## Milestone 3: Signed Remote Updates (Approved Design)

Decisions: app bundles first, full A/B images later; Ed25519 signing key held as a
GitHub Actions secret; updates delivered by admin-page upload and by pulling GitHub
Releases; failed updates roll back automatically.

### Phase A: signed app bundles

- A bundle (`.wdupdate`, a tar file) holds `manifest.json`, `manifest.sig` and a
  `payload/` tree (the `webdisplay` Python package including the built UI).
- The manifest lists `format`, `version`, `base_compat`, and the SHA-256 of every
  payload file. The signature is Ed25519 over the exact manifest bytes, verified with
  `openssl` against the public key baked into the image (`/etc/web-display/update-key.pub`).
- Installation is performed by a root helper that runs the frozen base-image
  copy of the updater, never the updated code: it copies the upload into root-owned
  staging, verifies signature, hashes, tar safety, size limits, `base_compat` and
  anti-downgrade, unpacks to `/var/lib/web-display-app/versions/<version>` and atomically
  switches the `current` symlink. Services load the package via
  `PYTHONPATH=/var/lib/web-display-app/current`; no symlink means the factory copy.
- Anti-downgrade: a bundle must be newer than the running version and than the
  persisted version floor. Versions that failed health checks are recorded and not retried.
- Rollback: an install writes `pending.json`. A boot guard counts boot attempts and
  reverts to the previous version after repeated failures. A health confirmation
  service waits for the admin service, kiosk and network supervisor, then confirms;
  on failure it reverts and restarts the services.
- Delivery: upload through the admin page, or check/install from the latest GitHub
  Release. Both use the same verifier, so TLS trust is not relied upon.
- Not updatable by bundles (require an image): the updater, root helpers, systemd
  units, sudoers, the public key and the base OS. `base_compat` gates incompatibility.
- Release CI signs bundles with the `UPDATE_SIGNING_KEY` secret (protected by a
  required-reviewer environment) and attaches them to the release. Keep an offline
  backup of the key; rotation needs a new image carrying the new public key.

### Phase B: A/B root images (not started)

Needs a boot-selection design that works on Pi 2/3 (no `tryboot`), shared boot-file
power-loss protection, a persistent data partition and streamed image writes.

## Milestone 4: Central Device Management (Approved Design)

Decisions: a Python service on the user's PC serves a React UI on localhost; devices are
found by mDNS and by manual add; each PC authenticates with its own API key enrolled
once per device; v1 covers status, display URL, updates and reboot.

- **Device API keys:** an admin session (password login) can mint a named key
  (`POST /api/keys`, returned once; only a SHA-256 hash is stored in `config.json`),
  list keys and revoke them. A key is sent as `Authorization: Bearer wdk_...` and
  grants the same API as a session, except it cannot mint, list or revoke keys.
  Failed key attempts are throttled like logins. At most 10 keys per device.
- **Enrolment:** the manager logs in with the admin password once, mints a key, then
  discards the password. The device's TLS certificate fingerprint is shown for the user
  to compare with the device screen before it is trusted, then pinned.
- **Trust on the PC:** keys and pinned fingerprints are kept in a 0600 file in the user's
  config directory (keys must persist to be useful; passwords are never stored).
- **Discovery:** devices advertise `_web-display._tcp` on port 8443 via avahi. The
  manager lists them and also accepts manual hostnames/IPs.
- **Manager service:** `python3 -m webdisplay_manager` binds to 127.0.0.1 only, with a
  per-run token in the URL it opens, Host/Origin checks and a CSRF header on writes. It
  connects to devices with a pinned-fingerprint TLS check, not CA validation.
- **Functions (v1):** list with status, version and online/Wi-Fi state; change display
  URL; check and install updates on one or all devices; reboot.

## Carousel and Widget Scenes (Agreed Direction, 2026-10-17)

Start with a simple carousel of scenes, not persistent overlays. This is a
record of the agreed direction. Slice 1 covers the device editor,
web/dashboard scenes and direct mpv streams. It was accepted on 2026-10-19
after overnight endurance checks and physical screen power-cycle recovery
confirmation. Subsequent implemented scope includes private Plex playback,
retained renderers, train/weather scenes, background music, sleep and manager
remote views. Persistent-renderer endurance acceptance remains open. Image
uploads remain deferred. Native manager configuration was subsequently approved.
The dated status below and
`HANDOFF.md` supersede historical implementation-stage wording in this design.

### Initial Scope

- An ordered playlist of web-page, image, video and widget-dashboard scenes.
- Widgets occupy their own scene; they do not overlay websites or video.
  Start with clock/date and text-notice widgets in a few fixed layouts, not a
  drag-and-drop editor.
- React provides the lightweight dashboard/scene UI. Chromium renders web
  content; native mpv handles video under accelerated X.
- Support both controlled websites and remote websites through direct Chromium
  navigation, rather than requiring iframe embedding. Return to a local React
  page for dashboard scenes.
- Preserve the existing single configured-page workflow and the device's
  setup/recovery behaviour while introducing the carousel.

### Agreed First-Version Behaviour

- Timing is configurable per slide. Page, image and dashboard scenes default
  to one minute.
- Streamed videos play to completion, subject to an optional cutoff that defaults
  to five minutes: advance at the end of the video or the cutoff, whichever comes
  first. Disabling the cutoff allows full-duration playback; an endless live
  stream without a cutoff will not advance automatically.
- Keep bounded startup/failure timeouts separate from slide playback durations.
- Hard cuts between scenes, one active video at a time, and bounded browser
  and media resources rather than preloading every scene.
- Skip failed content with a retry cooldown rather than blocking the playlist.
  When no scene is usable, show a local recovery screen without rapidly cycling.
  Keep website failure distinct from internet failure and preserve the existing
  outage behaviour in single-page mode.
- Add playlist editing to device administration first, including adding,
  reordering and configuring scenes; expose the same operations through the
  manager afterward.
- Use an explicit **Save and apply** action with atomic persistence, rather than
  publishing partially edited playlists.
- After a restart, start at the first enabled scene. Retain the saved playlist
  and credentials.
- General-purpose overlays and animated transitions remain deferred. Later
  approved scope adds a native floating now-playing card and weekly sleep;
  neither is a general overlay editor or per-scene scheduling system.

### Uploaded Images

- Allow local uploads, limited to 10 MB per file and at most 10 stored files per
  display.
- Accept only image formats Chromium can display directly without conversion.
  Video uploads and all other file types are out of scope; videos must always
  be streamed.
- Enforce both limits in the device service, not only in the administration UI.
- When a successful upload would exceed 10 files, automatically remove the
  oldest uploaded file and identify the removal in a message in the upload
  dialog. Invalid or failed uploads must not evict an existing file.
- Removing an uploaded image, including automatic eviction, also removes all
  playlist entries referencing it. Keep image removal and playlist changes
  consistent so no dangling references remain.
- Remote image URLs are not yet included in this upload decision.

### Video and Plex

- Use mpv GPU output with V4L2 hardware decoding where supported. Pi 2 tests
  favour 720p H.264 as an initial target: no output drops in the measured mpv
  sample, versus stutter in screen-filling Chromium. This is not a guarantee
  for other sources/codecs; 1080p remains experimental. See `HANDOFF.md`.
- Include mpv in the base image for this feature. An application bundle alone
  cannot install the player or other required system components.
- Keep Plex credentials private in the local service, out of scene JavaScript,
  playback URLs exposed to remote pages, logs and diagnostics. The initial
  implementation uses a loopback media proxy and token headers.
- Generate a unique `X-Plex-Client-Identifier` once per display and persist it
  across restarts and application updates. Never bake a shared UUID into the
  image or regenerate it for each playback.
- Reuse that client identifier on all Plex requests from the display,
  independently of Chromium/mpv. Send `X-Plex-Device-Name` as a friendly display
  name, `X-Plex-Product` as `Web Display`, and `X-Plex-Version` as the app version.
  Renaming the display must not replace its client identifier.
- Use a separate new `session` identifier for each playback/transcode session
  and stop the transcode when the scene ends.
- The test harness incorrectly used changing client identifiers, consistent
  with repeated new-device notifications. Verify repeated playback, restart
  and update retain the same Plex device identity before declaring this fixed.
- Start with private Plex server/token configuration and a media picker rather
  than requiring manually entered internal media IDs.
- Default video to muted, with an optional per-scene audio setting. Audio output
  needs separate hardware validation before claiming support.

### Remaining Details

- Validate the initial timing ranges and timer start points on hardware (see README.md).
- Validate Plex transcoding/session cleanup on both Pi models; validate audio separately.

### Implementation Gates

- Prove reliable scene switching and native video layering under X without a
  desktop window manager; restore the browser after completion or player failure.
- Verify actual screen-filling geometry and obtain physical-display confirmation,
  not just frame counters or screenshots.
- Test playlist looping, unavailable content, player/browser crashes, restart
  persistence and setup/offline recovery on both Pi models.
- Run extended loops and measure memory, temperature and dropped frames before
  treating the carousel as suitable for unattended use.

## Subsequent Approved Scope (Implemented, 2026-11-12)

- Live National Rail scenes with station/destination/calling-station CRS
  settings, earlier and upcoming calling-point filtering, configurable refresh,
  station/service notices and honest stale/error/unknown-time presentation.
  Service Details are limited to the next live service. The previous departure
  uses a bounded board look-back and captured actual observations, not historical
  polling. Its section is optional (default on); hiding it gives its space to
  upcoming services. Long routes scroll while selected/last-seen stations remain
  visible; the footer clock is prominent and separate from weather.
- OpenWeather scenes, dashboard widgets and compact train-board weather.
  Provider keys remain private; automated checks and live current-weather checks
  do not replace forecast/visual/endurance acceptance.
- Carousel/global administration screens defaulting to Global settings, with
  retained drafts, black display backgrounds, an overscan-safe countdown and
  retained Chromium/video renderers.
- Weekly local-time sleep stops music and skips videos without turning off the
  display; bounded temporary wake overrides are supported.
- Background Plex library radio, regular/smart audio playlists and custom
  artist/album shuffle mixes (up to 20 selections), with output selection,
  video-audio pause/resume, queue renewal, automatic recovery and a floating
  now-playing notification with animated playback equalizer bars in place of its
  text label. Mixes do not implement Plexamp sonic recommendations
  or import app-local mixes; saved mixes must be exposed by Plex.
- Create dynamic audio smart playlists in Plex using match-all album-decade,
  track-genre, track-mood, user-rating and per-account play-count filters, with
  server-provided metadata choices and a match preview. Rating supports unrated
  tracks (Plex's `-1` sentinel) or a minimum of one to five stars; play count
  supports below/at-most/exactly/at-least/above comparisons, including zero for
  never-heard tracks. New playlists use random ordering and do not change display
  playback; rule editing/deletion stays in Plex.
- Display configuration owns a 0-100% master volume for carousel video and
  background music, plus a music-only loudness-normalization toggle. Floating
  and inline player controls expose the master volume in 5% steps; they save
  through display configuration only after release and preserve music settings.
  Background-music mpv applies slow-window normalization with tightly limited
  gain only when enabled, avoiding rapid volume pumping while giving Plex tracks
  and live radio a steadier output level.
  A Like heart sets the identified current song's Plex rating to five stars,
  feeding existing rating-based smart playlists without creating another.
  Manual pause survives video handovers; stop disables saved music while
  retaining source/volume, and play starts a fresh queue for that source.
- PC and Android managers with sanitized reconstructed remote views and native
  editable Global settings/Carousel views, without embedding device web pages.
  The Android remote view is a practical display-shaped scene reconstruction
  with local weather glyphs, a compact CYD-like visual hierarchy and guarded
  carousel/music controls; active non-video scenes remain visible during display
  sleep, matching the CYD, while controls stay unavailable. Detailed
  train/forecast/URL metadata remains below it.
  Settings use enrolled, fingerprint-pinned connections and retain manager-key
  permissions. Drafts remain local until explicit save/apply; opening an external
  administration page remains an optional fallback. The Android manager runs a
  permission-gated foreground music notification with Play/Pause, Skip, Like
  and Stop controls over the same pinned transport while the app is in the
  background. Android 16+ requests Live Update promotion for active or paused
  playback, subject to user/OEM support; older versions use `MediaStyle`.
  Notification volume controls are not in scope; volume remains in the app.
- Both manager home screens now focus on display identity, music playback status
  and inline music/carousel controls. Configuration and maintenance are secondary.
  Carousel pause/resume also controls native video, and Next preserves pause;
  transport is transient, independent of persisted playlist configuration.

These features are implemented, not an instruction to reimplement them. The
latest train-layout refinements and playlist/custom-mix support are newer than
v0.5.17. See `HANDOFF.md` for exact release/deployment and acceptance boundaries.

## Architecture Direction

- NetworkManager owns both client and access-point networking.
- A local configuration service uses a narrowly privileged helper for system changes.
- Browser content never receives administrator credentials or system privileges.
- Distinguish internet failure from failure of the configured website.
- Verify internet connectivity over the selected interface using multiple endpoints;
  cable presence or Wi-Fi association alone is insufficient.
- A/B boot-health checks measure local boot and service health, not internet availability.
- Persistent state must accommodate configuration, certificates and an explicit
  browser-cookie policy without allowing unbounded caches or logs.
- Keep administration local by default; off-site access requires a separately
  selected VPN or secure tunnel, not a directly exposed administration port.

## Implementation Gates

- Verify the chosen OS provides a working graphical stack and Chromium on Pi 2
  before committing to the image architecture.
- Verify WSL image-building prerequisites, including any required container,
  filesystem mounting and ARM emulation support.
- Validate the Edimax adapter on the Pi after flashing; WSL cannot establish its
  Raspberry Pi driver or access-point capabilities.
- Specify setup credential rotation and reconnection behaviour before AP implementation.
- Specify boot selection, retry counters and shared boot-file protection before
  promising power-loss-safe A/B updates.
- Choose update signing-key custody and physical recovery behaviour before release (custody decided in milestone 3).

## Current Status (2026-11-09)

Milestone 1 is implemented and validated on Raspberry Pi 2. Milestone 2's network
features are implemented; Pi 2 WPA2 client/AP operation, Ethernet preference and
outage recovery were validated. Two longer-term Wi-Fi reliability investigations
remain open: Pi 2 scan/dropout recurrence and Pi 3 client reliability. With Wi-Fi
power saving off both links looked much more stable on 2026-10-12; Pi 2 still
roams between two similar access points, and a dedicated Wi-Fi network is the
fallback if that becomes a problem. Pi 3
built-in Wi-Fi works as a client, but its WPA2 setup AP does not authenticate
tested Android or iPhone clients. A compatible USB Edimax EW-7811Un was validated
as an AP-capable adapter on Pi 3; do not use an open AP as a workaround.

Milestone 3 Phase A (signed application bundles) is implemented. Hardware checks
of valid installation, invalid signature, tampering, rollback and anti-retry are
recorded on Pi 2 and Pi 3. Manager-driven release updates to 0.5.7 and 0.5.8 were
also tested on both devices. Phase B (A/B root images) remains deferred.
Milestone 4 (central device management) is implemented and hardware-tested,
including discovery/enrolment, multi-address reporting, management actions and
device-side API-key revocation. The latest published application/manager release
is **v0.5.22** (default-gateway setup-AP check, Pi 3 built-in radio driver
recovery; v0.5.21 added the Now playing scene, manager group players and pause-free
sync drift correction); verify its asset-building workflows before assuming completion.
It includes native manager configuration, Plex liking, weekday music sources and
leader-coordinated music sync groups.
Bluetooth speaker output (all audio, wired fallback, delay compensation) and
CI/release test stability fixes are included in v0.5.20. Bluetooth needs a new
base image. Pi 3 music, wired fallback, reconnection and delay were validated
with a JBL Flip 4; video audio and a Pi 2 USB Bluetooth adapter remain untested.
The next image build presets Wi-Fi country GB (overridable with `WPA_COUNTRY`
or the manual workflow's `wifi_country` input), avoiding the fresh-image country
block. This does not enable automatic AP mode or supply network credentials.
Original Pi Zero W support is excluded because the current Chromium renderer
does not support ARMv6; a separate reduced-feature platform is not approved.

Production hardening, full release acceptance and the two Wi-Fi reliability
investigations remain outstanding. Persistent-renderer/dashboard acknowledgment,
provider-scene endurance, physical audio and admin suspend/resume acceptance also
remain open; see `HANDOFF.md` for evidence rather than treating the implemented
feature list as hardware sign-off. App bundles do not update base-image files or
the operating system; changes to those require a development push or new image.

## Skip-Rating (Implemented, 2026-11-27)

Decisions:
- Manual skip from any UI triggers a best-effort one-star rating (`rating=2` in Plex).
- Skipped songs with an existing rating are **not overwritten** — no Plex write is
  attempted when `userRating > 0`.
- In sync groups, only the leader performs the single Plex rating write per skip.
- A failed rate request logs a warning but does not block or fail the skip.
- Live radio and queue-end auto-advance do not trigger ratings.

Implementation:
- `src/webdisplay/plex.py` — added `rate_track(rating_key, rating)` method; kept
  `like_track()` as a wrapper calling `rate_track(key, 10)` so existing Like behavior
  and tests remain unchanged.
- `src/webdisplay/music.py` — added `import logging`, `LOG = logging.getLogger(__name__)`
  and `_rate_skip()` helper that reads `self.track.get("userRating", "0")`, skips
  silently if the value is non-zero, then calls `self.client.rate_track(key, 2)`
  best-effort. Called from:
  - standalone/follower branch of `request_playback("skip")`, after radio/sleeping/
    track checks and before `self.skip_request` is set.
  - `_group_command("skip")` skip branch, after validation and before
    `try: self._advance()`.
- `tests/test_plex.py` — added `test_rate_track_sends_the_given_rating_and_sanitizes_plex_errors`
  and `test_skip_rates_unrated_song_once_and_keeps_existing_ratings`.
- `tests/test_music_sync.py` — added
  `test_leader_skip_rates_unrated_track_once_and_keeps_existing_ratings`.

Validation: 497 Python tests passed on 2026-12-01. README is updated, and the
iteration is deployed to Pi 2, Pi 3 and Zero 2 W with matching source hashes and
healthy services. Physical Plex visibility and restart-persistence acceptance
remain open.