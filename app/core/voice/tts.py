"""
TTS Engine
==========
Piper-based text-to-speech with token streaming.
Uses VoiceManager to load voices by character name.
Fully offline.
"""

import os
import re
import shutil
import sys
import time
import wave
import queue
import tempfile
import threading
import json
import subprocess
from pathlib import Path
from typing import Optional

from core.voice import polish
from core.voice.voice_manager import VoiceManager, PiperVoice


# ── Playing a wav ───────────────────────────────────────────────────────────
# Owner, 2026-12-04 (USB on a new PC): "im not hearing anything" — Windows'
# PlaySound said "Failed to play sound" on the default output (a SteelSeries
# Sonar virtual device) and the player thread swallowed it. Now: PlaySound
# first (Windows default), then sounddevice (PortAudio, already there for the
# microphone), and Settings › Voice › Play through picks a device by name.

def output_devices() -> list:
    """Speaker names to choose from, each once (Windows lists every device
    once per sound system; the MME names are the ones it shows people)."""
    try:
        import sounddevice as sd
        apis = sd.query_hostapis()
        mme = next((i for i, a in enumerate(apis) if a.get("name") == "MME"), None)
        names = []
        for d in sd.query_devices():
            if d.get("max_output_channels", 0) <= 0:
                continue
            if mme is not None and d.get("hostapi") != mme:
                continue
            name = " ".join(d["name"].split())
            if name and name not in names and "mapper" not in name.lower():
                names.append(name)
        return names
    except Exception:
        return []


def refresh_devices() -> list:
    """
    Read the sound devices again (owner, 2026-12-10: "need a way to refresh
    seen audio devices"): PortAudio lists them once, when it starts, so
    speakers or a headset plugged in later weren't there. Returns the
    speaker names, as output_devices().
    """
    try:
        import sounddevice as sd
        sd.stop()
        sd._terminate()
        sd._initialize()
    except Exception:
        pass
    return output_devices()


def _device_index(name: str):
    """sounddevice's index for a speaker name (None = the default)."""
    if not name:
        return None
    import sounddevice as sd
    want = " ".join(name.split()).lower()
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_output_channels", 0) > 0 and " ".join(d["name"].split()).lower() == want:
            return i
    for i, d in enumerate(sd.query_devices()):           # cut-short MME names
        got = " ".join(d["name"].split()).lower()
        if d.get("max_output_channels", 0) > 0 and (got.startswith(want) or want.startswith(got)):
            return i
    raise ValueError(f"the speakers \"{name}\" aren't connected")


def play_with_sounddevice(path: str, device: str = "", stopped=None) -> str:
    """
    Step 1: read the wav into numbers. Step 2: play it on the device (its own
    sample rate if it won't take the file's). Step 3: wait, stopping early if
    stopped() says so. "" when it played, else what went wrong.
    """
    try:
        import numpy as np
        import sounddevice as sd
    except Exception as e:
        return f"sounddevice isn't installed ({e})"
    try:
        with wave.open(path, "rb") as w:
            rate, channels = w.getframerate(), w.getnchannels()
            data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        data = data.reshape(-1, channels).astype(np.float32) / 32768.0
        seconds = len(data) / float(rate)
        try:
            index = _device_index(device)
        except ValueError:
            refresh_devices()                        # plugged in since Prometheus started?
            index = _device_index(device)
        try:
            sd.play(data, rate, device=index)
        except Exception:
            dev_rate = int(sd.query_devices(index, kind="output")["default_samplerate"])
            n = int(len(data) * dev_rate / rate)
            x = np.linspace(0, len(data) - 1, n)
            data = np.stack([np.interp(x, np.arange(len(data)), data[:, c]) for c in range(channels)],
                            axis=1).astype(np.float32)
            sd.play(data, dev_rate, device=index)
        end = time.time() + seconds + 1.0
        while time.time() < end:
            if stopped is not None and stopped():
                sd.stop()
                return ""
            stream = sd.get_stream()
            if not stream.active:
                break
            time.sleep(0.02)
        return ""
    except Exception as e:
        return f"couldn't play through {device or 'the default speakers'}: {e}"


