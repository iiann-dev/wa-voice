"""Talking to the sidecar process: where its files live, its environment, its HTTP API."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

PLUGIN_NAME = "wa-voice"
BINARY_NAME = "wa-voice-sidecar"
PLUGIN_DIR = Path(__file__).resolve().parent

# Settings forwarded to the sidecar, with the defaults from plugin.yaml.
SETTINGS: dict[str, Any] = {
    "context_mode": "separate",
    "owner_number": "",
    "voice_model": "gemini-3.8-live",
    "voice": "Kore",
    "voice_sync": True,
    "assistant_name": "Hermes",
    "languages": "",
    "speech_language": "",
    "voice_instructions": "",
    "voice_tools": "memory, session_search, skills_list, skill_view, web_search, web_extract, read_file, "
    "search_files, todo_list, hindsight_recall, hindsight_retain, hindsight_reflect",
    "history_chars": 30000,
    "vocabulary": "",
    "live_config": {},
    "listen": "127.0.0.1:8796",
    "context_listen": "127.0.0.1:8797",
    "hermes_api_url": "http://127.0.0.1:8642",
    "ring_timeout_seconds": 45,
    "answer_delay_seconds": 3,
    "answer_delay_jitter_seconds": 2,
    "max_call_minutes": 15,
    "silence_hangup_seconds": 180,
    "pause_before_reply_ms": 600,
    "hangup_grace_seconds": 3,
    "hermes_timeout_seconds": 180,
    "max_silent_tools": 5,
    "record_calls": False,
    "voice_api_url": "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent",
    "answer_inbound": True,
    "send_summary": True,
}


class SidecarError(Exception):
    pass


def data_dir() -> Path:
    from plugins.plugin_storage import plugin_data_dir

    path = plugin_data_dir(PLUGIN_NAME)
    path.chmod(0o700)  # holds the WhatsApp session and the sidecar token
    return path


def binary_path() -> Path:
    return data_dir() / "bin" / BINARY_NAME


def token(create: bool = False) -> str:
    """Shared secret between plugin and sidecar, kept in the plugin's data dir."""
    path = data_dir() / "sidecar.token"
    if path.exists():
        return path.read_text().strip()
    if not create:
        raise SidecarError("sidecar has never been started (no token); run: hermes wa-voice serve")
    value = secrets.token_urlsafe(32)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(value)
    return value


def _version() -> str:
    for line in (PLUGIN_DIR / "plugin.yaml").read_text().splitlines():
        if line.startswith("version:"):
            return line.split(":", 1)[1].strip()
    raise SidecarError("version missing from plugin.yaml")


def build_from_source(dest: Path) -> None:
    """Build the sidecar from the Rust source that ships with this plugin.

    Nothing is downloaded: the binary is produced locally by cargo, so the plugin
    has no runtime dependency on any external repository or release channel.
    """
    cargo = shutil.which("cargo")
    if not cargo:
        raise SidecarError(
            "Rust is not installed. Install it from https://rustup.rs (cmake and a C compiler are also needed)."
        )
    src = PLUGIN_DIR / "sidecar"
    if not (src / "Cargo.toml").exists():
        raise SidecarError(f"sidecar source missing at {src}")
    print(f"Building wa-voice {_version()} sidecar from {src} (first build takes a few minutes) ...")
    proc = subprocess.run(
        [cargo, "build", "--release", "--locked"],
        cwd=src,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-20:]
        raise SidecarError("cargo build failed:\n" + "\n".join(tail))
    built = src / "target" / "release" / BINARY_NAME
    if not built.exists():
        raise SidecarError(f"cargo build finished but {built} is missing")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(built, dest)
    dest.chmod(0o755)


def settings(ctx) -> dict[str, Any]:
    return {key: ctx.get_config(key, default=default) for key, default in SETTINGS.items()}


# ── model and voice: follow Lune Live ───────────────────────────────────────────────────────────
# Lune Live is the source of truth: every call start remembers the model and voice it used in
# `<hermes home>/cache/lune-live-last-choice.json`. WA Voice reads that pick so both plugins sound
# the same. A voice or model saved in this plugin's own settings turns `voice_sync` off (see the
# dashboard), so a deliberate choice here always wins over the mirror.

_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,99}$")
_VOICE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,63}$")


def hermes_home() -> Path:
    try:
        from hermes_constants import get_hermes_home

        return Path(get_hermes_home())
    except Exception:  # noqa: BLE001 - a missing Hermes home must not break the sync helper
        return Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes"))


def lune_live_choice_path() -> Path:
    return hermes_home() / "cache" / "lune-live-last-choice.json"


