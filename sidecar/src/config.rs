//! Configuration from the environment. `hermes wa-voice serve` fills it from the plugin's
//! settings and Hermes secrets.

use std::path::PathBuf;
use std::time::Duration;

use anyhow::{Context, Result, bail};

#[derive(Clone, Debug)]
pub struct Config {
    /// Owner's phone number, digits only.
    pub owner: String,
    pub listen: String,
    pub token: String,
    pub gemini_api_key: String,
    /// Live API WebSocket endpoint (a proxy, or a local fake in tests).
    pub gemini_url: String,
    pub model: String,
    pub voice: String,
    /// Lune Live's last-choice JSON: when set, each call re-reads the model and voice from it.
    pub voice_choice_file: Option<PathBuf>,
    pub assistant_name: String,
    /// The owner's own extra rules for the voice (style, language, call length).
    pub voice_instructions: String,
    /// Language codes (e.g. en-US) the voice may use; empty means any.
    pub languages: Vec<String>,
    /// The owner's main spoken language (one code, e.g. ta-IN); empty leaves it to Gemini.
    pub speech_language: String,
    /// Owner pause (ms) that ends their turn.
    pub pause_ms: u32,
    /// Raw Gemini Live setup fields (JSON object) merged over the defaults.
    pub live_config: serde_json::Value,
    pub hermes_api_url: String,
    /// Empty disables ask_hermes.
    pub hermes_api_key: String,
    /// How long one Hermes run may take before it is abandoned: an owner's request during a
    /// call, the post-call digest, and the persona briefing. Raise it when real work (test
    /// runs, audits, long reports) legitimately needs more than three minutes.
    pub hermes_timeout: Duration,
    pub ring_timeout: Duration,
    /// Inbound calls ring this long before the sidecar answers, like a person reaching for the phone.
    pub answer_delay: Duration,
    /// Random 0..=jitter seconds added to the answer delay so it never feels mechanical.
    pub answer_delay_jitter: Duration,
    pub max_duration: Duration,
    /// End a call after this long with nobody speaking.
    pub silence_timeout: Duration,
    /// Quiet time after the assistant's goodbye before it hangs up.
    pub hangup_grace: Duration,
    /// Tool calls the model may make in a row before it must speak to the owner.
    pub max_silent_tools: u32,
    /// Where each call's owner audio is saved as a WAV file; None turns recording off.
    pub recordings: Option<PathBuf>,
    pub answer_inbound: bool,
    pub send_summary: bool,
    /// Where the plugin's core-session service listens; empty means the separate-agent mode
    /// (persona briefing + ask_hermes) instead of acting as the owner's DM session.
    pub context_url: String,
    /// Words transcription should spell as given (names).
    pub vocabulary: Vec<String>,
}

pub(crate) fn list(raw: &str) -> Vec<String> {
    raw.split(',')
        .map(|l| l.trim().to_string())
        .filter(|l| !l.is_empty())
        .collect()
}

fn var(name: &str, default: &str) -> String {
    std::env::var(name)
        .ok()
        .filter(|v| !v.trim().is_empty())
        .unwrap_or_else(|| default.to_string())
}

fn required(name: &str) -> Result<String> {
    let v = var(name, "");
    if v.is_empty() {
        bail!("{name} is not set");
    }
    Ok(v)
}

/// Parses "45s", "15m", "1h" or plain seconds.
pub fn parse_duration(s: &str) -> Result<Duration> {
    let s = s.trim();
    if s.trim_start_matches('0')
        .trim_end_matches(['s', 'm', 'h'])
        .is_empty()
    {
        bail!("duration {s:?} must be more than zero");
    }
    let (num, unit) = s.split_at(s.find(|c: char| !c.is_ascii_digit()).unwrap_or(s.len()));
    let n: u64 = num.parse().with_context(|| format!("bad duration {s:?}"))?;
    let secs = match unit {
        "" | "s" => n,
        "m" => n * 60,
        "h" => n * 3600,
        _ => bail!("bad duration unit in {s:?}"),
    };
    Ok(Duration::from_secs(secs))
}

/// Seconds for the inbound "pick up" delay; unlike a duration, zero is valid (no delay).
fn seconds(name: &str, default: u64) -> Result<Duration> {
    let raw = var(name, &default.to_string());
    let value: u64 = raw
        .parse()
        .map_err(|_| anyhow::anyhow!("{name} must be a whole number of seconds, got {raw:?}"))?;
    if value > 300 {
        anyhow::bail!("{name} must be 300 seconds or less");
    }
    Ok(Duration::from_secs(value))
}

