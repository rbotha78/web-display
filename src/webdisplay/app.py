from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import BinaryIO
from urllib.parse import parse_qs, urlsplit

from . import releases
from .carousel import (
    DEFAULT_PLEX_BITRATE_KBPS,
    CarouselUnavailable,
    TransportControl,
    validate_plex_bitrate,
    validate_playlist,
    validate_url,
)
from .display import DEFAULT_SAFE_AREA_PERCENT, validate_safe_area
from .audio import (
    DEFAULT_AUDIO_OUTPUT, DEFAULT_AUDIO_VOLUME, audio_outputs,
    validate_audio_normalize, validate_audio_output, validate_audio_volume,
)
from . import bluetooth
from .hostname_helper import validate_hostname
from .network import (
    AP_CHECKS, DEFAULT_AP_CHECK, default_route_interface, internet_status, validate_ap_check, website_status,
)
from .plex import RATING_KEY, PlexClient, PlexPlaybackProxy, validate_server_url, validate_token
from .music import MusicRelay, active_source, plex_sources, validate_music
from . import radio
from . import music_sync
from .raildata import REFRESH_INTERVAL, RailDataWorker, validate_api_key, validate_refresh_interval
from .weather import WeatherWorker, validate_weather_config
from .storage import atomic_write
from .sleep import default_schedule, sleep_status, validate_schedule, validate_wake_until, WAKE_MINUTES
from .updater import MAX_BUNDLE_BYTES, UpdateError, Updater, parse_version

LOG = logging.getLogger("web-display")
SESSION_TTL_SECONDS = 8 * 60 * 60
MAX_BODY_BYTES = 16 * 1024
PLAYBACK_STATUS_PATH = Path("/run/web-display-kiosk/carousel-status.json")
WIFI_OPERATIONS = {
    "/api/wifi/scan": "scan",
    "/api/wifi/country": "country",
    "/api/wifi/connect": "connect",
    "/api/wifi/forget": "forget",
}


def validate_flag(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError("Setting must be true or false")
    return value


MAX_API_KEYS = 10
KEY_PREFIX = "wdk_"


def valid_keys(value: object) -> list[dict[str, object]]:
    keys = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict) and all(isinstance(item.get(f), str) for f in ("id", "name", "hash")):
            keys.append(item)
    return keys


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def validate_key_name(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9 ._@-]{1,40}", value.strip()):
        raise ValueError("Key name must be 1-40 letters, digits, spaces or . _ @ -")
    return value.strip()


class ConfigStore:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> dict[str, object]:
        with self._lock:
            if not self.path.exists():
                return {"url": "", "password": None, "auto_ap": False, "ap_check": DEFAULT_AP_CHECK,
                        "safe_area_percent": DEFAULT_SAFE_AREA_PERCENT,
                        "audio_output": DEFAULT_AUDIO_OUTPUT,
                        "audio_volume": DEFAULT_AUDIO_VOLUME, "audio_normalize": True,
                        "bluetooth": bluetooth.validate_bluetooth_config({}),
                        "api_keys": [], "playlist": {"enabled": False, "scenes": []},
                        "plex_server_url": "", "plex_token": "", "plex_client_identifier": "",
                        "plex_default_bitrate_kbps": DEFAULT_PLEX_BITRATE_KBPS,
                        "music": validate_music({}), "music_sync": {"role": "off"},
                        "sleep": default_schedule(), "sleep_wake_until": None,
                        "raildata_api_key": "", "service_details_api_key": "",
                        "raildata_refresh_seconds": REFRESH_INTERVAL,
                        "weather": validate_weather_config({})}
            with self.path.open(encoding="utf-8") as stream:
                data = json.load(stream)
            music = validate_music(data.get("music", {}))
            audio_volume = validate_audio_volume(data.get("audio_volume", music["volume"]))
            music["volume"] = audio_volume
            return {
                "url": validate_url(data.get("url", "")),
                "password": data.get("password"),
                "auto_ap": data.get("auto_ap") is True,
                "ap_check": data.get("ap_check") if data.get("ap_check") in AP_CHECKS else DEFAULT_AP_CHECK,
                "audio_output": validate_audio_output(data.get("audio_output", DEFAULT_AUDIO_OUTPUT)),
                "audio_volume": audio_volume,
                "audio_normalize": validate_audio_normalize(data.get("audio_normalize", True)),
                "bluetooth": bluetooth.validate_bluetooth_config(data.get("bluetooth", {})),
                "safe_area_percent": validate_safe_area(
                    data.get("safe_area_percent", DEFAULT_SAFE_AREA_PERCENT)
                ),
                "api_keys": valid_keys(data.get("api_keys")),
                "playlist": validate_playlist(data.get("playlist", {"enabled": False, "scenes": []})),
                "playlist_revision": data.get("playlist_revision", ""),
                "plex_server_url": validate_server_url(data["plex_server_url"]) if data.get("plex_server_url") else "",
                "plex_token": data.get("plex_token", ""),
                "plex_client_identifier": data.get("plex_client_identifier", ""),
                "plex_default_bitrate_kbps": validate_plex_bitrate(
                    data.get("plex_default_bitrate_kbps", DEFAULT_PLEX_BITRATE_KBPS)
                ),
                "music": music,
                "music_sync": music_sync.validate_stored_sync(data.get("music_sync")),
                "sleep": validate_schedule(data.get("sleep", default_schedule())),
                "sleep_wake_until": validate_wake_until(data.get("sleep_wake_until")),
                "raildata_api_key": (
                    validate_api_key(data["raildata_api_key"])
                    if data.get("raildata_api_key") else ""
                ),
                "service_details_api_key": (
                    validate_api_key(data["service_details_api_key"])
                    if data.get("service_details_api_key") else ""
                ),
                "raildata_refresh_seconds": validate_refresh_interval(
                    data.get("raildata_refresh_seconds", REFRESH_INTERVAL)
                ),
                "weather": validate_weather_config(data.get("weather", {})),
            }

    def update(self, **changes: object) -> dict[str, object]:
        with self._lock:
            if self.path.exists():
                with self.path.open(encoding="utf-8") as stream:
                    data = json.load(stream)
            else:
                data = {"url": "", "password": None, "auto_ap": False}
            data.update(changes)
            data["url"] = validate_url(data.get("url", ""))
            data["auto_ap"] = validate_flag(data.get("auto_ap", False))
            data["ap_check"] = validate_ap_check(data.get("ap_check", DEFAULT_AP_CHECK))
            data["audio_output"] = validate_audio_output(data.get("audio_output", DEFAULT_AUDIO_OUTPUT))
            data["audio_volume"] = validate_audio_volume(
                data.get("audio_volume", data.get("music", {}).get("volume", DEFAULT_AUDIO_VOLUME))
            )
            data["audio_normalize"] = validate_audio_normalize(data.get("audio_normalize", True))
            data["bluetooth"] = bluetooth.validate_bluetooth_config(data.get("bluetooth", {}))
            data["safe_area_percent"] = validate_safe_area(
                data.get("safe_area_percent", DEFAULT_SAFE_AREA_PERCENT)
            )
            data["playlist"] = validate_playlist(data.get("playlist", {"enabled": False, "scenes": []}))
            data["plex_server_url"] = validate_server_url(data["plex_server_url"]) if data.get("plex_server_url") else ""
            data["plex_token"] = validate_token(data["plex_token"]) if data.get("plex_token") else ""
            data["plex_default_bitrate_kbps"] = validate_plex_bitrate(
                data.get("plex_default_bitrate_kbps", DEFAULT_PLEX_BITRATE_KBPS)
            )
            data["music"] = validate_music(data.get("music", {}))
            data["music"]["volume"] = data["audio_volume"]
            data["music_sync"] = music_sync.validate_stored_sync(data.get("music_sync"))
            data["sleep"] = validate_schedule(data.get("sleep", default_schedule()))
            data["sleep_wake_until"] = validate_wake_until(data.get("sleep_wake_until"))
            data["raildata_api_key"] = (
                validate_api_key(data["raildata_api_key"])
                if data.get("raildata_api_key") else ""
            )
            data["service_details_api_key"] = (
                validate_api_key(data["service_details_api_key"])
                if data.get("service_details_api_key") else ""
            )
            data["raildata_refresh_seconds"] = validate_refresh_interval(
                data.get("raildata_refresh_seconds", REFRESH_INTERVAL)
            )
            data["weather"] = validate_weather_config(data.get("weather", {}))
            identifier = data.get("plex_client_identifier", "")
            if identifier and (not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", identifier)):
                raise ValueError("Invalid Plex client identifier")
            atomic_write(self.path, json.dumps(data, sort_keys=True) + "\n")
            return data

    def ensure_plex_client_identifier(self) -> str:
        with self._lock:
            if self.path.exists():
                with self.path.open(encoding="utf-8") as stream:
                    data = json.load(stream)
            else:
                data = {"url": "", "password": None, "auto_ap": False}
            identifier = data.get("plex_client_identifier")
            if isinstance(identifier, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,128}", identifier):
                return identifier
            identifier = str(uuid.uuid4())
            data["plex_client_identifier"] = identifier
            atomic_write(self.path, json.dumps(data, sort_keys=True) + "\n")
            return identifier


def hash_password(password: str) -> dict[str, str | int]:
    if len(password) < 12:
        raise ValueError("Password must contain at least 12 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=2**15,
        r=8,
        p=1,
        dklen=32,
        maxmem=64 * 1024 * 1024,
    )
    return {
        "algorithm": "scrypt",
        "n": 2**15,
        "r": 8,
        "p": 1,
        "salt": salt.hex(),
        "digest": digest.hex(),
    }


def verify_password(password: str, stored: object) -> bool:
    if not isinstance(stored, dict) or stored.get("algorithm") != "scrypt":
        return False
    try:
        digest = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(str(stored["salt"])),
            n=int(stored["n"]),
            r=int(stored["r"]),
            p=int(stored["p"]),
            dklen=32,
            maxmem=64 * 1024 * 1024,
        )
        return hmac.compare_digest(digest.hex(), str(stored["digest"]))
    except (KeyError, TypeError, ValueError):
        return False