def play_now(path: str, device: str = "") -> str:
    """
    Play a wav file to the end the way spoken replies are played: a chosen
    device → sounddevice; else Windows' PlaySound, then sounddevice; else
    aplay/paplay/afplay. "" when it played, else what went wrong.
    """
    if device:
        return play_with_sounddevice(path, device)
    if sys.platform == "win32":
        try:
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME)        # waits until it's done
            return ""
        except Exception as e:                                       # "Failed to play sound"
            second = play_with_sounddevice(path)
            return "" if not second else f"Windows couldn't play it ({e}); {second}"
    for player in ["aplay", "paplay", "afplay"]:
        if shutil.which(player):
            r = subprocess.run([player, path], capture_output=True, text=True)
            return "" if r.returncode == 0 else f"{player}: {(r.stderr or '').strip()[:200]}"
    return play_with_sounddevice(path) or ""


class _PiperProcess:
    """
    One Piper that stays running, so the voice is loaded once — not for every
    sentence (loading it each time was the pause before every piece).
    Sentences go in as JSON lines; Piper writes each to the wav file named
    in the line and prints the path when it's done.
    """

    def __init__(self, voice_manager: VoiceManager):
        self.vm = voice_manager
        self.proc: Optional[subprocess.Popen] = None
        self.key = None
        self.lock = threading.Lock()

    def _start(self, voice: PiperVoice, rate: float, expression="steady", silence: float = None):
        self.close()
        piper = self.vm.find_piper()
        if not piper:
            return
        # How much the voice's pitch and timing vary (core/voice/polish.expression):
        # the voice's own settings, or "livelier" (Settings › Voice)
        try:
            inference = json.loads(Path(voice.config).read_text(encoding="utf-8")).get("inference", {})
        except Exception:
            inference = {}
        noise_scale, noise_w = polish.expression(expression, inference)
        cmd = [piper, "--model", str(Path(voice.model).resolve()), "--json-input", "--quiet",
               "--length_scale", f"{1.0 / (rate or 1.0):.2f}",
               "--noise_scale", f"{noise_scale}", "--noise_w", f"{noise_w}",
               "--sentence_silence", f"{polish.PAUSE_AFTER['sentence'] if silence is None else silence:.2f}"]
        if voice.config.exists():
            cmd += ["--config", str(Path(voice.config).resolve())]
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1,
            cwd=str(Path(piper).parent),          # Piper finds espeak-ng-data next to itself
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.key = (voice.model, rate, expression, silence)

    def synth(self, text: str, voice: PiperVoice, rate: float, out_path: str, expression="steady",
              silence: float = None) -> bool:
        """Text → wav file. Restarts Piper if the voice, speed, expression or pause changed, or it died."""
        with self.lock:
            for attempt in (1, 2):
                if self.proc is None or self.proc.poll() is not None or \
                        self.key != (voice.model, rate, expression, silence):
                    self._start(voice, rate, expression, silence)
                if self.proc is None:
                    return False
                try:
                    self.proc.stdin.write(json.dumps({"text": text, "output_file": out_path}) + "\n")
                    self.proc.stdin.flush()
                    done = self.proc.stdout.readline().strip()
                except (OSError, ValueError):
                    done = ""
                if done and os.path.exists(out_path):
                    return True
                self.close()                      # broken — one fresh try
            return False

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdin.close()
            except Exception:
                pass
            try:
                self.proc.terminate()
            except Exception:
                pass
        self.proc = None
        self.key = None


def clean_for_speech(text: str) -> str:
    """Markdown and symbols the voice would read out or stumble on."""
    t = re.sub(r"```.*?```", " ", text, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)        # [link](url) → link
    t = re.sub(r"(^|\s)[#>*-]+\s+", r"\1", t)               # headings, quotes, bullets
    t = re.sub(r"[*_~#|]+", "", t)
    t = re.sub(r"\s*(—|–)\s*", ", ", t)                      # dashes → a short pause
    return " ".join(t.split())