def _choice_record() -> dict:
    try:
        raw = json.loads(lune_live_choice_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def lune_live_choice() -> dict[str, str]:
    """The model and voice of Lune Live's latest call, or {} when there is no usable one."""
    pick = _choice_record().get("choice")
    if not isinstance(pick, dict):
        return {}
    model = str(pick.get("model") or "").strip()
    voice = str(pick.get("voice") or "").strip()
    if not _MODEL_RE.match(model) or not _VOICE_RE.match(voice):
        return {}
    return {"model": model, "voice": voice}


def lune_live_persona() -> dict[str, str]:
    """The name and spoken persona text Lune Live last used, or {} when the pick carries none."""
    pick = _choice_record().get("choice")
    if not isinstance(pick, dict):
        return {}
    text = str(pick.get("persona_text") or "").strip()
    if not text:
        return {}
    name = re.sub(r"[^\w .'\-]", "", str(pick.get("persona_name") or "")).strip()[:40]
    return {"name": name or "Hermes", "text": text[:12000]}


def voice_identity(ctx) -> dict[str, str]:
    """What a call runs with: Lune Live's latest pick, else this plugin's own settings."""
    s = settings(ctx)
    if s["voice_sync"]:
        pick = lune_live_choice()
        if pick:
            return {**pick, "source": "lune-live"}
    return {"model": str(s["voice_model"] or "").strip(), "voice": str(s["voice"] or "").strip(), "source": "wa-voice"}


def gemini_key() -> str:
    """The Gemini key Hermes's own Gemini provider uses, in the same order (GOOGLE_API_KEY first)."""
    from agent.secret_scope import get_secret

    return get_secret("GOOGLE_API_KEY") or get_secret("GEMINI_API_KEY") or ""


def sidecar_env(ctx) -> dict[str, str]:
    """Environment for the sidecar. Secrets are resolved here, through Hermes."""
    from agent.secret_scope import get_secret

    s = settings(ctx)
    ident = voice_identity(ctx)
    env = {
        "HWV_OWNER": str(s["owner_number"]),
        "HWV_MODEL": str(ident["model"]),
        "HWV_VOICE": str(ident["voice"]),
        # The sidecar re-reads Lune Live's latest pick at each call start, so a voice change in
        # Lune Live reaches even an inbound call without restarting this service.
        "HWV_LUNE_CHOICE": str(lune_live_choice_path()) if s["voice_sync"] else "",
        "HWV_ASSISTANT_NAME": str(s["assistant_name"]),
        "HWV_LANGUAGES": str(s["languages"]),
        "HWV_SPEECH_LANGUAGE": str(s["speech_language"]),
        "HWV_VOICE_INSTRUCTIONS": str(s["voice_instructions"]),
        "HWV_LIVE_CONFIG": json.dumps(s["live_config"] or {}),
        "HWV_LISTEN": str(s["listen"]),
        "HWV_RING_TIMEOUT": f"{int(s['ring_timeout_seconds'])}s",
        "HWV_ANSWER_DELAY": str(int(s["answer_delay_seconds"])),
        "HWV_ANSWER_DELAY_JITTER": str(int(s["answer_delay_jitter_seconds"])),
        "HWV_MAX_DURATION": f"{int(s['max_call_minutes'])}m",
        "HWV_SILENCE_TIMEOUT": f"{int(s['silence_hangup_seconds'])}s",
        "HWV_PAUSE_MS": str(int(s["pause_before_reply_ms"])),
        "HWV_HANGUP_GRACE": f"{int(s['hangup_grace_seconds'])}s",
        "HWV_HERMES_TIMEOUT": f"{int(s['hermes_timeout_seconds'])}s",
        "HWV_MAX_SILENT_TOOLS": str(int(s["max_silent_tools"])),
        "HWV_RECORD_CALLS": "true" if s["record_calls"] else "false",
        "HWV_GEMINI_URL": str(s["voice_api_url"]),
        "HWV_ANSWER_INBOUND": "true" if s["answer_inbound"] else "false",
        "HWV_SEND_SUMMARY": "true" if s["send_summary"] else "false",
        "HWV_VOCABULARY": str(s["vocabulary"]),
        "HWV_CONTEXT_URL": f"http://{s['context_listen']}" if s["context_mode"] == "core_session" else "",
        "HWV_DATA_DIR": str(data_dir()),
        "HWV_TOKEN": token(create=True),
        "HERMES_API_URL": str(s["hermes_api_url"]),
        "GEMINI_API_KEY": gemini_key(),
        "HERMES_API_KEY": get_secret("API_SERVER_KEY") or "",
    }
    return env


class Client:
    def __init__(self, listen: str, auth_token: str, timeout: float = 10.0):
        self.base = f"http://{listen}"
        self.auth_token = auth_token
        self.timeout = timeout

    @classmethod
    def from_ctx(cls, ctx) -> Client:
        return cls(settings(ctx)["listen"], token())

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.auth_token}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read()).get("error", e.reason)
            except (ValueError, AttributeError):
                detail = e.reason
            raise SidecarError(f"sidecar returned {e.code}: {detail}") from e
        except (urllib.error.URLError, OSError) as e:
            raise SidecarError(
                f"sidecar not reachable at {self.base} ({e}); is `hermes wa-voice serve` running?"
            ) from e

    def health(self) -> dict:
        return self._request("GET", "/health")

    def start_call(self, reason: str, details: str = "") -> dict:
        return self._request("POST", "/calls", {"reason": reason, "details": details})

    def get_call(self, call_id: str) -> dict:
        return self._request("GET", f"/calls/{urllib.parse.quote(call_id, safe='')}")

    def recent_calls(self, limit: int = 5) -> list[dict]:
        return self._request("GET", f"/calls?limit={limit}").get("calls", [])

    def text_into_call(self, text: str) -> bool:
        """Hand an owner's text to the active core-session call; False if no call takes it."""
        try:
            self._request("POST", "/calls/active/text", {"text": text})
            return True
        except SidecarError:
            return False