@dataclass
class Session:
    csrf: str
    expires_at: float
    key_hash: str | None = None


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._login_tokens: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def create(self, key_hash: str | None = None) -> tuple[str, Session]:
        token = secrets.token_urlsafe(32)
        session = Session(
            csrf=secrets.token_urlsafe(32), expires_at=time.time() + SESSION_TTL_SECONDS,
            key_hash=key_hash,
        )
        with self._lock:
            self._sessions[token] = session
        return token, session

    def login_token(self, key_hash: str) -> str:
        now = time.time()
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._login_tokens = {
                digest: entry for digest, entry in self._login_tokens.items() if entry[1] > now
            }
            if len(self._login_tokens) >= 128:
                raise ValueError("Too many pending logins; try again in a minute")
            self._login_tokens[hash_key(token)] = (key_hash, now + 60)
        return token

    def consume_login_token(self, token: str) -> str | None:
        with self._lock:
            entry = self._login_tokens.pop(hash_key(token), None)
        return entry[0] if entry and entry[1] > time.time() else None

    def get(self, token: str | None) -> Session | None:
        if not token:
            return None
        now = time.time()
        with self._lock:
            session = self._sessions.get(token)
            if not session or session.expires_at <= now:
                self._sessions.pop(token, None)
                return None
            session.expires_at = now + SESSION_TTL_SECONDS
            return session

    def delete(self, token: str | None) -> None:
        if token:
            with self._lock:
                self._sessions.pop(token, None)


class LoginThrottle:
    def __init__(self, limit: int = 5, window_seconds: int = 300):
        self.limit = limit
        self.window_seconds = window_seconds
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def allowed(self, client: str) -> bool:
        cutoff = time.time() - self.window_seconds
        with self._lock:
            recent = [value for value in self._attempts.get(client, []) if value > cutoff]
            self._attempts[client] = recent
            return len(recent) < self.limit

    def failure(self, client: str) -> None:
        with self._lock:
            self._attempts.setdefault(client, []).append(time.time())

    def success(self, client: str) -> None:
        with self._lock:
            self._attempts.pop(client, None)


