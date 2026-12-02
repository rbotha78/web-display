from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http import HTTPStatus
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from .app import atomic_write, static_file
from .carousel import (
    DEFAULT_PLEX_BITRATE_KBPS, RETRY_COOLDOWN, PlaybackState, Scene,
    validate_plex_bitrate, validate_url,
)
from .hls import MAX_VIDEO_BITRATE, resolve_video_url
from .browser import BrowserError, PersistentBrowser, Tab
from .scene_windows import SceneWindows
from .display import DEFAULT_SAFE_AREA_PERCENT
from .audio import DEFAULT_AUDIO_OUTPUT, DEFAULT_AUDIO_VOLUME, audio_outputs, mpv_audio_options
from .bluetooth import is_bluetooth_output
from .raildata import board_matches

LOG = logging.getLogger(__name__)
STALL_TIMEOUT = 30
PAGE_KINDS = ("dashboard", "train", "weather", "music")


class RendererStopError(OSError):
    pass


def reachable(url: str) -> bool:
    if not url:
        return False
    request = urllib.request.Request(url, headers={"User-Agent": "WebDisplay/1"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return response.status < 500
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, HTTPException):
        return False


def stop_process(process: subprocess.Popen[bytes] | None) -> None:
    if process is None:
        return
    # Each renderer has its own session, including Chromium's child processes.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        # A task stuck in kernel I/O can remain alive even after SIGKILL.
        raise RendererStopError("Renderer has not exited after SIGKILL") from None


class SceneServer:
    """Read-only loopback UI. No config, administrator sessions or secrets are served."""

    def __init__(
        self, train_data_path: Path = Path("/run/web-display/train-board.json"),
        weather_data_path: Path = Path("/run/web-display/weather.json"),
        music_status: Callable[[], dict] | None = None,
        music_art: Callable[[], tuple[bytes, str] | None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._payload: dict[str, object] = {"kind": "recovery"}
        self.safe_area_percent = DEFAULT_SAFE_AREA_PERCENT
        self.train_data_path = train_data_path
        self.weather_data_path = weather_data_path
        self.music_status = music_status or (lambda: {})
        self.music_art = music_art or (lambda: None)
        self.ready = threading.Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: object) -> None:
                pass

            def do_GET(self) -> None:
                if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                    self.send_error(HTTPStatus.FORBIDDEN)
                    return
                path = urlsplit(self.path)
                if path.path == "/api/scene":
                    with owner._lock:
                        body = json.dumps(owner._payload).encode()
                    content_type = "application/json"
                elif path.path == "/api/weather" and not path.query:
                    try:
                        weather = json.loads(owner.weather_data_path.read_text(encoding="utf-8"))
                    except FileNotFoundError:
                        weather = {"error": "Waiting for weather information", "stale": False}
                    except (OSError, json.JSONDecodeError):
                        LOG.exception("Could not read cached weather")
                        self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)
                        return
                    if not isinstance(weather, dict):
                        self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)
                        return
                    body = json.dumps(weather).encode()
                    content_type = "application/json"
                elif path.path == "/api/music" and not path.query:
                    body = json.dumps(owner.now_playing()).encode()
                    content_type = "application/json"
                elif path.path == "/api/music/art" and re.fullmatch(r"(v=[0-9a-f]{16})?", path.query):
                    try:
                        art = owner.music_art()
                    except (OSError, ValueError):
                        LOG.exception("Could not load album art")
                        art = None
                    if art is None:
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return
                    body, content_type = art
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                elif path.path == "/api/train":
                    query = parse_qs(path.query, keep_blank_values=True)
                    scene_ids = query.get("scene_id", [])
                    if set(query) != {"scene_id"} or len(scene_ids) != 1 or not re.fullmatch(
                        r"[A-Za-z0-9_-]{1,64}", scene_ids[0]
                    ):
                        self.send_error(HTTPStatus.BAD_REQUEST)
                        return
                    try:
                        boards = json.loads(owner.train_data_path.read_text(encoding="utf-8"))
                    except FileNotFoundError:
                        boards = {}
                    except (OSError, json.JSONDecodeError):
                        LOG.exception("Could not read cached National Rail data")
                        self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)
                        return
                    if not isinstance(boards, dict):
                        self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)
                        return
                    board = boards.get(scene_ids[0], {
                        "stale": False, "error": "Waiting for departure information",
                    })
                    with owner._lock:
                        active = dict(owner._payload)
                    if active.get("scene_id") == scene_ids[0] and not board_matches(
                        board, active.get("station_crs", ""), active.get("destination_crs", ""),
                        active.get("filter_station_crs", ""),
                    ):
                        board = {"stale": False, "error": "Waiting for departure information"}
                    body = json.dumps(board).encode()
                    content_type = "application/json"
                elif path.path == "/api/scene/ready":
                    with owner._lock:
                        if path.query != f"revision={owner._payload.get('revision')}":
                            self.send_error(HTTPStatus.CONFLICT)
                            return
                        owner.ready.set()
                    body, content_type = b"{}", "application/json"
                else:
                    asset = static_file("/" if path.path == "/scene" else path.path)
                    if asset is None:
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return
                    body, content_type = asset
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
                )
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}/scene"

    def now_playing(self) -> dict[str, object]:
        """Display-safe track details; the relay's capability URL never reaches the page."""
        try:
            status = self.music_status()
        except (OSError, ValueError):
            LOG.exception("Could not read music status")
            status = {}
        art_url = status.get("art_url", "")
        result: dict[str, object] = {
            key: str(status.get(key, ""))[:200] for key in ("state", "title", "artist", "album", "next_title", "next_artist")
        }
        result["state"] = result["state"] or "disabled"
        result["art"] = hashlib.sha256(art_url.encode()).hexdigest()[:16] if art_url else ""
        return result

    def show(self, scene: Scene | None) -> None:
        with self._lock:
            self.ready.clear()
            self._payload = {
                "kind": scene["kind"] if scene else "recovery",
                "revision": secrets.token_hex(16),
                "layout": scene["layout"] if scene else "notice",
                "text": scene["text"] if scene else "",
                "scene_id": scene["id"] if scene and scene["kind"] == "train" else "",
                "title": scene["title"] if scene else "",
                "station_crs": scene["station_crs"] if scene and scene["kind"] == "train" else "",
                "destination_crs": scene.get("destination_crs", "") if scene and scene["kind"] == "train" else "",
                "filter_station_crs": scene.get("filter_station_crs", "") if scene and scene["kind"] == "train" else "",
                "show_previous_departure": scene.get("show_previous_departure", True) if scene else False,
                "show_weather": scene.get("show_weather", False) if scene else False,
                "safe_area_percent": self.safe_area_percent,
            }

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class SceneRenderer:
    def __init__(
        self,
        launch_browser: Callable[[str, tuple[int, int]], subprocess.Popen[bytes]],
        runtime: Path,
        mpv: str = "/usr/bin/mpv",
        music_pause: Callable[[bool], None] | None = None,
        music_status: Callable[[], dict] | None = None,
        music_art: Callable[[], tuple[bytes, str] | None] | None = None,
    ):
        self.runtime = runtime
        self.mpv = mpv
        self.audio_output = DEFAULT_AUDIO_OUTPUT
        self.audio_volume = DEFAULT_AUDIO_VOLUME
        self.music_pause = music_pause or (lambda _: None)
        self.server = SceneServer(music_status=music_status, music_art=music_art)
        self.browser = PersistentBrowser(launch_browser, self.server.url)
        self.windows = SceneWindows()
        self.pending_tab: Tab | None = None
        self.active_scene: Scene | None = None
        self.activated = False
        self.preparation_failed = False
        self.resolve_process: subprocess.Popen[bytes] | None = None
        self.process: subprocess.Popen[bytes] | None = None
        self.scene: Scene | None = None
        self.recovering = False
        self.ipc: socket.socket | None = None
        self.ipc_path = runtime / "mpv.sock"
        self.buffer = b""
        self.video_state: PlaybackState = "starting"
        self.video_end: PlaybackState | None = None
        self.loading_video = False
        self.position: float | None = None
        self.last_progress = 0.0
        self.request_id = 0
        self.recovery_retry_at = 0.0
        self.error = ""
        self.failures: dict[str, dict[str, object]] = {}
        self.browser_failed = False
        self.renderer_retry_at = 0.0
        self.browser_check_at = 0.0
        self.countdown_failed = False
        self.paused = False
        self.publish_status()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self.last_progress = time.monotonic()
        if self.active_scene and self.active_scene["kind"] == "video" and self.ipc is not None:
            try:
                self._command(["set_property", "pause", paused])
            except (OSError, ValueError):
                LOG.exception("Could not change video pause state")
                self.error = "Could not change video pause state."
                self.video_end = "failed"
        self.publish_status()

    def failure(self, reason: str | None = None) -> None:
        if self.scene is None:
            return
        message = reason or self.error or "Renderer failed before playback completed."
        if reason and self.error and self.error not in reason:
            message = f"{reason} {self.error}"
        self.failures[self.scene["id"]] = {"message": message, "time": int(time.time())}
        while len(self.failures) > 30:
            del self.failures[next(iter(self.failures))]
        LOG.warning("Scene %s: %s", self.scene["id"], message)
        self.publish_status()

    def countdown(self, progress: float | None) -> None:
        if self.countdown_failed:
            return
        try:
            if progress is None:
                self.windows.hide_countdown()
            else:
                self.windows.show_countdown(progress)
        except OSError:
            LOG.exception("Could not display carousel countdown")
            self.countdown_failed = True

    def set_audio_output(self, output: str) -> None:
        if output == self.audio_output:
            return
        self.audio_output = output
        if self.ipc is not None and self.process is not None and self.process.poll() is None:
            try:
                self._command(["set_property", "audio-device", output])
            except (OSError, ValueError):
                LOG.warning("Could not switch video audio output")

    def set_audio_volume(self, volume: int) -> None:
        if volume == self.audio_volume:
            return
        self.audio_volume = volume
        if self.ipc is not None and self.process is not None and self.process.poll() is None:
            try:
                self._command(["set_property", "volume", volume])
            except (OSError, ValueError):
                LOG.warning("Could not change video volume")

    def set_safe_area(self, percent: int) -> None:
        self.server.safe_area_percent = percent
        self.windows.safe_area_percent = percent

    def publish_status(self) -> None:
        atomic_write(
            self.runtime / "carousel-status.json",
            json.dumps({
                "failures": self.failures, "updated": int(time.time()),
                "active_scene": self.active_scene["id"] if self.active_scene else None,
                "preparing_scene": self.scene["id"] if self.scene and not self.activated else None,
                "paused": self.paused,
            }) + "\n",
            mode=0o640,
        )

    def start(self, scene: Scene) -> None:
        try:
            self._start(scene)
        except (RendererStopError, BrowserError) as error:
            if isinstance(error, RendererStopError):
                self.renderer_retry_at = time.monotonic() + RETRY_COOLDOWN
            self.scene = scene
            self.activated = False
            self.preparation_failed = True
            self.error = "Renderer recovery is still in progress."
            LOG.error("Scene %s could not recover its renderer: %s", scene["id"], error)
            self.publish_status()

    def _start(self, scene: Scene) -> None:
        self._cancel_pending()
        if time.monotonic() < self.renderer_retry_at:
            raise BrowserError("Renderer recovery is cooling down")
        self.recovery_retry_at = 0.0
        if self.browser_failed or (
            self.browser.process is not None and self.browser.process.poll() is not None
        ):
            try:
                self.browser.close()
            finally:
                self.renderer_retry_at = time.monotonic() + RETRY_COOLDOWN
            self.browser_failed = False
            raise BrowserError("Renderer recovery is cooling down")
        if self.process is not None:
            if self.process.poll() is not None:
                stop_process(self.process)
                self.process = None
                self._disconnect_ipc()
            elif self.ipc is None:
                stop_process(self.process)
                self.process = None
            else:
                try:
                    self._command(["set_property", "mute", True])
                    self._command(["set_property", "pause", True])
                except (OSError, ValueError):
                    LOG.error("Could not pause outgoing video; restarting player")
                    stop_process(self.process)
                    self.process = None
                    self._disconnect_ipc()
        if self.active_scene and (
            self.active_scene.get("plex_stop_url")
            and self.active_scene.get("plex_stop_url") == scene.get("plex_stop_url")
        ):
            self._stop_plex(self.active_scene)
            self.active_scene = None
        self.scene = scene
        self.activated = False
        self.preparation_failed = False
        self.recovering = False
        self.error = ""
        self.browser_check_at = 0.0
        try:
            if scene["kind"] == "web":
                self.pending_tab = self.browser.prepare(scene["id"], scene["url"])
            elif scene["kind"] in PAGE_KINDS:
                self.server.show(scene)
                self.pending_tab = self.browser.prepare(None, self.server.url)
            else:
                if scene["source"] == "plex":
                    video_url = scene.get("plex_playback_url", "")
                    if not video_url:
                        self.error = "Plex playback is not available in the runtime playlist."
                        self.preparation_failed = True
                        return
                else:
                    video_url = scene["url"]
                if self.browser.process is None:
                    self.server.show(None)
                    self.browser.ensure()
                self.resolve_process = subprocess.Popen(
                    [
                        sys.executable, "-m", "webdisplay.scene_player",
                        "--resolve-video", video_url,
                        "--max-video-bitrate", str(self._video_bitrate()),
                    ],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                )
        except (OSError, subprocess.SubprocessError, BrowserError) as error:
            self.error = "Could not start the scene renderer."
            LOG.error("Could not launch renderer for scene %s (%s%s)", scene["id"],
                      type(error).__name__, f": {error}" if isinstance(error, BrowserError) else "")
            self.browser_failed = isinstance(error, BrowserError)
            self.preparation_failed = True
        self.publish_status()

    def _video_bitrate(self) -> int:
        if self.scene and self.scene["source"] == "plex":
            return validate_plex_bitrate(
                self.scene.get("plex_bitrate_kbps") or DEFAULT_PLEX_BITRATE_KBPS
            ) * 1000
        return MAX_VIDEO_BITRATE

    def _launch_video(self, url: str) -> None:
        if self.scene and self.scene.get("audio_enabled"):
            self.music_pause(True)
        self.runtime.mkdir(parents=True, exist_ok=True)
        self.video_state = "starting"
        self.video_end = None
        self.loading_video = True
        self.position = None
        self.last_progress = time.monotonic()
        if self.process is not None and self.process.poll() is None:
            self._command(["set_property", "options/hls-bitrate", self._video_bitrate()])
            self._command(["set_property", "aid", "auto" if self.scene and self.scene.get("audio_enabled") else "no"])
            self._command(["set_property", "pause", True])
            self._command(["loadfile", url, "replace"])
            return
        self._disconnect_ipc()
        self.ipc_path.unlink(missing_ok=True)
        audio_options = (
            ["--aid=auto", "--mute=no"]
            if self.scene and self.scene.get("audio_enabled")
            else ["--mute=yes", "--audio=no"]
        )
        self.process = subprocess.Popen([
            self.mpv, "--no-config", "--load-scripts=no", "--ytdl=no",
            "--autoload-files=no",
            "--demuxer-max-bytes=32MiB", "--demuxer-max-back-bytes=4MiB",
            "--cache-secs=15",
            "--demuxer-lavf-o=protocol_whitelist=[http,https,tcp,tls,crypto,data]",
            "--no-terminal", f"--wid={self.windows.video_id()}",
            "--vo=gpu", "--gpu-context=x11egl", "--hwdec=v4l2m2m",
            "--ao=alsa", f"--audio-device={self.audio_output}",
            f"--volume={self.audio_volume}",
            *mpv_audio_options(self.audio_output),
            *audio_options, "--idle=yes", "--force-window=immediate",
            "--pause=yes", "--keep-open=always",
            f"--hls-bitrate={self._video_bitrate()}",
            f"--input-ipc-server={self.ipc_path}", "--", url,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def _command(self, command: list[object]) -> object:
        if self.ipc is None:
            raise OSError("Player control is not connected")
        self.request_id += 1
        identifier = self.request_id
        self.ipc.sendall(json.dumps({"command": command, "request_id": identifier}).encode() + b"\n")
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            while b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                message = json.loads(line)
                if not isinstance(message, dict):
                    raise ValueError("Invalid player message")
                self._player_event(message)
                if message.get("request_id") == identifier:
                    if message.get("error") == "property unavailable" and command[0] == "get_property":
                        return None
                    if message.get("error") != "success":
                        raise OSError("Player control command failed")
                    return message.get("data")
            try:
                chunk = self.ipc.recv(8192)
            except socket.timeout:
                continue
            if not chunk:
                raise OSError("Player control disconnected")
            self.buffer += chunk
            if len(self.buffer) > 64 * 1024:
                raise ValueError("Player response exceeds limit")
        raise OSError("Player control timed out")

    def _player_event(self, message: dict[str, object]) -> None:
        if message.get("event") == "start-file":
            self.loading_video = False
            self.video_end = None
        if message.get("event") != "end-file" or message.get("reason") == "stop":
            return
        if message.get("reason") == "eof":
            if not self.loading_video:
                self.video_end = "finished"
            return
        self.error = {
            "loading failed": "Stream could not be opened or read.",
            "audio output initialization failed": "Audio output initialization failed.",
            "video output initialization failed": "Video output initialization failed.",
            "no audio or video data played": "Stream contained no playable video.",
            "unrecognized file format": "Video format is not recognized.",
        }.get(message.get("file_error"), "Player ended with a playback error.")
        self.video_end = "failed"

    def _activate(self) -> None:
        if self.activated or self.scene is None:
            return
        if self.scene["kind"] == "video":
            self.windows.show_video()
            self._command(["set_property", "mute", not self.scene["audio_enabled"]])
            self._command(["set_property", "pause", self.paused])
            if not self.scene["audio_enabled"]:
                self.music_pause(False)
            self.loading_video = False
            if self.browser.process is not None:
                self.browser.freeze()
        else:
            if self.pending_tab is None or self.browser.process is None:
                raise BrowserError("Browser scene is missing")
            self.browser.activate(self.pending_tab)
            self.windows.show_browser(self.browser.process.pid)
            if self.process is not None and self.ipc is not None:
                self._command(["stop"])
            self._stop_video()
        if self.active_scene:
            self._stop_plex(self.active_scene)
        self.active_scene = self.scene
        self.activated = True
        self.publish_status()

    def _video_status(self) -> PlaybackState:
        if self.video_end is not None:
            return self.video_end
        if self.ipc is None:
            if not self.ipc_path.exists():
                return "starting"
            self.ipc = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.ipc.settimeout(0.2)
            try:
                self.ipc.connect(str(self.ipc_path))
            except OSError:
                self.ipc.close()
                self.ipc = None
                return "starting"
        try:
            self.request_id += 1
            command = {"command": ["get_property", "time-pos"], "request_id": self.request_id}
            self.ipc.sendall(json.dumps(command).encode() + b"\n")
            for _ in range(16):
                try:
                    chunk = self.ipc.recv(8192)
                except socket.timeout:
                    break
                if not chunk:
                    self.error = "Player IPC disconnected unexpectedly."
                    return "failed"
                self.buffer += chunk
                if len(self.buffer) > 64 * 1024:
                    LOG.error("Player IPC response exceeded limit")
                    return "failed"
                while b"\n" in self.buffer:
                    line, self.buffer = self.buffer.split(b"\n", 1)
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        raise ValueError("Invalid player message")
                    self._player_event(message)
                    if self.video_end is not None:
                        return self.video_end
                    position = message.get("data")
                    if message.get("request_id") == self.request_id and type(position) in (int, float):
                        self.video_state = "playing"
                        if self.position is None or position != self.position:
                            self.position = position
                            self.last_progress = time.monotonic()
            if self.video_state == "playing" and self.activated:
                if self._command(["get_property", "eof-reached"]) is True:
                    return "finished"
                if self.video_end is not None:
                    return self.video_end
            if (not self.paused and self.video_state == "playing"
                    and time.monotonic() - self.last_progress >= STALL_TIMEOUT):
                LOG.warning("Video stalled")
                self.error = "Video made no playback progress for 30 seconds."
                return "failed"
        except (OSError, ValueError):
            LOG.error("Player IPC failed")
            self.error = "Could not communicate with the video player."
            return "failed"
        return self.video_state

    def state(self) -> PlaybackState:
        if self.scene is None or self.preparation_failed:
            return "failed"
        # The kiosk only selects a Bluetooth output while its supervisor reports it connected.
        if (self.scene["kind"] == "video" and self.scene.get("audio_enabled")
                and not is_bluetooth_output(self.audio_output)):
            try:
                available = {item["id"] for item in audio_outputs()}
            except OSError:
                LOG.exception("Could not check audio output availability")
                self.error = "Could not check audio output availability."
                return "failed"
            if self.audio_output not in available:
                self.error = "Selected audio output is unavailable."
                return "failed"
        if self.resolve_process is not None:
            result = self.resolve_process.poll()
            if result is None:
                return "starting"
            output, _ = self.resolve_process.communicate(timeout=1)
            stop_process(self.resolve_process)
            self.resolve_process = None
            if result != 0:
                try:
                    code = json.loads(output).get("error")
                except (ValueError, AttributeError):
                    code = None
                self.error = RESOLUTION_ERRORS.get(code, "Could not resolve the video stream.")
                LOG.warning("HLS resolution failed for scene %s", self.scene["id"])
                return "failed"
            try:
                payload = json.loads(output)
                url = validate_url(payload["url"])
                if not url:
                    raise ValueError("Empty video URL")
                self._launch_video(url)
            except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
                self.error = "Could not start mpv. Check that the player is installed."
                LOG.error("Could not prepare video for scene %s", self.scene["id"])
                return "failed"
        if self.scene["kind"] != "video":
            if self.pending_tab is None:
                return "failed"
            try:
                if self.browser.process is None or self.browser.process.poll() is not None:
                    raise BrowserError("Browser exited unexpectedly")
                if self.activated and time.monotonic() < self.browser_check_at:
                    return "playing"
                if not self.browser.ready(self.pending_tab):
                    if self.scene["kind"] in PAGE_KINDS:
                        self.error = "Dashboard browser document is not ready."
                    return "starting"
                if self.scene["kind"] in PAGE_KINDS and not self.server.ready.is_set():
                    self.error = "Dashboard did not acknowledge its rendered revision."
                    return "starting"
                self._activate()
                self.browser_check_at = time.monotonic() + 5
            except (OSError, ValueError, BrowserError) as error:
                self.error = "Could not load or display the website."
                self.browser_failed = isinstance(error, BrowserError)
                LOG.error("Browser scene %s failed (%s%s)", self.scene["id"],
                          type(error).__name__, f": {error}" if isinstance(error, BrowserError) else "")
                return "failed"
            self._clear_failure()
            return "playing"
        if self.process is None:
            return "failed"
        result = self.process.poll()
        if result is not None:
            self.error = f"Renderer exited with code {result}."
            if result != 0 or self.scene["kind"] != "video":
                LOG.warning("Renderer for scene %s exited with code %d", self.scene["id"], result)
            return "finished" if self.scene["kind"] == "video" and result == 0 else "failed"
        if self.scene["kind"] == "video":
            state = self._video_status()
            if state == "playing":
                try:
                    if not self.activated:
                        output = self._command(["get_property", "video-out-params"])
                        if not isinstance(output, dict) or not output.get("w") or not output.get("h"):
                            return "starting"
                    self._activate()
                except (OSError, ValueError, BrowserError) as error:
                    self.browser_failed = isinstance(error, BrowserError)
                    self.error = "Could not display the prepared video."
                    LOG.error("Video handover failed for scene %s", self.scene["id"])
                    return "failed"
                self._clear_failure()
            return state
        return "failed"

    def _clear_failure(self) -> None:
        if self.scene is not None and self.scene["id"] in self.failures:
            del self.failures[self.scene["id"]]
            self.publish_status()

    def _stop_plex(self, scene: Scene) -> None:
        if scene["source"] == "plex" and scene.get("plex_stop_url"):
            try:
                request = urllib.request.Request(scene["plex_stop_url"], method="POST")
                with urllib.request.urlopen(request, timeout=5):
                    pass
            except (OSError, urllib.error.URLError, ValueError):
                LOG.warning("Could not stop Plex playback session for scene %s", scene["id"])

    def _cancel_pending(self) -> None:
        if self.pending_tab is not None:
            try:
                self.browser.discard(self.pending_tab)
            except BrowserError:
                LOG.error("Could not discard pending browser tab")
        self.pending_tab = None
        stop_process(self.resolve_process)
        if self.resolve_process is not None and self.resolve_process.stdout is not None:
            self.resolve_process.stdout.close()
        self.resolve_process = None
        if self.scene is not None and not self.activated:
            self._stop_plex(self.scene)

    def _disconnect_ipc(self) -> None:
        if self.ipc is not None:
            self.ipc.close()
            self.ipc = None
        self.buffer = b""
        self.ipc_path.unlink(missing_ok=True)

    def _stop_video(self) -> None:
        try:
            stop_process(self.process)
        except RendererStopError as error:
            LOG.error("Could not stop video renderer: %s", error)
            self.renderer_retry_at = time.monotonic() + RETRY_COOLDOWN
        else:
            self.process = None
        self._disconnect_ipc()
        if self.process is None:
            self.music_pause(False)

    def stop(self) -> None:
        self.windows.hide_countdown()
        self.countdown_failed = False
        self._stop_video()
        try:
            self._cancel_pending()
        except RendererStopError as error:
            LOG.error("Could not stop video resolver: %s", error)
            self.renderer_retry_at = time.monotonic() + RETRY_COOLDOWN
        if self.active_scene is not None:
            self._stop_plex(self.active_scene)
        self.active_scene = self.scene = None
        self.recovering = False
        try:
            self.browser.close()
        except BrowserError as error:
            LOG.error("Could not stop browser renderer: %s", error)
            self.browser_failed = True
            self.renderer_retry_at = time.monotonic() + RETRY_COOLDOWN
        else:
            self.browser_failed = False
        if self.process is None:
            self.windows.close()

    def recovery(self) -> None:
        self.windows.hide_countdown()
        if self.recovering and self.browser.process is not None and self.browser.process.poll() is None:
            if time.monotonic() < self.browser_check_at:
                return
            try:
                if self.browser.local is not None and self.browser.ready(self.browser.local):
                    self.browser.activate(self.browser.local)
                    self.windows.show_browser(self.browser.process.pid)
                    self.browser_check_at = time.monotonic() + 5
                return
            except (BrowserError, OSError):
                LOG.error("Carousel recovery browser failed")
                self.recovering = False
                self.browser_failed = True
        if time.monotonic() < self.recovery_retry_at:
            return
        if time.monotonic() < self.renderer_retry_at:
            return
        self.stop()
        if time.monotonic() < self.renderer_retry_at:
            return
        self.server.show(None)
        self.recovering = True
        self.recovery_retry_at = time.monotonic() + RETRY_COOLDOWN
        try:
            self.pending_tab = self.browser.prepare(None, self.server.url)
        except (OSError, subprocess.SubprocessError, BrowserError) as error:
            self.browser_failed = isinstance(error, BrowserError)
            LOG.error("Could not launch carousel recovery screen")

    def close(self) -> None:
        self.stop()
        self.server.close()


RESOLUTION_ERRORS = {
    "not-hls": "Stream returned a web page or other non-HLS content. Use a direct media playlist URL.",
    "unsupported": "No compatible HLS rendition at or below 720p and the configured bitrate limit.",
    "invalid": "HLS playlist is invalid or exceeds the supported limits.",
    "network": "Stream could not be reached. Check availability and access permissions.",
}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--probe")
    operation.add_argument("--resolve-video")
    parser.add_argument("--max-video-bitrate", type=int, default=MAX_VIDEO_BITRATE)
    args = parser.parse_args()
    if args.probe:
        raise SystemExit(0 if reachable(args.probe) else 1)
    try:
        validate_plex_bitrate(args.max_video_bitrate // 1000)
        payload = json.dumps({
            "url": resolve_video_url(args.resolve_video, args.max_video_bitrate),
        }, ensure_ascii=False)
        if len(payload.encode("utf-8")) > 4096:
            raise ValueError("Resolved stream URL exceeds the IPC limit")
        print(payload)
    except (OSError, ValueError, HTTPException) as error:
        code = "network"
        if isinstance(error, ValueError):
            code = "not-hls" if str(error) == "Stream did not return an HLS playlist" else (
                "unsupported" if str(error).startswith("No compatible HLS rendition") else "invalid"
            )
        print(json.dumps({"error": code}))
        LOG.error("Could not resolve the video stream")
        raise SystemExit(1)
