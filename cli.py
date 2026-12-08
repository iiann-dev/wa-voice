"""`hermes wa-voice ...` subcommands: install, pair, serve, service, status, call."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from .sidecar_client import (
    Client,
    SidecarError,
    binary_path,
    build_from_source,
    data_dir,
    gemini_key,
    settings,
    sidecar_env,
)

PLUGIN_DIR = Path(__file__).resolve().parent


def _build(dest: Path) -> None:
    try:
        build_from_source(dest)
    except SidecarError as e:
        raise SystemExit(str(e)) from e


def _install(args) -> None:
    dest = binary_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    _build(dest)
    print(f"Installed {dest}")
    print("Next: hermes wa-voice pair")


def _require_ready(ctx) -> Path:
    if not settings(ctx)["owner_number"]:
        raise SystemExit(
            "Set your number first: hermes config set plugins.entries.wa-voice.settings.owner_number +15551234567"
        )
    if not gemini_key():
        raise SystemExit(
            "No Gemini API key found. This plugin reuses the key of Hermes's Gemini provider "
            "(GOOGLE_API_KEY or GEMINI_API_KEY in ~/.hermes/.env). Add one with `hermes model` "
            "(choose Gemini) or put it in ~/.hermes/.env."
        )
    exe = binary_path()
    if not exe.exists():
        # First run: build the sidecar locally from the bundled Rust source.
        exe.parent.mkdir(parents=True, exist_ok=True)
        _build(exe)
    return exe


def _pair(ctx, phone: str | None) -> None:
    exe = _require_ready(ctx)
    env = {**os.environ, **sidecar_env(ctx)}
    argv = [str(exe), "pair"] + (["--phone", phone] if phone else [])
    raise SystemExit(subprocess.run(argv, env=env, check=False).returncode)


def _serve(ctx) -> None:
    exe = _require_ready(ctx)
    env = {**os.environ, **sidecar_env(ctx)}
    s = settings(ctx)
    if s["context_mode"] != "core_session":
        os.execve(str(exe), [str(exe), "serve"], env)
    # Core session: this process (Hermes's interpreter) serves the voice the owner's DM session,
    # and runs the sidecar as a child.
    import logging
    import signal

    from .core_session import Service

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    os.environ.setdefault("HERMES_EXEC_ASK", "1")  # approvals ask a human, as in the gateway
    Service(
        owner=str(s["owner_number"]),
        token=env["HWV_TOKEN"],
        voice_tools=str(s["voice_tools"]),
        history_chars=int(s["history_chars"]),
        voice_instructions=str(s["voice_instructions"]),
        languages=[c.strip() for c in str(s["languages"]).split(",") if c.strip()],
        vocabulary=[w.strip() for w in str(s["vocabulary"]).split(",") if w.strip()],
    ).serve(str(s["context_listen"]))
    child = subprocess.Popen([str(exe), "serve"], env=env)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda signum, _frame: child.send_signal(signum))
    raise SystemExit(child.wait())


def _service() -> None:
    hermes = shutil.which("hermes") or "hermes"
    log = data_dir() / "sidecar.log"
    if platform.system() == "Darwin":
        print(f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- Save as ~/Library/LaunchAgents/com.hermes.wa-voice.plist, then:
     launchctl load -w ~/Library/LaunchAgents/com.hermes.wa-voice.plist -->
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.hermes.wa-voice</string>
  <key>ProgramArguments</key>
  <array><string>{hermes}</string><string>wa-voice</string><string>serve</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict>
</plist>""")
    else:
        print(f"""# Save as ~/.config/systemd/user/wa-voice.service, then:
#   systemctl --user daemon-reload && systemctl --user enable --now wa-voice
#   loginctl enable-linger $USER   # keep it running while logged out
[Unit]
Description=Hermes WhatsApp voice sidecar
After=network-online.target

[Service]
ExecStart={hermes} wa-voice serve
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target""")


def _status(ctx) -> None:
    try:
        print(json.dumps(Client.from_ctx(ctx).health(), indent=2))
    except SidecarError as e:
        raise SystemExit(str(e)) from e


def _call(ctx, reason: str) -> None:
    try:
        print(json.dumps(Client.from_ctx(ctx).start_call(reason), indent=2))
    except SidecarError as e:
        raise SystemExit(str(e)) from e


def _calls(ctx, limit: int) -> None:
    try:
        print(json.dumps(Client.from_ctx(ctx).recent_calls(limit), indent=2))
    except SidecarError as e:
        raise SystemExit(str(e)) from e


def setup_parser(subparser) -> None:
    subs = subparser.add_subparsers(dest="wv_command")
    install = subs.add_parser("install", help="Build and install the sidecar binary from the bundled Rust source")
    pair = subs.add_parser("pair", help="Link the sidecar to your bot's WhatsApp number (shows a QR code)")
    pair.add_argument("--phone", help="Bot's phone number, to link with a pair code instead of a QR code")
    subs.add_parser("serve", help="Run the sidecar in the foreground")
    subs.add_parser("service", help="Print a systemd/launchd unit that keeps the sidecar running")
    subs.add_parser("status", help="Show sidecar health")
    call = subs.add_parser("call", help="Place a test call to the owner")
    call.add_argument("reason", nargs="?", default="This is a quick test call.")
    calls = subs.add_parser("calls", help="Show recent calls: transcript, end reason and timing metrics")
    calls.add_argument("--limit", type=int, default=5)


def make_handler(ctx):
    def handle(args) -> None:
        cmd = getattr(args, "wv_command", None)
        if cmd == "install":
            _install(args)
        elif cmd == "pair":
            _pair(ctx, args.phone)
        elif cmd == "serve":
            _serve(ctx)
        elif cmd == "service":
            _service()
        elif cmd == "status":
            _status(ctx)
        elif cmd == "call":
            _call(ctx, args.reason)
        elif cmd == "calls":
            _calls(ctx, args.limit)
        else:
            print("Usage: hermes wa-voice {install,pair,serve,service,status,call,calls}", file=sys.stderr)

    return handle
