"""
Configuration management for Prometheus
"""

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Dict, Optional


CONFIG_PATH = "memory/config.json"
DEFAULT_MODEL = "hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest"
# Two models work together (core/ai/librarian.py):
#   speaker   — the only one that talks to you (Qwen3 1.7B, thinking off)
#   librarian — reads the library and lists facts; never talks to you (LFM2.5)
DEFAULT_SPEAKER = "qwen3:1.7b"
DEFAULT_LIBRARIAN = DEFAULT_MODEL


@dataclass
class Config:
    # Model settings
    # Default: LFM2.5 1.2B Instruct — fast and good on a modest PC/GPU.
    # Get it with:  python -m core.ai.ollama_local --pull hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest
    # (kept in prometheus/models — see core/ai/ollama_local.py)
    llm_model: str = DEFAULT_MODEL           # summaries, checks (mirrors fast_model)
    companion_model: str = DEFAULT_MODEL     # chat tab
    fast_model: str = DEFAULT_MODEL          # knowledge tabs
    speaker_model: str = DEFAULT_SPEAKER       # every reply you read or hear
    librarian_model: str = DEFAULT_LIBRARIAN   # pulls facts out of the library
    app_model: str = ""                         # writes apps (core/apps.py); "" = the speaker
    two_models: bool = True                    # off = the speaker reads the library itself (old way)
    stt_model: str = "tiny"
    tts_voice: str = ""
    ollama_url: str = "http://localhost:11434"

    # Performance
    max_tokens: int = 300
    # Same context size on every request — Ollama reloads the model when it changes
    context_window: int = 4096
    # Keep the model in memory between messages (Ollama's default is 5 minutes)
    keep_alive: str = "30m"
    context_messages: int = 20
    rag_results: int = 3
    stream_tokens: bool = True

    # Performance (Settings → Model): "auto" picks full or low power from the
    # hardware (core/app/hardware.py); "full" / "low" force it.
    # power_last = the last automatic choice, so the notice only shows when it changes.
    power_mode: str = "auto"
    power_last: str = ""
    # Replies were measured at processor speed while Ollama couldn't say where the
    # model runs → Automatic stays in low power until Ollama confirms the card
    power_slow_seen: bool = False
    map_info_open: bool = True          # the Map page's place panel (Info button there)

    # After a reply, let the librarian notice things you said about yourself
    # (each one waits in the Review tab until you accept it)
    notice_facts: bool = True
    # The journal (You › Journal): Prometheus may read it when a question looks
    # back at what happened ("when did we last find water?")
    journal_for_ai: bool = True
    # Questions the library couldn't answer are read up on by Study when online and idle
    # (core/library/gaps.py; the Study page's switch)
    fill_gaps: bool = True

    # Think it through first on hard questions (steps, explanations,
    # diagnosis) — the speaker reasons before answering: slower, more careful.
    # Only models that can (Qwen3 …), never in low power.
    think_hard: bool = False
    # The sandboxed code interpreter (core/sandbox.py): off until ticked in
    # Settings → Model; then used only when asked (the </> button, or words like
    # "calculate", "simulate", a .csv file). Auto-run skips the Run button but
    # still shows the code first.
    sandbox_enabled: bool = False
    ai_tools: bool = True                   # the AI may use the app's tools itself (core/ai/tool_calls)
    # Battery saver (Settings → Model): on battery, low-power mode at or under
    # battery_low_at %, and the AI off (guides, map, tools still work) at or
    # under battery_ai_off_at %. Plugged in → back to normal.
    battery_saver: bool = True
    battery_low_at: int = 30
    battery_ai_off_at: int = 10
    sandbox_auto_run: bool = False
    # How the code it writes looks (core/library/study.STYLE): "procedural" =
    # C-style, plain functions and loops (owner, 2026-12-09: "default to c style
    # procedural"), or "any"
    code_style: str = "procedural"

    # Voice
    voice_enabled: bool = True
    stt_enabled: bool = True
    # Hands-free (core/voice/wake.py): listen in the background for the assistant's
    # name ("Data, how do I…") — off until ticked in Settings › Voice
    wake_listen: bool = False
    wake_word_enabled: bool = False
    tts_rate: float = 1.0
    tts_output: str = ""                # speakers by name; "" = the Windows / system default
    # Less robotic (core/voice/polish.py): how much the voice varies (steady = Piper's
    # defaults, natural, lively) and the harsh top end softened
    tts_expression: str = "steady"
    tts_character_delivery: bool = True     # a built-in character's own pace, pauses and evenness
    tts_smooth: bool = True             # (older setting; tts_sound below decides now)
    # The vocal chain (core/voice/polish.SOUNDS): plain | clean | studio.
    # Studio measured clearest on two real voices (Whisper: 7.0 → 2.3 % misheard)
    tts_sound: str = "studio"

    # UI
    theme: str = "auto"                 # auto (follow the system) | dark | light
    text_scale: int = 100               # text size, %: 100 | 115 | 130
    globe_style: str = "solid"          # the Map's look, flat map and globe: solid | wireframe
    map_grid: bool = False              # the flat map's latitude / longitude grid
    # What the map shows (switches on the Map screen); missing keys = shown
    map_layers: Dict[str, bool] = field(default_factory=dict)
    # Look for a newer Prometheus once a day, the first time there's a connection
    auto_update_check: bool = True
    # Each page's left bar: folded to icons or not (the fold button), by page name
    bar_folded: Dict[str, bool] = field(default_factory=dict)
    scanlines: bool = True              # scan lines over the window, any theme (on by default)
    # Phone and Hub (core/hub): this computer answers a phone over WiFi, or this copy uses a Hub
    hub_on: bool = False                # be the Hub: a phone on the same WiFi can ask this computer
    hub_port: int = 8080
    hub_token: str = ""                 # shared secret; made the first time the Hub starts
    hub_ai: bool = True                 # False = walkie-talkie only (`--no-ai`)
    walkie_spinner: str = "loop"        # "someone is typing": loop | classic | bounce | scan | wave | slide
    remote_host: str = ""               # the phone (APK, to come): the Hub's address on the WiFi
    remote_port: int = 8080
    remote_token: str = ""
    info_open: Optional[bool] = None    # the Info panel: None = open once there's something in it
    show_day_counter: bool = True

    # Assistant — what it's called and how it comes across (Settings → Assistant)
    # The ACTIVE voice's name and personality (everything reads these two);
    # each voice keeps its own in voice_profiles: {voice: {"name", "persona"}}
    assistant_name: str = "Prometheus"
    assistant_persona: str = ""   # e.g. "a calm old sailor who's seen a lot" — empty = plain friend
    voice_profiles: Dict[str, Dict[str, str]] = field(default_factory=dict)
    # Character voices got their own personalities (core/voice/personas, 2026-12-10). Profiles saved
    # for them before that (often just whatever was showing in Settings) were set aside here, once.
    personas_applied: bool = False
    setup_seen: bool = False            # the first-launch setup screen was shown (ui/panels/setup_page.py)
    voice_profiles_before: Dict[str, Dict[str, str]] = field(default_factory=dict)

    # Obsidian (Settings → Obsidian): the vault folder, and whether your own
    # notes there are used as a source
    obsidian_vault: str = ""
    obsidian_use_notes: bool = True

    # User
    user_name: Optional[str] = None
    day_start: Optional[str] = None

    def __post_init__(self):
        # Decided at runtime, never saved (asdict only sees the fields above)
        # Until this start's hardware check finishes, assume last time's choice
        self.low_power_active = (self.power_mode == "low" or
                                 (self.power_mode == "auto" and self.power_last == "low"))
        self.power_reason = ""
        self.hardware_summary = ""

    def model_for_tab(self, tab_id: str) -> str:
        """The model that talks to you — the same in every tab."""
        return self.speaker_model or self.companion_model

    def use_voice(self, voice: str):
        """
        Switch to a voice and to that voice's own name and personality.
        A voice with no profile yet keeps the current one (so nothing is lost).
        """
        self.tts_voice = voice or ""
        prof = self.voice_profiles.get(self.tts_voice)
        if not prof:
            # A character voice comes with its own personality (core/voice/personas)
            from core.voice.personas import built_in
            prof = built_in(self.tts_voice)
        if prof:
            from core.voice.personas import updated
            self.assistant_name = prof.get("name") or "Prometheus"
            # a character's earlier wording → today's (a rewrite reaches saved profiles too)
            self.assistant_persona = updated(prof.get("persona", ""))
            if self.tts_voice in self.voice_profiles:
                self.voice_profiles[self.tts_voice]["persona"] = self.assistant_persona

    def store_profile(self, voice: str, name: str, persona: str):
        """Remember a voice's name and personality (and use them if it's the active voice)."""
        if voice:
            self.voice_profiles[voice] = {"name": name or "Prometheus", "persona": persona or ""}
        if voice == self.tts_voice or not voice:
            self.assistant_name = name or "Prometheus"
            self.assistant_persona = persona or ""

    def save(self):
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls):
        """
        Settings saved last time (memory/config.json), or the defaults.
        main.py used to create Config() directly, so nothing chosen in
        Settings — persona, voice, models — survived a restart.
        """
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                return cls()            # unreadable — start from defaults rather than crash
            cfg = cls(**{k: v for k, v in data.items()
                         if k in cls.__dataclass_fields__})
            # Before per-voice profiles: the one persona belongs to the chosen voice
            if not cfg.voice_profiles and cfg.tts_voice and \
                    (cfg.assistant_persona or cfg.assistant_name != "Prometheus"):
                cfg.voice_profiles[cfg.tts_voice] = {"name": cfg.assistant_name,
                                                     "persona": cfg.assistant_persona}
            # Once: character voices start with their own personality (owner: "automatically
            # speak in each of these personalities when that voice is chosen"); what was saved
            # for them before is kept in voice_profiles_before
            if "setup_seen" not in data:                # a copy already in use: no first-launch screen
                cfg.setup_seen = True
            if "personas_applied" not in data:          # (a config from before this — once)
                from core.voice.personas import built_in
                for voice in [v for v in cfg.voice_profiles if built_in(v)]:
                    cfg.voice_profiles_before[voice] = cfg.voice_profiles.pop(voice)
                cfg.personas_applied = True
            cfg.use_voice(cfg.tts_voice)
            # Older Settings only changed llm_model, which chats never used.
            # If that was changed and the per-tab models weren't, carry it over.
            default = cls.__dataclass_fields__["fast_model"].default
            if cfg.llm_model and cfg.llm_model != default and cfg.fast_model == default:
                cfg.fast_model = cfg.llm_model
                if cfg.companion_model == default:
                    cfg.companion_model = cfg.llm_model
            return cfg
        return cls()