class Application:
    def __init__(
        self,
        state_path: Path,
        pairing_path: Path,
        target_path: Path,
        action_helper: Path,
        wifi_helper: Path | None = None,
        hostname_helper: Path | None = None,
        update_helper: Path | None = None,
        updater: Updater | None = None,
        debug_keys_helper: Path | None = None,
        bluetooth_helper: Path | None = None,
    ):
        self.update_helper = update_helper
        self.bluetooth_helper = bluetooth_helper
        self.bluetooth_lock = threading.Lock()
        self.debug_keys_helper = debug_keys_helper
        self.debug_keys_lock = threading.Lock()
        self.updater = updater or Updater()
        self.update_lock = threading.Lock()
        self.keys_lock = threading.Lock()
        self.playlist_lock = threading.Lock()
        self.publish_lock = threading.Lock()
        self.sleep_lock = threading.Lock()
        self.wifi_helper = wifi_helper
        self.hostname_helper = hostname_helper
        self.config = ConfigStore(state_path)
        self.plex_client_identifier = self.config.ensure_plex_client_identifier()
        self.plex_proxy = PlexPlaybackProxy(self.plex_client)
        self.music = MusicRelay(self.plex_client, target_path.with_name("sleep.json"))
        self.train_board_path = target_path.with_name("train-board.json")
        self.raildata_worker = RailDataWorker(self.config.load, self.train_board_path)
        self.weather_worker = WeatherWorker(self.config.load, target_path.with_name("weather.json"))
        self.sessions = SessionStore()
        self.throttle = LoginThrottle()
        self.pairing_path = pairing_path
        self.target_path = target_path
        self.action_helper = action_helper
        self.pairing_code = self._load_or_create_pairing_code()
        self.publish_target()

    def _load_or_create_pairing_code(self) -> str:
        if self.config.load()["password"]:
            self.pairing_path.unlink(missing_ok=True)
            return ""
        if self.pairing_path.exists():
            return self.pairing_path.read_text(encoding="ascii").strip()
        code = f"{secrets.randbelow(1_000_000):06d}"
        atomic_write(self.pairing_path, code + "\n", mode=0o640)
        return code

    def create_key(self, name: str) -> dict[str, object]:
        with self.keys_lock:
            keys = self.config.load()["api_keys"]
            if len(keys) >= MAX_API_KEYS:  # type: ignore[arg-type]
                raise ValueError("Too many API keys; revoke one first")
            key = KEY_PREFIX + secrets.token_urlsafe(32)
            entry = {"id": secrets.token_hex(4), "name": name, "hash": hash_key(key), "created": int(time.time())}
            self.config.update(api_keys=[*keys, entry])  # type: ignore[list-item]
        return {"id": entry["id"], "name": name, "key": key}

    def list_keys(self) -> list[dict[str, object]]:
        return [
            {"id": k["id"], "name": k["name"], "created": k.get("created")}
            for k in self.config.load()["api_keys"]  # type: ignore[union-attr]
        ]

    def revoke_key(self, key_id: str) -> None:
        with self.keys_lock:
            keys = self.config.load()["api_keys"]
            remaining = [k for k in keys if k["id"] != key_id]  # type: ignore[union-attr]
            if len(remaining) == len(keys):  # type: ignore[arg-type]
                raise ValueError("No such API key")
            self.config.update(api_keys=remaining)

    def key_valid(self, key: str) -> bool:
        return self.key_hash_valid(hash_key(key))

    def key_hash_valid(self, digest: str) -> bool:
        found = False
        for entry in self.config.load()["api_keys"]:  # type: ignore[union-attr]
            if hmac.compare_digest(str(entry["hash"]), digest):
                found = True
        return found

    def paired(self) -> bool:
        return bool(self.config.load()["password"])

    def publish_target(self, reset_carousel: bool = True) -> None:
        with self.publish_lock:
            with self.sleep_lock:
                config = self.config.load()
                self._publish_sleep(config)
            self._publish_music(config)
            self._publish_bluetooth(config)
            playlist = validate_playlist(config["playlist"])
            if reset_carousel or not hasattr(self, "runtime_scenes"):
                self.plex_proxy.clear()
                runtime_scenes = []
                for scene in playlist["scenes"]:
                    published = dict(scene)
                    if scene["source"] == "plex":
                        bitrate = scene["plex_bitrate_kbps"] or config["plex_default_bitrate_kbps"]
                        published["plex_bitrate_kbps"] = bitrate
                        published["plex_playback_url"], published["plex_stop_url"] = self.plex_proxy.publish(
                            scene["plex_rating_key"], bitrate,
                        )
                    runtime_scenes.append(published)
                self.runtime_scenes = runtime_scenes
            atomic_write(
                self.target_path,
                str(config["url"]) + "\n",
                mode=0o640,
            )
            if reset_carousel or not hasattr(self, "carousel_control"):
                self.carousel_control: TransportControl = {
                    "generation": secrets.token_hex(16), "paused": False, "next": 0,
                }
                atomic_write(
                    self.target_path.with_name("carousel-control.json"),
                    json.dumps(self.carousel_control) + "\n", mode=0o640,
                )
            atomic_write(
                self.target_path.with_name("playlist.json"),
                json.dumps({
                    **playlist, "scenes": self.runtime_scenes,
                    "revision": config.get("playlist_revision", ""),
                    "safe_area_percent": config["safe_area_percent"],
                    "audio_output": config["audio_output"],
                    "audio_volume": config["audio_volume"],
                    "control_generation": self.carousel_control["generation"],
                }) + "\n",
                mode=0o640,
            )

    def control_carousel(self, value: dict) -> dict[str, object]:
        if set(value) != {"action"} or value["action"] not in ("pause", "resume", "next"):
            raise ValueError("Choose pause, resume or next")
        with self.publish_lock:
            if not self.config.load()["playlist"]["enabled"]:
                raise CarouselUnavailable("Enable the carousel in configuration first")
            control = self.carousel_control.copy()
            if value["action"] == "next":
                control["next"] += 1
            else:
                control["paused"] = value["action"] == "pause"
            atomic_write(
                self.target_path.with_name("carousel-control.json"),
                json.dumps(control) + "\n", mode=0o640,
            )
            self.carousel_control = control
        return {
            "ok": True,
            "carousel": {
                "paused": control["paused"],
                "next": control["next"],
                "generation": control["generation"],
            },
        }

    def close(self) -> None:
        self.raildata_worker.close()
        self.weather_worker.close()
        self.plex_proxy.close()
        self.music.close()

    def music_config(self) -> dict[str, object]:
        config = self.config.load()
        settings = {**config["music"], "volume": config["audio_volume"]}
        day, source = active_source(settings, self.music.clock())
        return {**settings, "active_day": day, "active_station_key": source,
                "status": self.music.get_status()}

    def _publish_music(self, config: dict[str, object]) -> None:
        runtime = self.music.configure(config["music"], (config["plex_server_url"], config["plex_token"]),
                                       config["music_sync"])
        runtime["audio_output"] = config["audio_output"]
        runtime["volume"] = config["audio_volume"]
        runtime["audio_normalize"] = config["audio_normalize"]
        atomic_write(self.target_path.with_name("music.json"), json.dumps(runtime) + "\n", mode=0o640)

    def control_music(self, value: dict) -> dict[str, object]:
        action = value.get("action")
        if (set(value) != {"action"} or not isinstance(action, str)
                or action not in {"pause", "resume", "play", "stop", "skip"}):
            raise ValueError("Choose play, pause, resume, stop or skip")
        if self.config.load()["music_sync"]["role"] == "follower":
            # Followers act on the whole group through the leader.
            self.music.forward({"action": action})
            return self.music_config()
        with self.publish_lock:
            config = self.config.load()
            settings = dict(config["music"])
            if action in {"play", "stop"}:
                if action == "play" and settings["enabled"]:
                    self.music.request_playback("resume")
                settings["enabled"] = action == "play"
                if action == "play":
                    settings = validate_music(settings)
                    self._validate_music_source(settings, settings["station_key"])
                self.config.update(music=settings)
                config = self.config.load()
            else:
                self.music.request_playback(action)
            self._publish_music(config)
        return self.music_config()

    def like_music(self, value: dict) -> dict[str, object]:
        if set(value) != {"rating_key"}:
            raise ValueError("Supply the current song's Plex rating key")
        if self.config.load()["music_sync"]["role"] == "follower":
            if not isinstance(value["rating_key"], str) or not RATING_KEY.fullmatch(value["rating_key"]):
                raise ValueError("Invalid Plex track")
            self.music.forward({"like": value["rating_key"]})
            return self.music_config()
        with self.publish_lock:
            self.music.like_track(value["rating_key"])
            return self.music_config()

    def music_sync_status(self) -> dict[str, object]:
        sync = self.config.load()["music_sync"]
        connected, error = self.music.sync_connected()
        result: dict[str, object] = {
            "supported": True, "role": sync["role"], "group_id": sync.get("group_id", ""),
            "leader": None, "members": [], "connected": connected, "error": error,
        }
        if sync["role"] == "follower":
            leader = sync["leader"]
            result["leader"] = {key: leader[key] for key in ("name", "hostname", "port", "addresses")}
        elif sync["role"] == "leader":
            result["members"] = self.music.members()
        return result

    def save_music_sync(self, value: object) -> dict[str, object]:
        sync = music_sync.sync_from_request(value)
        with self.publish_lock:
            config = self.config.update(music_sync=sync)
            self._publish_music(config)
        return self.music_sync_status()

    def music_sync_peer(self, token: str, value: object) -> dict[str, object] | None:
        """Leader endpoint for followers; returns None when the token does not match."""
        sync = self.config.load()["music_sync"]
        if sync["role"] != "leader" or not music_sync.token_matches(token, str(sync["token_hash"])):
            return None
        request = music_sync.peer_request(value)
        command = request.get("command")
        if isinstance(command, dict) and "action" in command:
            self.control_music({"action": command["action"]})
        elif isinstance(command, dict) and "like" in command:
            self.like_music({"rating_key": command["like"]})
        return self.music.peer(str(request["name"]), bool(request["listening"]))

    def _publish_sleep(self, config: dict[str, object]) -> None:
        atomic_write(
            self.target_path.with_name("sleep.json"),
            json.dumps({**config["sleep"], "wake_until": config["sleep_wake_until"]}) + "\n",
            mode=0o640,
        )

    def sleep_config(self) -> dict[str, object]:
        config = self.config.load()
        return {**config["sleep"], **sleep_status(config["sleep"], config["sleep_wake_until"])}

    def save_sleep_config(self, value: object) -> dict[str, object]:
        schedule = validate_schedule(value)
        with self.sleep_lock:
            config = self.config.update(sleep=schedule)
            self._publish_sleep(config)
            return {**schedule, **sleep_status(schedule, config["sleep_wake_until"])}

    def wake(self, value: object) -> dict[str, object]:
        if (not isinstance(value, dict) or set(value) != {"duration_minutes"}
                or type(value["duration_minutes"]) is not int
                or value["duration_minutes"] not in (0, *WAKE_MINUTES)):
            raise ValueError("Wake duration must be 0, 15, 30, 60, 120 or 240 minutes")
        duration = value["duration_minutes"]
        with self.sleep_lock:
            config = self.config.update(
                sleep_wake_until=time.time() + duration * 60 if duration else None,
            )
            self._publish_sleep(config)
            return {**config["sleep"], **sleep_status(config["sleep"], config["sleep_wake_until"])}

    def _validate_music_source(self, settings: dict[str, object], key: str) -> None:
        # validate_music already confirmed that radio sources are saved stations.
        if key in plex_sources(settings):
            self.plex_client().validate_music_source(key)

    def save_music_config(self, value: object) -> dict[str, object]:
        with self.publish_lock:
            current_config = self.config.load()
            current = {**current_config["music"], "volume": current_config["audio_volume"]}
            if isinstance(value, dict):
                # Older managers omit weekday sources and radio stations; keep the saved values.
                value = {
                    "volume": current["volume"],
                    "day_sources": current["day_sources"],
                    "radio_stations": current["radio_stations"],
                    **value,
                }
            settings = validate_music(value)
            if settings["station_key"] and (settings["enabled"] or
                    settings["station_key"] != current["station_key"]):
                self._validate_music_source(settings, settings["station_key"])
            for day, source in settings["day_sources"].items():
                if source and source != current["day_sources"][day] and source != settings["station_key"]:
                    self._validate_music_source(settings, source)
            known = {station["id"] for station in current["radio_stations"]}
            added = [station["id"] for station in settings["radio_stations"] if station["id"] not in known]
            if added:
                threading.Thread(target=lambda: [radio.register_click(item) for item in added], daemon=True).start()
            self.config.update(music=settings, audio_volume=settings["volume"])
            config = self.config.load()
            self._publish_music(config)
        return self.music_config()

    def raildata_config(self) -> dict[str, object]:
        config = self.config.load()
        return {
            "board_configured": bool(config["raildata_api_key"]),
            "details_configured": bool(config["service_details_api_key"]),
            "refresh_seconds": config["raildata_refresh_seconds"],
        }

    def weather_config(self) -> dict[str, object]:
        settings = self.config.load()["weather"]
        return {
            "city": settings["city"], "country": settings["country"],
            "configured": bool(settings["api_key"]),
        }

    def save_weather_config(self, value: object) -> dict[str, object]:
        if not isinstance(value, dict):
            raise ValueError("Weather settings must be an object")
        if not isinstance(value.get("clear_key", False), bool):
            raise ValueError("clear_key must be true or false")
        current = self.config.load()["weather"]
        settings = validate_weather_config({
            "city": value.get("city", current["city"]),
            "country": value.get("country", current["country"]),
            "api_key": value.get("api_key") or ("" if value.get("clear_key") else current["api_key"]),
        })
        self.config.update(weather=settings)
        self.weather_worker.wake()
        return self.weather_config()

    def save_raildata_config(self, value: object) -> dict[str, object]:
        if not isinstance(value, dict):
            raise ValueError("National Rail settings must be an object")
        clear_key = value.get("clear_key", False)
        clear_details_key = value.get("clear_details_key", False)
        if not isinstance(clear_key, bool) or not isinstance(clear_details_key, bool):
            raise ValueError("clear_key and clear_details_key must be true or false")
        current = self.config.load()
        key_input = value.get("api_key", "")
        if key_input:
            api_key = validate_api_key(key_input)
        elif clear_key:
            api_key = ""
        else:
            api_key = str(current["raildata_api_key"])
        details_key_input = value.get("service_details_api_key", "")
        if details_key_input:
            details_key = validate_api_key(details_key_input)
        elif clear_details_key:
            details_key = ""
        else:
            details_key = str(current["service_details_api_key"])
        self.config.update(
            raildata_api_key=api_key,
            service_details_api_key=details_key,
            raildata_refresh_seconds=validate_refresh_interval(
                value.get("refresh_seconds", current["raildata_refresh_seconds"])
            ),
        )
        self.raildata_worker.wake()
        return self.raildata_config()

    def plex_client(self) -> PlexClient:
        config = self.config.load()
        if not config["plex_server_url"] or not config["plex_token"]:
            raise ValueError("Configure a Plex server and token first")
        return PlexClient(
            str(config["plex_server_url"]),
            str(config["plex_token"]),
            self.plex_client_identifier,
            socket.gethostname(),
            self.updater.running_version(),
        )

    def plex_config(self) -> dict[str, object]:
        config = self.config.load()
        return {
            "server_url": config["plex_server_url"],
            "configured": bool(config["plex_server_url"] and config["plex_token"]),
            "default_bitrate_kbps": config["plex_default_bitrate_kbps"],
        }

    def save_plex_config(self, value: object) -> dict[str, object]:
        if not isinstance(value, dict):
            raise ValueError("Plex settings must be an object")
        current = self.config.load()
        clear_token = value.get("clear_token", False)
        if not isinstance(clear_token, bool):
            raise ValueError("clear_token must be true or false")
        token_input = value.get("token", "")
        default_bitrate = validate_plex_bitrate(
            value.get("default_bitrate_kbps", current["plex_default_bitrate_kbps"])
        )
        if token_input:
            token = validate_token(token_input)
        elif clear_token:
            music = current["music"]
            self.config.update(
                plex_server_url="",
                plex_token="",
                music={**music, "enabled": music["enabled"] and not plex_sources(music)},
                plex_default_bitrate_kbps=default_bitrate,
                playlist_revision=secrets.token_hex(16),
            )
            self.publish_target()
            return {
                "server_url": "", "configured": False, "server_name": "",
                "default_bitrate_kbps": default_bitrate,
            }
        else:
            token = str(current["plex_token"])
        server_url = validate_server_url(value.get("server_url") or current["plex_server_url"])
        identity = PlexClient(
            server_url, token, self.plex_client_identifier,
            socket.gethostname(), self.updater.running_version(),
        ).identity()
        self.config.update(
            plex_server_url=server_url,
            plex_token=token,
            plex_default_bitrate_kbps=default_bitrate,
            playlist_revision=secrets.token_hex(16),
        )
        self.publish_target()
        return {
            "server_url": server_url,
            "configured": True,
            "server_name": identity["name"],
            "default_bitrate_kbps": default_bitrate,
        }

    def save_playlist(self, value: object) -> dict[str, object]:
        playlist = validate_playlist(value)
        with self.playlist_lock:
            self.config.update(playlist=playlist, playlist_revision=secrets.token_hex(16))
            self.publish_target()
            self.raildata_worker.wake()
            self.weather_worker.wake()
        return dict(playlist)

    def run_action(self, action: str) -> None:
        subprocess.run(
            ["sudo", "--non-interactive", str(self.action_helper), action],
            check=True,
            timeout=10,
        )

    def run_wifi(self, request: dict[str, object]) -> dict[str, object]:
        if self.wifi_helper is None:
            raise ValueError("Wi-Fi management is not available")
        result = subprocess.run(
            ["sudo", "--non-interactive", str(self.wifi_helper)],
            input=json.dumps(request),
            capture_output=True,
            text=True,
            timeout=180 if request.get("operation") == "connect" else 60,
            check=False,
        )
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            LOG.error("Wi-Fi helper returned invalid output (exit %d)", result.returncode)
            raise ValueError("Wi-Fi helper failed") from None
        if result.returncode != 0 or not isinstance(payload, dict):
            message = payload.get("error") if isinstance(payload, dict) else None
            raise ValueError(str(message or "Wi-Fi helper failed"))
        return payload

    def _publish_bluetooth(self, config: dict[str, object]) -> None:
        settings = config["bluetooth"]
        atomic_write(self.target_path.with_name("bluetooth.json"), json.dumps(
            {key: settings[key] for key in ("address", "enabled", "delay_ms")}  # type: ignore[index]
        ) + "\n", mode=0o640)

    def bluetooth_status(self) -> dict[str, object]:
        settings = self.config.load()["bluetooth"]
        status_path = self.target_path.with_name("bluetooth-status.json")
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            status = {}
        adapter = status.get("available") if isinstance(status, dict) else None
        connected = bool(settings["address"]) and bluetooth.connected_address(status_path) == settings["address"]
        return {**settings,  # type: ignore[dict-item]
                "supported": self.bluetooth_helper is not None and self.bluetooth_helper.exists(),
                "adapter": adapter if isinstance(adapter, bool) else None,
                "connected": connected, "active": connected and bool(settings["enabled"])}  # type: ignore[index]

    def run_bluetooth(self, request: dict[str, object], timeout: float = 30) -> dict[str, object]:
        if self.bluetooth_helper is None or not self.bluetooth_helper.exists():
            raise ValueError("Bluetooth needs a newer display base image")
        result = subprocess.run(
            ["sudo", "--non-interactive", str(self.bluetooth_helper)],
            input=json.dumps(request), capture_output=True, text=True, timeout=timeout, check=False,
        )
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            LOG.error("Bluetooth helper returned invalid output (exit %d)", result.returncode)
            raise ValueError("Bluetooth helper failed") from None
        if result.returncode != 0 or not isinstance(payload, dict):
            message = payload.get("error") if isinstance(payload, dict) else None
            raise ValueError(str(message or "Bluetooth helper failed"))
        return payload

    def _save_bluetooth(self, settings: dict[str, object]) -> None:
        with self.publish_lock:
            # Only the Bluetooth runtime file changes, so the carousel keeps playing.
            self._publish_bluetooth(self.config.update(bluetooth=settings))

    def bluetooth_scan(self) -> dict[str, object]:
        with self.bluetooth_lock:
            return {"items": self.run_bluetooth({"action": "scan"}, timeout=60)["items"]}

    def bluetooth_pair(self, body: dict[str, object]) -> dict[str, object]:
        if set(body) - {"address", "name"}:
            raise ValueError("Only address and name can be supplied")
        address = bluetooth.validate_address(body.get("address"))
        with self.bluetooth_lock:
            device = self.run_bluetooth({"action": "pair", "address": address}, timeout=100)["device"]
            previous = self.config.load()["bluetooth"]
            name = bluetooth.validate_name(device.get("name") or body.get("name") or address)  # type: ignore[union-attr]
            self._save_bluetooth({**previous, "address": address, "name": name, "enabled": True})  # type: ignore[dict-item]
            old = previous["address"]  # type: ignore[index]
            if old and old != address:
                try:
                    self.run_bluetooth({"action": "disconnect", "address": old})
                except (ValueError, OSError, subprocess.SubprocessError):
                    LOG.warning("Could not disconnect the previous Bluetooth speaker")
        return self.bluetooth_status()

    def save_bluetooth(self, body: dict[str, object]) -> dict[str, object]:
        if not body or set(body) - {"enabled", "delay_ms"}:
            raise ValueError("Supply enabled or delay_ms")
        with self.bluetooth_lock:
            current = self.config.load()["bluetooth"]
            if body.get("enabled") is True and not current["address"]:  # type: ignore[index]
                raise ValueError("Pair a Bluetooth speaker first")
            settings = bluetooth.validate_bluetooth_config({**current, **body})  # type: ignore[dict-item]
            self._save_bluetooth(settings)
            if current["enabled"] and not settings["enabled"]:  # type: ignore[index]
                try:
                    self.run_bluetooth({"action": "disconnect", "address": settings["address"]})
                except (ValueError, OSError, subprocess.SubprocessError):
                    LOG.warning("Could not disconnect the Bluetooth speaker")
        return self.bluetooth_status()

    def bluetooth_forget(self) -> dict[str, object]:
        with self.bluetooth_lock:
            address = self.config.load()["bluetooth"]["address"]  # type: ignore[index]
            if address:
                self.run_bluetooth({"action": "remove", "address": address})
            self._save_bluetooth({})
        return self.bluetooth_status()

    def set_hostname(self, name: str) -> dict[str, object]:
        if self.hostname_helper is None:
            raise ValueError("Hostname changes are not available")
        result = subprocess.run(
            ["sudo", "--non-interactive", str(self.hostname_helper)],
            input=json.dumps({"hostname": name}),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            LOG.error("Hostname helper returned invalid output (exit %d)", result.returncode)
            raise ValueError("Hostname helper failed") from None
        if result.returncode != 0 or not isinstance(payload, dict):
            message = payload.get("error") if isinstance(payload, dict) else None
            raise ValueError(str(message or "Hostname helper failed"))
        return payload

    def debug_keys_available(self) -> bool:
        # Only development images install this helper.
        return self.debug_keys_helper is not None and self.debug_keys_helper.exists()

    def run_debug_keys(self, request: dict[str, object]) -> dict[str, object]:
        if not self.debug_keys_available():
            if request.get("operation") == "list":
                return {"enabled": False, "keys": []}
            raise ValueError("Development SSH access is not available on this device")
        with self.debug_keys_lock:
            result = subprocess.run(
                ["sudo", "--non-interactive", str(self.debug_keys_helper)],
                input=json.dumps(request),
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        try:
            payload = json.loads(result.stdout)
        except ValueError:
            LOG.error("SSH key helper returned invalid output (exit %d)", result.returncode)
            raise ValueError("SSH key helper failed") from None
        if result.returncode != 0 or not isinstance(payload, dict):
            message = payload.get("error") if isinstance(payload, dict) else None
            raise ValueError(str(message or "SSH key helper failed"))
        return payload

    def update_status(self) -> dict[str, object]:
        status = self.updater.status()
        status["repository"] = releases.REPOSITORY
        return status

    def newer_than_installed(self, version: str) -> bool:
        status = self.updater.status()
        newest = parse_version(str(status["installed_version"]))
        if status["floor"]:
            newest = max(newest, parse_version(str(status["floor"])))
        return parse_version(version) > newest and version not in status["failed"]  # type: ignore[operator]

    def check_update(self) -> dict[str, object]:
        latest = releases.latest_bundle()
        available = bool(latest) and self.newer_than_installed(str(latest["version"]))  # type: ignore[index]
        return {
            "available": available,
            "latest": {"version": latest["version"], "size": latest["size"]} if latest else None,
        }

    def install_release_update(self) -> dict[str, object]:
        latest = releases.latest_bundle()
        if not latest or not self.newer_than_installed(str(latest["version"])):
            raise UpdateError("No newer update is available")
        with releases.open_download(str(latest["url"])) as download:
            return self.install_update(download, int(latest["size"]))  # type: ignore[call-overload]

    def cyd_firmware_status(self, version: str) -> dict[str, object]:
        latest = releases.latest_cyd_firmware()
        if not latest:
            return {"available": False, "latest": None, "current": version}
        latest_version = str(latest["version"])
        try:
            available = parse_version(latest_version) > parse_version(version)
        except UpdateError:
            available = False
        bin_asset = latest["bin"]
        return {
            "available": available,
            "current": version,
            "latest": {
                "version": latest_version,
                "size": int(bin_asset["size"]),
            },
        }

    def cyd_firmware_manifest(self) -> dict[str, str]:
        latest = releases.latest_cyd_firmware()
        if not latest:
            raise UpdateError("No CYD firmware release is available")
        manifest_asset = latest["manifest"]
        signature_asset = latest["signature"]
        with releases.open_download(str(manifest_asset["url"])) as download:
            manifest = download.read(int(manifest_asset["size"]) + 1)
        if len(manifest) != int(manifest_asset["size"]) or len(manifest) > releases.MAX_CYD_MANIFEST_BYTES:
            raise UpdateError("CYD firmware manifest is missing or invalid")
        with releases.open_download(str(signature_asset["url"])) as download:
            signature = download.read(65)
        if len(signature) != 64:
            raise UpdateError("CYD firmware signature is missing or invalid")
        try:
            json.loads(manifest)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise UpdateError("CYD firmware manifest is invalid") from None
        return {
            "manifest": base64.b64encode(manifest).decode("ascii"),
            "signature": base64.b64encode(signature).decode("ascii"),
        }

    def open_cyd_firmware(self, version: str, sha256: str) -> tuple[BinaryIO, int]:
        if not isinstance(sha256, str) or len(sha256) != 64:
            raise UpdateError("Invalid CYD firmware digest")
        try:
            int(sha256, 16)
        except ValueError:
            raise UpdateError("Invalid CYD firmware digest") from None
        latest = releases.latest_cyd_firmware()
        if not latest or str(latest["version"]) != version:
            raise UpdateError("CYD firmware version is not available")
        manifest_asset = latest["manifest"]
        signature_asset = latest["signature"]
        with releases.open_download(str(manifest_asset["url"])) as download:
            manifest_bytes = download.read(int(manifest_asset["size"]) + 1)
        if len(manifest_bytes) != int(manifest_asset["size"]):
            raise UpdateError("CYD firmware manifest is missing")
        try:
            manifest = json.loads(manifest_bytes)
        except json.JSONDecodeError:
            raise UpdateError("CYD firmware manifest is invalid") from None
        if not isinstance(manifest, dict) or manifest.get("sha256") != sha256.lower():
            raise UpdateError("CYD firmware digest is not in the manifest")
        if manifest.get("version") != version or manifest.get("payload") != f"web-display-cyd-{version}.bin":
            raise UpdateError("CYD firmware manifest does not match the requested version")
        bin_asset = latest["bin"]
        if int(bin_asset["size"]) != int(manifest["size"]):
            raise UpdateError("CYD firmware size is not in the manifest")
        download = releases.open_download(str(bin_asset["url"]))
        return download, int(bin_asset["size"])

    def install_update(self, source: BinaryIO, limit: int = MAX_BUNDLE_BYTES) -> dict[str, object]:
        """Stream a bundle to the root updater, which performs all verification."""
        if self.update_helper is None:
            raise ValueError("Updates are not available")
        if not self.update_lock.acquire(blocking=False):
            raise UpdateError("An update is already in progress")
        try:
            process = subprocess.Popen(
                ["sudo", "--non-interactive", str(self.update_helper), "install"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
            assert process.stdin is not None and process.stdout is not None
            try:
                sent = 0
                try:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        sent += len(chunk)
                        if sent > limit:
                            raise UpdateError("Update file is too large")
                        process.stdin.write(chunk)
                except BrokenPipeError:
                    pass
                except BaseException:
                    process.kill()
                    process.wait()
                    raise
                finally:
                    with contextlib.suppress(OSError):
                        process.stdin.close()
                output = process.stdout.read(65536)
                process.wait(timeout=300)
            finally:
                with contextlib.suppress(OSError):
                    process.stdout.close()
        finally:
            self.update_lock.release()
        try:
            payload = json.loads(output)
        except ValueError:
            LOG.error("Update helper returned invalid output (exit %d)", process.returncode)
            raise ValueError("Update helper failed") from None
        if process.returncode != 0 or not isinstance(payload, dict):
            message = payload.get("error") if isinstance(payload, dict) else None
            raise UpdateError(str(message or "Update failed"))
        return payload

    def network_status(self) -> dict[str, object]:
        status: dict[str, object] = {
            "internet": internet_status(),
            "website": website_status(str(self.config.load()["url"])),
            "default_route": default_route_interface(),
        }
        try:
            status["wifi"] = self.run_wifi({"operation": "status"})
        except ValueError as error:
            status["wifi"] = {"error": str(error)}
        return status


STATIC_DIR = Path(__file__).parent / "static"
CONTENT_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".otf": "font/otf",
}


def static_file(url_path: str, root: Path = STATIC_DIR) -> tuple[bytes, str] | None:
    """Return a file from the built UI bundle, or None if it is not a plain file inside it."""
    relative = "index.html" if url_path == "/" else url_path.split("?", 1)[0].lstrip("/")
    content_type = CONTENT_TYPES.get(Path(relative).suffix)
    if content_type is None:
        return None
    try:
        base = root.resolve()
        target = (base / relative).resolve()
        if base not in target.parents or not target.is_file():
            return None
        return target.read_bytes(), content_type
    except OSError:
        return None


class BoundedReader:
    """Read at most `length` bytes from a request body."""

    def __init__(self, stream: BinaryIO, length: int):
        self.stream = stream
        self.remaining = length

    def read(self, size: int = -1) -> bytes:
        if self.remaining <= 0:
            return b""
        size = self.remaining if size < 0 else min(size, self.remaining)
        data = self.stream.read(size)
        self.remaining -= len(data)
        if not data:
            raise ValueError("Upload ended early")
        return data


def make_handler(app: Application) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "WebDisplay/1"

        def log_message(self, format_string: str, *args: object) -> None:
            LOG.info("%s - %s", self.client_address[0], format_string % args)

        def _send(
            self,
            status: HTTPStatus,
            body: bytes = b"",
            content_type: str = "application/json",
            headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
            )
            if headers:
                for name, value in headers.items():
                    self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(
            self, status: HTTPStatus, value: object, headers: dict[str, str] | None = None
        ) -> None:
            self._send(status, json.dumps(value).encode(), headers=headers)

        def _body(self, limit: int = MAX_BODY_BYTES) -> dict[str, object]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as error:
                raise ValueError("Invalid Content-Length") from error
            if length <= 0 or length > limit:
                raise ValueError("Invalid request body size")
            try:
                value = json.loads(self.rfile.read(length))
            except json.JSONDecodeError as error:
                raise ValueError("Request body must be valid JSON") from error
            if not isinstance(value, dict):
                raise ValueError("Request body must be a JSON object")
            return value

        def _session_token(self) -> str | None:
            cookie = SimpleCookie(self.headers.get("Cookie"))
            item = cookie.get("session")
            return item.value if item else None

        def _session(self) -> Session | None:
            session = app.sessions.get(self._session_token())
            if session and session.key_hash and not app.key_hash_valid(session.key_hash):
                app.sessions.delete(self._session_token())
                return None
            return session

        def _bearer_key(self) -> str | None:
            header = self.headers.get("Authorization", "")
            return header[7:].strip() if header.startswith("Bearer ") else None

        def _require_session(self, csrf: bool = False, allow_key: bool = True) -> Session | None:
            key = self._bearer_key() if allow_key else None
            if key is not None:
                client = self.client_address[0]
                if not app.throttle.allowed(client):
                    self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "try again later"})
                    return None
                if not app.key_valid(key):
                    app.throttle.failure(client)
                    self._json(HTTPStatus.UNAUTHORIZED, {"error": "invalid API key"})
                    return None
                # Bearer keys are not ambient credentials, so no CSRF token is needed.
                return Session(csrf="", expires_at=0, key_hash=hash_key(key))
            session = self._session()
            if not session:
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "authentication required"})
                return None
            if not allow_key and session.key_hash:
                self._json(HTTPStatus.FORBIDDEN, {"error": "password login required to manage API keys"})
                return None
            if csrf and not hmac.compare_digest(
                self.headers.get("X-CSRF-Token", ""), session.csrf
            ):
                self._json(HTTPStatus.FORBIDDEN, {"error": "invalid CSRF token"})
                return None
            return session

        def _music_sync_peer(self) -> None:
            client = self.client_address[0]
            if not app.throttle.allowed(client):
                self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "try again later"})
                return
            body = self._body(4096)
            result = app.music_sync_peer(self.headers.get("X-Music-Sync-Token", ""), body)
            if result is None:
                app.throttle.failure(client)
                self._json(HTTPStatus.FORBIDDEN, {"error": "This display is not leading that music group"})
                return
            self._json(HTTPStatus.OK, result)

        def _music_sync_radio(self, session_id: str, offset: int) -> None:
            client = self.client_address[0]
            if not app.throttle.allowed(client):
                self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "try again later"})
                return
            sync = app.config.load()["music_sync"]
            if sync["role"] != "leader" or not music_sync.token_matches(
                    self.headers.get("X-Music-Sync-Token", ""), str(sync["token_hash"])):
                app.throttle.failure(client)
                self._json(HTTPStatus.FORBIDDEN, {"error": "This display is not leading that music group"})
                return
            try:
                content_type, chunks = app.music.follower_radio(session_id, offset)
            except LookupError as error:
                self._json(HTTPStatus.NOT_FOUND, {"error": str(error)})
                return
            self.close_connection = True
            try:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                for chunk in chunks:
                    self.wfile.write(chunk)
            except OSError:
                pass

        def do_GET(self) -> None:
            if self.path == "/health":
                self._json(HTTPStatus.OK, {"status": "ok", "paired": app.paired(), "version": app.updater.running_version()})
                return
            if not self.path.startswith("/api/"):
                asset = static_file(self.path)
                if asset is None:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                else:
                    self._send(HTTPStatus.OK, asset[0], asset[1])
                return
            if self.path == "/api/session":
                session = self._require_session()
                if session:
                    self._json(HTTPStatus.OK, {
                        "csrf": session.csrf, "can_manage_keys": session.key_hash is None,
                    })
                return
            if self.path == "/api/keys":
                if self._require_session(allow_key=False):
                    self._json(HTTPStatus.OK, {"keys": app.list_keys()})
                return
            if self.path == "/api/debug-keys":
                if self._require_session():
                    try:
                        self._json(HTTPStatus.OK, app.run_debug_keys({"operation": "list"}))
                    except (ValueError, subprocess.SubprocessError, OSError):
                        LOG.exception("Listing SSH keys failed")
                        self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "system action failed"})
                return
            if self.path == "/api/config":
                if not self._require_session():
                    return
                config = app.config.load()
                self._json(
                    HTTPStatus.OK,
                    {"url": config["url"], "auto_ap": config["auto_ap"], "ap_check": config["ap_check"],
                     "safe_area_percent": config["safe_area_percent"],
                     "audio_output": config["audio_output"],
                     "audio_volume": config["audio_volume"],
                     "audio_normalize": config["audio_normalize"]},
                )
                return
            if self.path == "/api/sleep":
                if self._require_session():
                    self._json(HTTPStatus.OK, app.sleep_config())
                return
            if self.path == "/api/audio/outputs":
                if not self._require_session():
                    return
                try:
                    self._json(HTTPStatus.OK, {"items": audio_outputs()})
                except OSError:
                    LOG.exception("Listing audio outputs failed")
                    self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Could not list audio outputs"})
                return
            request_path = urlsplit(self.path)
            if request_path.path == "/api/weather/config" and not request_path.query:
                if self._require_session():
                    self._json(HTTPStatus.OK, app.weather_config())
                return
            if request_path.path == "/api/raildata/config" and not request_path.query:
                if self._require_session():
                    self._json(HTTPStatus.OK, app.raildata_config())
                return
            if request_path.path == "/api/plex/config" and not request_path.query:
                if self._require_session():
                    self._json(HTTPStatus.OK, app.plex_config())
                return
            if request_path.path == "/api/music/sync" and not request_path.query:
                if self._require_session():
                    self._json(HTTPStatus.OK, app.music_sync_status())
                return
            radio_relay = re.fullmatch(r"/api/music/sync/radio/([A-Za-z0-9_-]{22})/(\d{1,7})", self.path)
            if radio_relay:
                self._music_sync_radio(radio_relay[1], int(radio_relay[2]))
                return
            if request_path.path == "/api/radio/search":
                if not self._require_session():
                    return
                try:
                    terms = radio.search_query(parse_qs(request_path.query, keep_blank_values=True))
                except ValueError as error:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                    return
                try:
                    self._json(HTTPStatus.OK, radio.search(terms))
                except (OSError, ValueError) as error:
                    LOG.warning("Radio search failed: %s", error)
                    self._json(HTTPStatus.BAD_GATEWAY, {"error": "Radio Browser is unavailable; try again later"})
                return
            if request_path.path == "/api/bluetooth" and not request_path.query:
                if self._require_session():
                    self._json(HTTPStatus.OK, app.bluetooth_status())
                return
            if request_path.path in ("/api/plex/music", "/api/plex/stations") and not request_path.query:
                if not self._require_session():
                    return
                try:
                    self._json(HTTPStatus.OK, app.music_config() if request_path.path.endswith("/music")
                               else {"items": app.plex_client().music_sources()})
                except ValueError as error:
                    self._json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
                return
            if request_path.path == "/api/plex/music/filters":
                if not self._require_session():
                    return
                try:
                    query = parse_qs(request_path.query, keep_blank_values=True)
                    if set(query) != {"library"} or len(query["library"]) != 1:
                        raise ValueError("Select one music library")
                    self._json(HTTPStatus.OK, app.plex_client().music_filters(query["library"][0]))
                except ValueError as error:
                    self._json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
                return
            if request_path.path == "/api/plex/music/browse":
                if not self._require_session():
                    return
                try:
                    query = parse_qs(request_path.query, keep_blank_values=True)
                    if set(query) - {"library", "kind", "search", "offset", "key"} or any(
                        len(values) != 1 for values in query.values()
                    ):
                        raise ValueError("Invalid music browse request")
                    client = app.plex_client()
                    if "key" in query:
                        if set(query) != {"key"}:
                            raise ValueError("Invalid mix lookup")
                        items = client.music_mix_items(query["key"][0])
                        result = {"items": items, "total": len(items), "offset": 0}
                    else:
                        offset = query.get("offset", ["0"])[0]
                        if not offset.isascii() or not offset.isdigit():
                            raise ValueError("Invalid music browse offset")
                        result = client.music_browse(
                            query.get("library", [""])[0], query.get("kind", ["artist"])[0],
                            query.get("search", [""])[0], int(offset),
                        )
                    self._json(HTTPStatus.OK, result)
                except ValueError as error:
                    self._json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
                return
            if request_path.path in ("/api/plex/libraries", "/api/plex/browse"):
                if not self._require_session():
                    return
                try:
                    client = app.plex_client()
                    if request_path.path.endswith("/libraries"):
                        if request_path.query:
                            raise ValueError("Invalid Plex library location")
                        result = {"items": client.browse()}
                    else:
                        query = parse_qs(request_path.query, keep_blank_values=True)
                        if set(query) - {"key"}:
                            raise ValueError("Invalid Plex library location")
                        key_values = query.get("key", [])
                        if len(key_values) > 1:
                            raise ValueError("Invalid Plex library location")
                        result = {"items": client.browse(key_values[0] if key_values else None)}
                    self._json(HTTPStatus.OK, result)
                except ValueError as error:
                    self._json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
                return
            if self.path == "/api/playlist":
                if self._require_session():
                    self._json(HTTPStatus.OK, app.config.load()["playlist"])
                return
            if self.path == "/api/playlist/status":
                if not self._require_session():
                    return
                try:
                    status = json.loads(PLAYBACK_STATUS_PATH.read_text(encoding="utf-8"))
                    if not isinstance(status, dict):
                        raise ValueError("Invalid carousel status")
                except FileNotFoundError:
                    status = {"failures": {}, "updated": None}
                except (OSError, ValueError):
                    LOG.exception("Reading carousel status failed")
                    self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Could not read carousel playback status"})
                    return
                playlist = app.config.load()["playlist"]
                active = status.get("active_scene")
                self._json(HTTPStatus.OK, {
                    **status, "enabled": playlist["enabled"],
                    "paused": status.get("paused", False), "transport_supported": True,
                    "transport_available": (
                        type(status.get("updated")) in (int, float)
                        and 0 <= time.time() - status["updated"] <= 10
                    ),
                    "scene_title": next((
                        scene["title"] or scene["kind"].capitalize()
                        for scene in playlist["scenes"] if scene["id"] == active
                    ), ""),
                })
                return
            if self.path == "/api/remote-view":
                if not self._require_session():
                    return
                from .remote_view import load
                try:
                    self._json(HTTPStatus.OK, load())
                except FileNotFoundError:
                    self._json(HTTPStatus.SERVICE_UNAVAILABLE, {
                        "error": "Remote view unavailable: kiosk runtime is missing",
                    })
                except (OSError, ValueError, TypeError, KeyError) as error:
                    detail = str(error).strip()
                    if detail:
                        self._json(HTTPStatus.SERVICE_UNAVAILABLE, {
                            "error": f"Remote view unavailable: {detail}",
                        })
                    else:
                        self._json(HTTPStatus.SERVICE_UNAVAILABLE, {
                            "error": "Remote view unavailable: kiosk runtime is invalid or stale",
                        })
                return
            if self.path == "/api/status":
                if not self._require_session():
                    return
                self._json(
                    HTTPStatus.OK,
                    {
                        "hostname": socket.gethostname(),
                        "addresses": local_addresses(),
                        "paired": app.paired(),
                    },
                )
                return
            if self.path == "/api/network":
                if not self._require_session():
                    return
                self._json(HTTPStatus.OK, app.network_status())
                return
            if self.path == "/api/update/status":
                if not self._require_session():
                    return
                self._json(HTTPStatus.OK, app.update_status())
                return
            request_path = urlsplit(self.path)
            if request_path.path == "/api/cyd/firmware/status":
                if not self._require_session():
                    return
                query = parse_qs(request_path.query, keep_blank_values=True)
                version_values = query.get("version")
                version = version_values[0] if len(version_values) == 1 else ""
                if not isinstance(version, str):
                    self._json(HTTPStatus.BAD_REQUEST, {"error": "Invalid CYD firmware version"})
                    return
                try:
                    self._json(HTTPStatus.OK, app.cyd_firmware_status(version))
                except UpdateError as error:
                    self._json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
                return
            if request_path.path == "/api/cyd/firmware/manifest":
                if not self._require_session():
                    return
                try:
                    self._json(HTTPStatus.OK, app.cyd_firmware_manifest())
                except UpdateError as error:
                    self._json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
                return
            if request_path.path == "/api/cyd/firmware/download":
                if not self._require_session():
                    return
                query = parse_qs(request_path.query, keep_blank_values=True)
                versions = query.get("version")
                digests = query.get("sha256")
                version = versions[0] if len(versions) == 1 else ""
                sha256 = digests[0].lower() if len(digests) == 1 else ""
                try:
                    download, size = app.open_cyd_firmware(version, sha256)
                except UpdateError as error:
                    self._json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
                    return
                self.close_connection = True
                try:
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(size))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    with download:
                        while True:
                            chunk = download.read(64 * 1024)
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                except OSError:
                    pass
                return
            self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def _upload_update(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as error:
                raise ValueError("Invalid Content-Length") from error
            if length <= 0 or length > MAX_BUNDLE_BYTES:
                raise ValueError("Invalid update size")
            self.connection.settimeout(60)
            upload = BoundedReader(self.rfile, length)
            try:
                result = app.install_update(upload, length)
            finally:
                # Read the rest of the body so a client sending a rejected upload can see the error.
                with contextlib.suppress(OSError, ValueError):
                    while upload.read(1024 * 1024):
                        pass
            self._json(HTTPStatus.OK, result)

        def do_POST(self) -> None:
            try:
                if self.path == "/api/update/upload":
                    if self._require_session(csrf=True):
                        self._upload_update()
                    return
                if self.path == "/api/music/sync/peer":
                    self._music_sync_peer()
                    return
                body = self._body()
                if self.path == "/api/pair":
                    self._pair(body)
                elif self.path == "/api/login":
                    self._login_response(body)
                elif self.path == "/api/admin-login-token":
                    key = self._bearer_key()
                    if not key:
                        self._json(HTTPStatus.UNAUTHORIZED, {"error": "API key required"})
                        return
                    if not self._require_session():
                        return
                    self._json(HTTPStatus.CREATED, {
                        "token": app.sessions.login_token(hash_key(key)), "expires_in": 60,
                    })
                elif self.path == "/api/admin-login":
                    client = self.client_address[0]
                    if not app.throttle.allowed(client):
                        self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "try again later"})
                        return
                    token = body.get("token")
                    digest = (
                        app.sessions.consume_login_token(token)
                        if isinstance(token, str) and len(token) == 43 else None
                    )
                    if not digest or not app.key_hash_valid(digest):
                        app.throttle.failure(client)
                        self._json(HTTPStatus.UNAUTHORIZED, {"error": "Login link expired or invalid; open it again from the manager"})
                        return
                    token, session = app.sessions.create(key_hash=digest)
                    self._json(
                        HTTPStatus.OK, {"csrf": session.csrf, "can_manage_keys": False},
                        headers={"Set-Cookie": session_cookie(token)},
                    )
                elif self.path == "/api/logout":
                    if not self._require_session(csrf=True):
                        return
                    app.sessions.delete(self._session_token())
                    self._json(
                        HTTPStatus.OK,
                        {"ok": True},
                        headers={"Set-Cookie": expired_cookie()},
                    )
                elif self.path == "/api/keys":
                    if not self._require_session(csrf=True, allow_key=False):
                        return
                    self._json(HTTPStatus.CREATED, app.create_key(validate_key_name(body.get("name"))))
                elif self.path in ("/api/plex/music/playlists", "/api/plex/music/playlists/preview"):
                    if not self._require_session(csrf=True):
                        return
                    client = app.plex_client()
                    if self.path.endswith("/preview"):
                        self._json(HTTPStatus.OK, client.preview_smart_playlist(body))
                    else:
                        self._json(HTTPStatus.CREATED, client.create_smart_playlist(body))
                elif self.path == "/api/plex/music/control":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.control_music(body))
                elif self.path == "/api/playlist/control":
                    if not self._require_session(csrf=True):
                        return
                    try:
                        self._json(HTTPStatus.OK, app.control_carousel(body))
                    except CarouselUnavailable as error:
                        self._json(HTTPStatus.CONFLICT, {"error": str(error)})
                elif self.path == "/api/plex/music/like":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.like_music(body))
                elif self.path == "/api/debug-keys":
                    if not self._require_session(csrf=True):
                        return
                    request = {"operation": "add", "key": body.get("key")}
                    if "name" in body:
                        request["name"] = body["name"]
                    self._json(HTTPStatus.CREATED, app.run_debug_keys(request))
                elif self.path == "/api/reboot":
                    if not self._require_session(csrf=True):
                        return
                    app.run_action("reboot")
                    self._json(HTTPStatus.ACCEPTED, {"ok": True})
                elif self.path == "/api/sleep/wake":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.wake(body))
                elif self.path == "/api/update/check":
                    if not self._require_session(csrf=True):
                        return
                    self._json(HTTPStatus.OK, app.check_update())
                elif self.path == "/api/update/install":
                    if not self._require_session(csrf=True):
                        return
                    self._json(HTTPStatus.OK, app.install_release_update())
                elif self.path == "/api/hostname":
                    if not self._require_session(csrf=True):
                        return
                    result = app.set_hostname(validate_hostname(body.get("hostname")))
                    self._json(HTTPStatus.ACCEPTED, result)
                elif self.path in WIFI_OPERATIONS:
                    if not self._require_session(csrf=True):
                        return
                    request = {"operation": WIFI_OPERATIONS[self.path]}
                    for field in ("country", "ssid", "password"):
                        if field in body:
                            request[field] = body[field]
                    self._json(HTTPStatus.OK, app.run_wifi(request))
                elif self.path in ("/api/bluetooth/scan", "/api/bluetooth/pair", "/api/bluetooth/forget"):
                    if not self._require_session(csrf=True):
                        return
                    if self.path.endswith("/scan"):
                        self._json(HTTPStatus.OK, app.bluetooth_scan())
                    elif self.path.endswith("/pair"):
                        self._json(HTTPStatus.OK, app.bluetooth_pair(body))
                    else:
                        self._json(HTTPStatus.OK, app.bluetooth_forget())
                else:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            except ValueError as error:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except (subprocess.SubprocessError, OSError):
                LOG.exception("System action failed")
                self._json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": "system action failed"},
                )

        def do_DELETE(self) -> None:
            try:
                if self.path.startswith("/api/debug-keys/"):
                    if not self._require_session(csrf=True):
                        return
                    result = app.run_debug_keys(
                        {"operation": "remove", "id": self.path[len("/api/debug-keys/"):]}
                    )
                    self._json(HTTPStatus.OK, result)
                    return
                prefix = "/api/keys/"
                if not self.path.startswith(prefix):
                    self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                    return
                if not self._require_session(csrf=True, allow_key=False):
                    return
                app.revoke_key(self.path[len(prefix):])
                self._json(HTTPStatus.OK, {"ok": True})
            except ValueError as error:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except (subprocess.SubprocessError, OSError):
                LOG.exception("System action failed")
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "system action failed"})

        def do_PUT(self) -> None:
            try:
                if self.path == "/api/sleep":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.save_sleep_config(self._body()))
                    return
                if self.path == "/api/weather/config":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.save_weather_config(self._body()))
                    return
                if self.path == "/api/plex/config":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.save_plex_config(self._body()))
                    return
                if self.path == "/api/plex/music":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.save_music_config(self._body()))
                    return
                if self.path == "/api/music/sync":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.save_music_sync(self._body()))
                    return
                if self.path == "/api/bluetooth":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.save_bluetooth(self._body()))
                    return
                if self.path == "/api/raildata/config":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.save_raildata_config(self._body()))
                    return
                if self.path == "/api/playlist":
                    if self._require_session(csrf=True):
                        self._json(HTTPStatus.OK, app.save_playlist(self._body(512 * 1024)))
                    return
                if self.path != "/api/config":
                    self._json(HTTPStatus.NOT_FOUND, {"error": "not found"})
                    return
                if not self._require_session(csrf=True):
                    return
                body = self._body()
                changes: dict[str, object] = {}
                if "url" in body:
                    changes["url"] = validate_url(body["url"])
                if "auto_ap" in body:
                    changes["auto_ap"] = validate_flag(body["auto_ap"])
                if "ap_check" in body:
                    changes["ap_check"] = validate_ap_check(body["ap_check"])
                if "safe_area_percent" in body:
                    changes["safe_area_percent"] = validate_safe_area(body["safe_area_percent"])
                if "audio_output" in body:
                    output = validate_audio_output(body["audio_output"])
                    if output != app.config.load()["audio_output"] and output not in {
                        item["id"] for item in audio_outputs()
                    }:
                        raise ValueError("Selected audio output is unavailable")
                    changes["audio_output"] = output
                if "audio_volume" in body:
                    changes["audio_volume"] = validate_audio_volume(body["audio_volume"])
                if "audio_normalize" in body:
                    changes["audio_normalize"] = validate_audio_normalize(body["audio_normalize"])
                if not changes:
                    raise ValueError("No settings supplied")
                config = app.config.update(**changes)
                # Keep the active carousel running and preserve transport state across settings/volume updates.
                app.publish_target(reset_carousel=False)
                self._json(
                    HTTPStatus.OK,
                    {"url": config["url"], "auto_ap": config["auto_ap"], "ap_check": config["ap_check"],
                     "safe_area_percent": config["safe_area_percent"],
                     "audio_output": config["audio_output"],
                     "audio_volume": config["audio_volume"],
                     "audio_normalize": config["audio_normalize"]},
                )
            except ValueError as error:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except OSError:
                LOG.exception("Saving display configuration failed")
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Could not save display configuration"})

        def _pair(self, body: dict[str, object]) -> None:
            client = self.client_address[0]
            if app.paired():
                self._json(HTTPStatus.CONFLICT, {"error": "already paired"})
                return
            if not app.throttle.allowed(client):
                self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "try again later"})
                return
            code = body.get("code")
            if not isinstance(code, str) or not hmac.compare_digest(code, app.pairing_code):
                app.throttle.failure(client)
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "invalid pairing code"})
                return
            password = body.get("password")
            if not isinstance(password, str):
                raise ValueError("Password must be a string")
            app.config.update(password=hash_password(password))
            app.pairing_code = ""
            app.pairing_path.unlink(missing_ok=True)
            app.throttle.success(client)
            self._login_response({"password": password})

        def _login_response(self, body: dict[str, object]) -> None:
            client = self.client_address[0]
            if not app.throttle.allowed(client):
                self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "try again later"})
                return
            password = body.get("password")
            if not isinstance(password, str) or not verify_password(
                password, app.config.load()["password"]
            ):
                app.throttle.failure(client)
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "invalid credentials"})
                return
            app.throttle.success(client)
            token, session = app.sessions.create()
            self._send(
                HTTPStatus.OK,
                json.dumps({"csrf": session.csrf}).encode(),
                headers={"Set-Cookie": session_cookie(token)},
            )

    return Handler


