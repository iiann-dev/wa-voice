# wa-voice

A self-hosted WhatsApp voice line for [Hermes Agent](https://github.com/NousResearch/hermes-agent).
Call your bot's number and talk to your agent, or let Hermes ring you when something cannot wait.

An independent fork of the MIT-licensed `hermes-whatsapp-voice` project, rebranded under the
`wa-voice` id, and changed so that **nothing is fetched from the original author's repository at
runtime** — the Rust sidecar is built from the source bundled here.

## What it does

| | |
|---|---|
| **Call your bot** | Talk to Hermes like a person. Mid-call the voice hands real work to Hermes: "move my 3pm to tomorrow", "what did Sam say about the invoice?" |
| **Hermes calls you** | For things that matter, Hermes rings instead of texting: an urgent reminder, an alert, a cron job that needs a decision. No answer? It falls back to another channel. |
| **Natural and fast** | Speech-to-speech with Gemini Live: ready about 0.2 s after pickup, sub-second replies, and you can talk over it. |
| **Your assistant, not a stranger** | The voice takes its name, personality and memory from your Hermes. Optional chat-session mode makes the call part of your WhatsApp chat with it. |
| **Owner-only by design** | It answers only your number and calls only your number. No tool takes a destination, so prompt injection cannot make it call anyone else. |
| **Local build** | The sidecar is compiled on this machine from `sidecar/`. No prebuilt binary download, no external release channel. |

After each call you get a short summary on WhatsApp, and every call keeps a record with its
transcript and timing (`hermes wa-voice calls`).

## How it works

```
your phone ──WhatsApp call──▶ bot number ──▶ wa-voice-sidecar (linked device, Rust)
                                                │  call audio (16 kHz in, 24 kHz out, resampled)
                                                ▼
                                           Gemini Live (speech-to-speech)
                                                │  ask_hermes(...) tool calls
                                                ▼
                                           Hermes API server (/v1/runs)
```

- **`wa-voice-sidecar`** is a small sidecar built on
  [whatsapp-rust](https://github.com/oxidezap/whatsapp-rust). It links to the bot's WhatsApp number
  as one more linked device (WhatsApp allows four), answers calls from your number only, and places
  calls to your number only.
- Call audio is bridged to **Gemini Live** (`gemini-3.8-live` by default) for natural,
  interruptible speech-to-speech.
- During a call the voice gets two tools: `ask_hermes` (quick lookups through the Hermes API
  server) and `ask_hermes_deep` (hand a real job to your main model).

## Requirements

- Hermes `>= 0.21.6` on Linux or macOS.
- A **separate** WhatsApp number for the bot (Hermes WhatsApp `bot` mode, or any spare number).
  In `self-chat` mode the bot is your own number, and you cannot call yourself.
- A Gemini API key in Hermes (`GOOGLE_API_KEY`, else `GEMINI_API_KEY`). Set it with `hermes model`
  (choose Gemini) or in `~/.hermes/.env`. Google login (Cloud Code OAuth) does not work for the
  Live API.
- The Hermes **API server** enabled with `API_SERVER_KEY` (lets the voice hand work to Hermes).
- Rust toolchain, cmake and a C compiler to build the sidecar (`rustup.rs`).

## Install

```bash
ln -sfn ~/projects/wa-voice ~/.hermes/plugins/wa-voice
hermes plugins enable wa-voice
hermes plugins validate ~/projects/wa-voice

# set the only number that will ever be called / answered
hermes config set plugins.entries.wa-voice.settings.owner_number +155****4567

# build and install the sidecar from the Rust source
hermes wa-voice install

# link the sidecar to the bot's WhatsApp number (shows a QR code)
hermes wa-voice pair

# run it
hermes wa-voice serve          # foreground
hermes wa-voice service        # prints a systemd user unit / launchd plist
```

Check with:

```bash
hermes wa-voice status
hermes wa-voice call "Testing the new voice line"
```

The setup runbook in `skills/setup/SKILL.md` walks an agent through the same steps, and Hermes can
load it as `wa-voice:setup`.

No Rust toolchain? Every green CI run uploads the `wa-voice-sidecar-linux-x86_64` artifact; copy
its `wa-voice-sidecar` binary to `~/.hermes/plugin-data/wa-voice/bin/wa-voice-sidecar`
(`chmod +x`) instead of building locally.

## Configuration

Every knob is a Hermes plugin setting (`plugins.entries.wa-voice.settings.<key>`), editable in the
dashboard's **WhatsApp Voice** tab, in Desktop plugin settings, or with `hermes config set`. See
`docs/configuration.md` for the full list. The important ones:

| Key | Meaning |
|---|---|
| `owner_number` | International format. The only number called, and the only caller answered. |
| `context_mode` | `separate` (cheap voice agent that asks Hermes) or `core_session` (the voice is your WhatsApp chat's model). |
| `voice`, `voice_model` | Gemini Live voice and model (follow Lune Live's latest pick by default; see `voice_sync`). |
| `voice_sync` | Follow the model, voice and persona last used by the Lune Live plugin, so both voice plugins sound like the same person. Saving `voice`/`voice_model` here turns it off. |
| `languages`, `speech_language` | Language hints and the main spoken language. |
| `voice_instructions` | Your own rules for tone, language and call length. |
| `answer_inbound`, `send_summary` | Pick up calls / send the post-call summary. |

## Security model

- Only `owner_number` is answered, and only `owner_number` is dialed. The tool schemas have no
  destination parameter at all.
- The sidecar's HTTP API listens on loopback and requires a per-install bearer token stored in the
  plugin data directory (`0o600`).
- The plugin data directory (`~/.hermes/plugin-data/wa-voice/`) holds the WhatsApp linked-device
  session and the token; it is created `0o700`.
- Secrets are resolved from Hermes's own `.env` and handed to the sidecar through its environment;
  they are never stored by this plugin.

## Caveats

- WhatsApp's linked-device protocol is reverse-engineered; a future WhatsApp change can break the
  link. Re-pairing is the usual fix.
- Gemini Live has a free tier, but Google may use free-tier data. On the paid tier a call costs
  roughly 3 to 5 cents a minute with the default settings.
- Calls are not recorded unless `record_calls` is enabled; then only your side is saved, locally.

## Credits

- [whatsapp-rust](https://github.com/oxidezap/whatsapp-rust) (MIT) does the WhatsApp protocol and
  the call media work.
- Gemini Live provides the voice.
- Original project: `ashwanthbalakrishnan5/hermes-whatsapp-voice` (MIT).

## License

MIT. See `LICENSE`: the original copyright notice is preserved, with an additional line for the
`wa-voice` modifications.