fn live_config(raw: &str) -> Result<serde_json::Value> {
    let value: serde_json::Value =
        serde_json::from_str(raw).context("live_config is not valid JSON")?;
    if !value.is_object() {
        bail!("live_config must be a JSON object of Gemini Live setup fields");
    }
    Ok(value)
}

pub fn digits(number: &str) -> String {
    number.chars().filter(char::is_ascii_digit).collect()
}

impl Config {
    /// Settings needed by both `pair` and `serve`.
    pub fn data_dir() -> Result<PathBuf> {
        Ok(PathBuf::from(required("HWV_DATA_DIR")?))
    }

    pub fn from_env() -> Result<Self> {
        let owner = digits(&required("HWV_OWNER")?);
        let listen = var("HWV_LISTEN", "127.0.0.1:8796");
        // The API's bearer token travels over plain HTTP, so it must never leave this machine.
        if !listen
            .parse::<std::net::SocketAddr>()
            .is_ok_and(|a| a.ip().is_loopback())
        {
            bail!("HWV_LISTEN must be a loopback address like 127.0.0.1:8796, got {listen:?}");
        }
        if owner.len() < 7 {
            bail!("HWV_OWNER must be a full international phone number");
        }
        Ok(Self {
            owner,
            listen,
            token: required("HWV_TOKEN")?,
            gemini_api_key: required("GEMINI_API_KEY")?,
            gemini_url: var("HWV_GEMINI_URL", crate::gemini::ENDPOINT),
            model: var("HWV_MODEL", "gemini-3.8-live"),
            voice: var("HWV_VOICE", "Kore"),
            voice_choice_file: {
                let path = var("HWV_LUNE_CHOICE", "");
                (!path.is_empty()).then(|| PathBuf::from(path))
            },
            assistant_name: var("HWV_ASSISTANT_NAME", "Hermes"),
            voice_instructions: var("HWV_VOICE_INSTRUCTIONS", ""),
            languages: list(&var("HWV_LANGUAGES", "")),
            speech_language: var("HWV_SPEECH_LANGUAGE", "").trim().to_string(),
            pause_ms: var("HWV_PAUSE_MS", "600")
                .parse()
                .context("HWV_PAUSE_MS must be a whole number of milliseconds")?,
            live_config: live_config(&var("HWV_LIVE_CONFIG", "{}"))?,
            hermes_api_url: var("HERMES_API_URL", "http://127.0.0.1:8642")
                .trim_end_matches('/')
                .to_string(),
            hermes_api_key: var("HERMES_API_KEY", ""),
            hermes_timeout: parse_duration(&var("HWV_HERMES_TIMEOUT", "180s"))?,
            ring_timeout: parse_duration(&var("HWV_RING_TIMEOUT", "45s"))?,
            answer_delay: seconds("HWV_ANSWER_DELAY", 3)?,
            answer_delay_jitter: seconds("HWV_ANSWER_DELAY_JITTER", 2)?,
            max_duration: parse_duration(&var("HWV_MAX_DURATION", "15m"))?,
            silence_timeout: parse_duration(&var("HWV_SILENCE_TIMEOUT", "180s"))?,
            hangup_grace: parse_duration(&var("HWV_HANGUP_GRACE", "3s"))?,
            max_silent_tools: var("HWV_MAX_SILENT_TOOLS", "5")
                .parse()
                .context("HWV_MAX_SILENT_TOOLS must be a whole number")?,
            recordings: (var("HWV_RECORD_CALLS", "false") == "true")
                .then(|| Self::data_dir().map(|d| d.join("recordings")))
                .transpose()?,
            answer_inbound: var("HWV_ANSWER_INBOUND", "true") == "true",
            send_summary: var("HWV_SEND_SUMMARY", "true") == "true",
            context_url: var("HWV_CONTEXT_URL", "").trim_end_matches('/').to_string(),
            vocabulary: list(&var("HWV_VOCABULARY", "")),
        })
    }

    pub fn store_path(data_dir: &std::path::Path) -> String {
        data_dir.join("whatsapp.db").to_string_lossy().into_owned()
    }

    /// The model, voice and persona for the next call: Lune Live's latest pick when available.
    pub fn identity(&self) -> Identity {
        identity_from(self.voice_choice_file.as_deref(), &self.model, &self.voice)
    }
}

/// What one call speaks with: Lune Live's last pick, or the configured fallback.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Identity {
    pub model: String,
    pub voice: String,
    /// The persona's display name ("" when the pick carried none).
    pub persona_name: String,
    /// The persona's spoken instructions, exactly as Lune Live uses them ("" when absent).
    pub persona_text: String,
}

/// Whether a Gemini model id looks usable (values come from another plugin's cache).
fn valid_model(text: &str) -> bool {
    (2..=100).contains(&text.len())
        && text
            .chars()
            .next()
            .is_some_and(|c| c.is_ascii_alphanumeric())
        && text
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'))
}