def session_cookie(token: str) -> str:
    return (
        f"session={token}; Path=/; Max-Age={SESSION_TTL_SECONDS}; "
        "Secure; HttpOnly; SameSite=Strict"
    )


def expired_cookie() -> str:
    return "session=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Strict"


def local_addresses() -> list[str]:
    addresses: set[str] = set()
    try:
        output = subprocess.run(
            ["ip", "-o", "addr", "show", "scope", "global"],
            capture_output=True, text=True, timeout=3, check=False,
        ).stdout
        for line in output.splitlines():
            fields = line.split()
            if "inet" in fields or "inet6" in fields:
                addresses.add(fields[fields.index("inet" if "inet" in fields else "inet6") + 1].split("/", 1)[0])
    except (OSError, subprocess.SubprocessError):
        pass
    if addresses:
        return sorted(addresses)
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None):
            address = item[4][0].split("%", 1)[0]
            parsed = ipaddress.ip_address(address)
            if not parsed.is_loopback:
                addresses.add(address)
    except (socket.gaierror, ValueError):
        pass
    return sorted(addresses)


class ThreadingTLSServer(ThreadingHTTPServer):
    """Keep slow TLS handshakes off the accept loop."""

    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler,
        context: ssl.SSLContext,
        handshake_timeout: float = 10,
    ) -> None:
        self.tls_context = context
        self.handshake_timeout = handshake_timeout
        super().__init__(server_address, handler)

    def process_request_thread(self, request, client_address) -> None:
        request.settimeout(self.handshake_timeout)
        try:
            tls_request = self.tls_context.wrap_socket(request, server_side=True)
        except (OSError, ssl.SSLError) as error:
            self.shutdown_request(request)
            LOG.debug("TLS handshake failed for %s: %s", client_address[0], error)
            return
        super().process_request_thread(tls_request, client_address)

    def handle_error(self, request, client_address) -> None:
        error = sys.exc_info()[1]
        if isinstance(error, (ConnectionError, TimeoutError, ssl.SSLError)):
            LOG.debug("TLS request disconnected from %s: %s", client_address[0], error)
            return
        super().handle_error(request, client_address)