class TTSEngine:
    """
    Speaks replies while they stream in.

    Step 1: tokens are buffered into whole sentences (the first piece of a
            reply may end at a comma, so speech starts sooner)
    Step 2: a synth thread turns each piece into a wav with one long-running
            Piper (_PiperProcess)
    Step 3: a player thread plays them in order — so the next sentence is
            being made while the current one plays, with no gap between
    stop() bumps a generation number: anything older is dropped at any step.
    """

    def __init__(self, config):
        self.config        = config
        self.enabled       = config.voice_enabled
        self.voice_manager = VoiceManager()

        # Resolve active voice from config (character name)
        self._active_voice: Optional[PiperVoice] = self._resolve_voice(
            config.tts_voice
        )

        self._speak_queue: queue.Queue = queue.Queue()     # (gen, text)
        self._play_queue: queue.Queue = queue.Queue()      # (gen, wav path)
        self._stop_event   = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._player_thread: Optional[threading.Thread] = None
        self._token_buffer = ""
        self._pieces_this_reply = 0
        # Bumped by stop(): queued or playing speech from before is dropped
        self._generation   = 0
        self._player: Optional[subprocess.Popen] = None
        self._piper = _PiperProcess(self.voice_manager)
        self._busy = 0          # pieces being made or played right now
        self._busy_lock = threading.Lock()
        self._muted = False     # "Stop speaking" pressed: silent until the next reply
        # Speech that couldn't be played: the window sets this to tell them (once each)
        self.on_problem = None
        self._told: set = set()

        self.available = self.voice_manager.piper_available()

        if self.available and self.enabled and self._active_voice:
            self._start_worker()

    def _resolve_voice(self, name: str) -> Optional[PiperVoice]:
        """
        Resolve a voice by character name.
        Falls back to first available voice if name not found.
        """
        if name:
            voice = self.voice_manager.get(name)
            if voice:
                return voice
        return self.voice_manager.first()

    # ── Worker threads ─────────────────────────────────────────────────────

    def _start_worker(self):
        self._stop_event.clear()
        self._worker_thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._worker_thread.start()
        self._player_thread = threading.Thread(target=self._player_loop, daemon=True)
        self._player_thread.start()
        # Load the voice now, so the first reply doesn't wait for it
        self._speak_queue.put((self._generation, None))

    def _worker_loop(self):
        """Step 2: text → wav, as fast as Piper can, ahead of playback."""
        while not self._stop_event.is_set():
            try:
                item = self._speak_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            gen, text = item
            if text is None:                     # warm-up: start Piper, say nothing
                self._warm_up()
                continue
            if gen == self._generation:          # skip speech queued before a stop
                self._count(+1)
                try:
                    path = self._synth(text)
                    if path and gen == self._generation:
                        self._play_queue.put((gen, path))
                    elif path:
                        _remove(path)
                finally:
                    self._count(-1)

    def _player_loop(self):
        """Step 3: play the wavs in order."""
        while not self._stop_event.is_set():
            try:
                item = self._play_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if item is None:
                break
            gen, path = item
            self._count(+1)
            try:
                if gen == self._generation:
                    self._play(path, gen)
            except Exception:
                pass
            finally:
                self._count(-1)
                _remove(path)

    def _problem(self, text: str):
        """Tell the window (once per kind of problem) that a reply couldn't be heard."""
        if not text or text in self._told:
            return
        self._told.add(text)
        if self.on_problem:
            try:
                self.on_problem(text)
            except Exception:
                pass

    def _count(self, delta: int):
        with self._busy_lock:
            self._busy += delta

    def _warm_up(self):
        path = self._synth("Ready.")
        if path:
            _remove(path)

    def _synth(self, text: str) -> Optional[str]:
        """
        One piece → a wav ready to play:
        Step 1: the words as they should be said (markdown out, units written out)
        Step 2: Piper, with the chosen expression (Settings › Voice)
        Step 3: polished — trimmed, even loudness, soft edges, a natural pause
                after it, and the harsh top end softened if that's on
        """
        from core.ai.reply_format import tame_caps
        text = tame_caps(text, min_words=1)       # a whole sentence in capitals isn't a shout; "SCIENCE!" is
        loud = polish.shout_level(text)          # read before the capitals become plain words
        text = polish.speech_text(clean_for_speech(text))
        if not text or not self._active_voice:
            return None
        fd, path = tempfile.mkstemp(suffix=".wav", prefix="prometheus_tts_")
        os.close(fd)
        expression = getattr(self.config, "tts_expression", "steady") or "steady"
        rate, silence, pauses, lead = self.config.tts_rate, None, None, 0.0
        # A character's own way of speaking (core/voice/personas.DELIVERY): pace, how even, pauses
        d = self._delivery()
        if d:
            rate = (rate or 1.0) * d["rate"]
            extra = polish.EXPRESSION.get(expression, (1.0, 1.0))
            expression = (round(d["expression"][0] * extra[0], 3), round(d["expression"][1] * extra[1], 3))
            silence = d["sentence"]
            pauses = {"sentence": d["sentence"], "comma": d["comma"], "none": polish.PAUSE_AFTER["none"]}
            if d.get("before_warning") and re.match(r"(?i)\s*(warning|caution|danger|alert)\b", text):
                lead = d["before_warning"]
        try:
            ok = self._piper.synth(text, self._active_voice, rate, path, expression, silence)
        except Exception:
            ok = False
        if ok and os.path.getsize(path) > 44:
            polish.polish_file(path, smooth=getattr(self.config, "tts_smooth", True), ends=polish.end_kind(text),
                               sound=getattr(self.config, "tts_sound", "") or None, pauses=pauses, lead=lead,
                               loud=loud)
            return path
        _remove(path)
        return None

    def _delivery(self):
        """The speaking character's delivery, or None (no character, own words, or switched off)."""
        if not getattr(self.config, "tts_character_delivery", True):
            return None
        from core.voice.personas import delivery
        return delivery(getattr(self.config, "assistant_persona", "") or "")

    def _play(self, path: str, gen: int):
        """Play a wav file, returning early if stop() is called."""
        device = getattr(self.config, "tts_output", "") or ""
        if device:
            self._problem(play_with_sounddevice(path, device, lambda: gen != self._generation))
            return
        if sys.platform == "win32":
            self._play_windows(path, gen)
            return

        # Linux / macOS: first player that exists
        for player in ["aplay", "paplay", "afplay", "mpg123"]:
            try:
                self._player = subprocess.Popen(
                    [player, path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except FileNotFoundError:
                continue
            except Exception:
                return
            try:
                self._player.wait(timeout=60)
            except subprocess.TimeoutExpired:
                self._player.kill()
            finally:
                self._player = None
            return

    def _play_windows(self, path: str, gen: int):
        """Windows has no aplay — use the built-in winsound, polled so stop() works."""
        import winsound
        try:
            with wave.open(path, "rb") as w:
                seconds = w.getnframes() / float(w.getframerate() or 1)
        except Exception:
            seconds = 10.0
        try:
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception as e:
            # "Failed to play sound" (e.g. a virtual default device that isn't running):
            # the same file through sounddevice, and say so once if that fails too
            second = play_with_sounddevice(path, "", lambda: gen != self._generation)
            self._problem(f"Windows couldn't play it ({e}); {second}" if second else "")
            return
        end = time.time() + seconds
        while time.time() < end:
            if gen != self._generation:
                winsound.PlaySound(None, 0)      # stop the current sound
                return
            time.sleep(0.02)

    # ── Token streaming interface ──────────────────────────────────────────

    def on_token(self, token: str):
        """Called for each token from LLM stream. Buffers until natural boundary."""
        if not self.available or not self.enabled or not self._active_voice or self._muted:
            return

        self._token_buffer += token

        if self._should_speak(self._token_buffer):
            text, held = self._without_stock_ending(self._token_buffer)
            self._token_buffer = held           # "What do you think?" waits: said only if more follows
            if text:
                self._pieces_this_reply += 1
                self._speak_queue.put((self._generation, text))

    def flush(self):
        """Speak any remaining buffered text (end of a reply)."""
        if self._muted:                         # this reply was hushed; the next one speaks
            self._muted = False
            self._token_buffer = ""
            self._pieces_this_reply = 0
            return
        text, _ = self._without_stock_ending(self._token_buffer)    # a stock last line isn't said
        if text:
            self._speak_queue.put((self._generation, text))
        self._token_buffer = ""
        self._pieces_this_reply = 0

    @staticmethod
    def _without_stock_ending(buffer: str):
        """
        (what to say now, what to hold back): a stock closing line at the end
        ("What do you think?", "Go on.") is held back — the chat drops it when
        the reply ends, but the voice had already said it (owner, 2026-12-11:
        "the voice model also adds on what do you think right after each time").
        """
        from core.ai.llm_bounds import stock_ending_at
        at = stock_ending_at(buffer)
        if at is None:
            return buffer.strip(), ""
        return buffer[:at].strip().rstrip("—–,;:").strip(), buffer[at:]

    def _should_speak(self, buffer: str) -> bool:
        """
        Where to cut the stream into pieces for Piper.

        Whole sentences sound natural — Piper says each piece as a complete
        utterance, so cutting at "and"/commas made odd pauses mid-thought.
          - the FIRST piece of a reply may end at a comma after ~25 characters,
            or at its first full stop, so the voice starts quickly
          - after that, pieces are two sentences or ~140 characters: each piece
            starts its tune afresh, so one sentence at a time sounded like a list
            being read out (owner, 2026-12-09: "less robotic"). But if the voice
            has nothing left to say, a single sentence goes at once — no gaps
          - a very long sentence (220+ characters) is cut at a comma or space
        """
        stripped = buffer.strip()
        if not stripped:
            return False
        # "3." in "3.5" or "e.g." mid-sentence: wait for the space after it
        if re.search(r'[.!?]["\')\]]?\s+$', buffer) and len(stripped) > 3:
            if self._pieces_this_reply == 0:
                return True
            sentences = len(re.findall(r'[.!?]["\')\]]?\s+', buffer))
            return sentences >= 2 or len(stripped) >= 140 or not self.is_speaking()
        if re.search(r'\n\s*$', buffer) and len(stripped) > 3:   # end of a line/bullet
            return True
        if self._pieces_this_reply == 0 and re.search(r'[,;:]\s+$', buffer) and len(stripped) > 25:
            return True
        if len(stripped) > 220 and re.search(r'[,;:]?\s+$', buffer):
            return True
        return False

    # ── Voice switching ────────────────────────────────────────────────────

    def set_voice(self, name: str) -> bool:
        """
        Switch to a different voice by character name.
        Returns True if voice found and switched.
        """
        voice = self.voice_manager.get(name)
        if voice:
            self._active_voice = voice
            self.config.tts_voice = name
            self._ensure_running()
            return True
        return False

    def refresh(self):
        """
        Settings changed: speech on or off, the voice, Piper found since —
        all take effect now. (Owner, 2026-12-10: "i have to close and reopen
        the app to get tts to work" — switching speech on in Settings only
        changed the saved setting; the engine read it once, at start.)
        """
        self.enabled = bool(getattr(self.config, "voice_enabled", True))
        if not self.available:
            self.voice_manager = VoiceManager()          # installed since (Settings › This copy)
            self._piper = _PiperProcess(self.voice_manager)
            self.available = self.voice_manager.piper_available()
        wanted = getattr(self.config, "tts_voice", "")
        if not self._active_voice or (wanted and self._active_voice.name != wanted):
            self._active_voice = self._resolve_voice(wanted)
        if not self.enabled:
            self.stop()
        self._ensure_running()

    def _ensure_running(self):
        """Start the synth and player threads if speech can work and they aren't running."""
        alive = self._worker_thread is not None and self._worker_thread.is_alive()
        if self.available and self.enabled and self._active_voice and not alive:
            self._start_worker()

    def current_voice_name(self) -> str:
        return self._active_voice.name if self._active_voice else "None"

    def available_voices(self):
        return self.voice_manager.all_voices()

    # ── Control ────────────────────────────────────────────────────────────

    def is_speaking(self) -> bool:
        """True while anything is queued, being made, or playing (drives the stop button)."""
        queued = [item for item in list(self._speak_queue.queue) if item and item[1] is not None]
        return bool(queued) or not self._play_queue.empty() or self._busy > 0

    def stop(self):
        """Stop all speech immediately."""
        while not self._speak_queue.empty():
            try:
                self._speak_queue.get_nowait()
            except queue.Empty:
                break
        while not self._play_queue.empty():
            try:
                _remove(self._play_queue.get_nowait()[1])
            except (queue.Empty, TypeError):
                break
        self._token_buffer = ""
        self._pieces_this_reply = 0
        self._muted = False
        # Drop anything queued or being synthesised, and cut the current sound.
        # Only Prometheus's own player is stopped (pkill used to stop every
        # aplay on the machine).
        self._generation += 1
        player = self._player
        if player and player.poll() is None:
            try:
                player.terminate()
            except Exception:
                pass

    def begin_reply(self):
        """A new reply is starting — speak it, even if the last one was hushed."""
        self._muted = False
        self._token_buffer = ""
        self._pieces_this_reply = 0

    def hush(self, reply_still_coming: bool):
        """Stop speaking button: cut the voice, and stay quiet for the rest of this reply."""
        self.stop()
        self._muted = reply_still_coming

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        self._ensure_running()

    def shutdown(self):
        self._stop_event.set()
        self._speak_queue.put(None)
        self._play_queue.put(None)
        self._piper.close()


def _remove(path: str):
    try:
        os.unlink(path)
    except OSError:
        pass