fn valid_voice(text: &str) -> bool {
    (2..=64).contains(&text.len())
        && text.chars().next().is_some_and(|c| c.is_ascii_alphabetic())
        && text
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_'))
}

/// The identity for a call: Lune Live's latest pick when its file holds a usable model and voice,
/// otherwise the configured pair. The persona shown there is carried along so WA Voice speaks as
/// the same person. Read at every call start, so a new pick applies to the next call, inbound
/// included, without restarting the sidecar.
pub fn identity_from(file: Option<&std::path::Path>, model: &str, voice: &str) -> Identity {
    let mut out = Identity {
        model: model.to_owned(),
        voice: voice.to_owned(),
        persona_name: String::new(),
        persona_text: String::new(),
    };
    if let Some(path) = file
        && let Ok(raw) = std::fs::read_to_string(path)
        && let Ok(raw_value) = serde_json::from_str::<serde_json::Value>(&raw)
    {
        let picked = |key: &str| {
            raw_value["choice"][key]
                .as_str()
                .unwrap_or("")
                .trim()
                .to_owned()
        };
        let (picked_model, picked_voice) = (picked("model"), picked("voice"));
        if valid_model(&picked_model) && valid_voice(&picked_voice) {
            out.model = picked_model;
            out.voice = picked_voice;
            out.persona_name = picked("persona_name")
                .chars()
                .filter(|c| c.is_alphanumeric() || matches!(c, ' ' | '.' | '\'' | '-'))
                .take(40)
                .collect::<String>()
                .trim()
                .to_string();
            out.persona_text = picked("persona_text")
                .chars()
                .take(MAX_PERSONA_CHARS)
                .collect();
        }
    }
    out
}

/// A hard cap on persona text read from another plugin's cache (Lune Live caps SOUL.md at 12000).
const MAX_PERSONA_CHARS: usize = 12000;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn durations() {
        assert_eq!(parse_duration("45s").unwrap(), Duration::from_secs(45));
        assert_eq!(parse_duration("15m").unwrap(), Duration::from_secs(900));
        assert_eq!(parse_duration("90").unwrap(), Duration::from_secs(90));
        assert!(parse_duration("5x").is_err());
        assert!(parse_duration("0m").is_err());
        assert!(parse_duration("0").is_err());
    }

    #[test]
    fn live_config_must_be_an_object() {
        assert_eq!(live_config("{}").unwrap(), serde_json::json!({}));
        assert!(live_config("[1]").is_err());
        assert!(live_config("{bad").is_err());
    }

    #[test]
    fn owner_digits() {
        assert_eq!(digits("+1 (555) 123-4567"), "15551234567");
    }

    fn temp_choice(name: &str, body: &str) -> std::path::PathBuf {
        let path =
            std::env::temp_dir().join(format!("wa-voice-{name}-{}.json", rand::random::<u64>()));
        std::fs::write(&path, body).unwrap();
        path
    }

    #[test]
    fn identity_follows_lune_live_when_valid() {
        let path = temp_choice(
            "choice-valid",
            r#"{"choice":{"model":"gemini-4-live","voice":"Laomedeia","persona_name":"Ellena","persona_text":"You are warm and mischievous."},"base":{}}"#,
        );
        let got = identity_from(Some(&path), "gemini-3.8-live", "Kore");
        assert_eq!(got.model, "gemini-4-live");
        assert_eq!(got.voice, "Laomedeia");
        assert_eq!(got.persona_name, "Ellena");
        assert_eq!(got.persona_text, "You are warm and mischievous.");
        std::fs::remove_file(&path).ok();
    }

    #[test]
    fn identity_falls_back_to_settings() {
        let missing = std::path::PathBuf::from("/nonexistent/lune-live-last-choice.json");
        let got = identity_from(Some(&missing), "cfg-model", "Kore");
        assert_eq!(
            (got.model.as_str(), got.voice.as_str()),
            ("cfg-model", "Kore")
        );
        assert!(got.persona_text.is_empty() && got.persona_name.is_empty());
        let bad = temp_choice(
            "choice-bad",
            r#"{"choice":{"model":"bad model","voice":"Kore"}}"#,
        );
        let got = identity_from(Some(&bad), "cfg-model", "Kore");
        assert_eq!(
            (got.model.as_str(), got.voice.as_str()),
            ("cfg-model", "Kore")
        );
        std::fs::remove_file(&bad).ok();
        let got = identity_from(None, "cfg-model", "Kore");
        assert_eq!(
            (got.model.as_str(), got.voice.as_str()),
            ("cfg-model", "Kore")
        );
    }
}