def serve(args: argparse.Namespace) -> None:
    app = Application(
        Path(args.state),
        Path(args.pairing_code),
        Path(args.target),
        Path(args.action_helper),
        Path(args.wifi_helper),
        Path(args.hostname_helper),
        Path(args.update_helper),
        debug_keys_helper=Path(args.debug_keys_helper),
        bluetooth_helper=Path(args.bluetooth_helper),
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(args.certificate, args.private_key)
    server = ThreadingTLSServer((args.bind, args.port), make_handler(app), context)
    LOG.info("Management service listening on https://%s:%d", args.bind, args.port)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        app.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--state", default="/var/lib/web-display/config.json")
    parser.add_argument("--pairing-code", default="/run/web-display/pairing-code")
    parser.add_argument("--target", default="/run/web-display/target-url")
    parser.add_argument("--certificate", default="/var/lib/web-display/tls/cert.pem")
    parser.add_argument("--private-key", default="/var/lib/web-display/tls/key.pem")
    parser.add_argument(
        "--action-helper", default="/usr/lib/web-display/system-action"
    )
    parser.add_argument("--wifi-helper", default="/usr/lib/web-display/wifi-action")
    parser.add_argument(
        "--hostname-helper", default="/usr/lib/web-display/hostname-action"
    )
    parser.add_argument("--update-helper", default="/usr/lib/web-display/update-action")
    parser.add_argument(
        "--debug-keys-helper", default="/usr/lib/web-display/debug-keys-action"
    )
    parser.add_argument("--bluetooth-helper", default="/usr/lib/web-display/bluetooth-action")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    serve(args)


if __name__ == "__main__":
    main()
