# ⚡ PROMETHEUS
### A Complete Offline AI Companion for Survival, Rebuilding, and Human Connection

> *"The sum of everything a human needs to know to go from nothing to thriving civilization."*

**Completely offline. Completely unlimited. Forever free.**
No internet. No API keys. No subscription. No data leaving your device.
No token limits. No rate limits. No telemetry. No servers. Ever.

---

## What Prometheus Is

A self-contained AI assistant that works when everything else fails. Built for one purpose: if modern infrastructure collapses, this device and this software should be enough to keep you alive, sane, and capable of rebuilding.

- **Talks to you** — voice input and output, feels like a companion not a manual
- **Knows everything** — survival, medicine, electronics, navigation, agriculture, chemistry, rebuilding civilisation from scratch
- **Remembers you** — persistent memory across sessions, knows your name, your situation, your progress, your day count
- **Multiple focused tabs** — Survival, Medical, Electronics, Navigation, Farm, Build, Chemistry, Companion
- **Quick help** — step-by-step emergency guides that work without the AI, and 16 one-tap questions
- **Situation Assessment** — 5 questions, immediate prioritised action list on first run
- **Skill Tree** — full civilisation rebuild tracker, 55 skills across 8 stages
- **Personal documents** — add your own PDFs, notes, maps as searchable context
- **Printable reference** — 6-page emergency PDF ready to print and laminate
- **Confident where warranted, honest where uncertain** — confidence scoring on all knowledge
- **Automatic backup** — at most one a day when you close it (none if nothing changed), auto-restores if files corrupt
- **Runs on anything** — laptop, Raspberry Pi, old Android phone
- **Powers from sunlight** — 5W solar panel sufficient for Raspberry Pi

---

## What it needs (estimates)

| | Minimum | Recommended |
|---|---|---|
| **Memory (RAM)** | 8 GB | 16 GB |
| **Processor** | 4 cores, 64-bit, AVX2 (most CPUs from ~2015) | 6–8 cores, recent |
| **Graphics** | none — the models run on the processor, slower | NVIDIA with 6 GB+ video memory (RTX 2060 / 3050 or newer) |
| **Storage** | 16 GB free (the portable folder is ~13 GB; ~28 GB with the 1-million-article Wikipedia) | an SSD, or a USB 3 stick / card |
| **System** | Windows 10/11 64-bit or Linux | same |

In use it takes about 4.5–5.5 GB of memory: the speaker (~2 GB) and the
librarian (~1 GB), library search (0.5–1 GB), the window and voice (~0.6 GB).
Both models fit in about 3 GB of video memory, so even a 4 GB card makes
replies start almost at once; on a processor alone expect the reply to start
after a second or two and then write at roughly 10–20 words a second.

## Quick Start

The folder looks like this — **double-click `Prometheus.exe` to start**:
```
prometheus/
├── Prometheus.exe     start it (Windows)
├── prometheus.sh      start it (Linux / macOS / Raspberry Pi)
├── README.md
└── app/               everything else: code, models, books, settings, Python
```
The commands in this README are run **inside `app`** (`cd app` first).

### From the download page (the easy way)
1. Download `Prometheus-<version>.zip` and unzip it anywhere — a USB stick is fine. If there's
   a library zip (`Prometheus-Library-<date>.zip`), put it beside the unzipped folder.
2. Double-click `Prometheus.exe`. The first time it opens **Set up Prometheus**: a checklist of
   what this copy doesn't have yet — first **Prometheus itself, the latest version** (a copy from
   a release zip is made updatable — no git needed — and the newer version goes in at the
   restart; after that it checks once a day by itself), then the library zip it found beside
   it, Ollama and the models
   (needed to chat), voice, maps, Wikipedia — each with its size, and the free space on the
   drive. The AI, voice, maps and the library are ticked; the million-article Wikipedia isn't.
3. Press **Set up**. Each part downloads one after another and carries on if the connection
   drops; anything that needs the internet is skipped (with a note) when there's none. Then
   **Restart Prometheus**. From then on it works offline.
   *Skip for now* opens the app as it is; Settings › Updates › **Open setup** brings the
   checklist back. Windows may say "Windows protected your PC" the first time (the program
   isn't signed): More info › Run anyway.

A library zip brought in this way arrives ready: the books, their page pictures and the word
search the other computer already made — nothing is read again. A copy that already has
books of its own only adds the new ones (and reads those).

**Making the download (for whoever hands Prometheus out):** double-click `app\make_release.bat`.
It asks whether to add your library (and the meaning search) and Wikipedia, makes the zips and
opens the folder they're in. It needs no git installed (it reads the copy with dulwich). Or:
```bash
python tools/make_release.py                      # Prometheus-<version>.zip (code + portable Python)
python tools/make_release.py --library            # + Prometheus-Library-<date>.zip (your books)
python tools/make_release.py --wikipedia          # + Prometheus-Wikipedia-<date>.zip
python tools/make_release.py --library --vectors  # the library zip carries the meaning search too
```
They land in `app/dist/release/` with `SHA256SUMS.txt`. The app zip holds only what's in git —
never your books, chats, memory, models, maps or voices — plus the portable Python if this copy
has one (`make_portable.py --only python`; then a Windows computer needs nothing installed).
Your books go in the library zip only if you make one: check you may share them. GitHub
Releases takes files up to 2 GB each; a bigger library or Wikipedia zip needs other hosting.

### Fastest — one script does it all
```bash
# Windows: double-click app\setup.bat
# Linux / macOS / Raspberry Pi:
bash app/setup.sh
```
Both scripts check Python 3.9+ and pip, check for Ollama (Windows opens the
download page, Linux/macOS installs it), pull the default model (LFM2.5 1.2B Instruct), install
requirements, index the knowledge base, then offer to launch.
Downloading the full source library (`tools/bootstrap.py`, ~2GB) stays a separate step.

Or step by step:

### 1. Install Ollama
```bash
# Linux/Mac
curl -fsSL https://ollama.ai/install.sh | sh

# Windows: download installer from https://ollama.ai
```

### 2. Get the AI model (default: LFM2.5 1.2B Instruct, ~730 MB)
The model is kept in `prometheus/models`, so the whole app is one folder you
can copy or back up. Downloads straight there:
```bash
python -m core.ai.ollama_local --pull hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest
```
Already pulled it with plain `ollama pull`? Move it in instead (no download;
every file is checked, then the old copy is removed):
```bash
python -m core.ai.ollama_local --move
```

### 3. Install Python dependencies
```bash
python -m pip install -r requirements.txt   # "python -m" installs into the Python that runs Prometheus
```

### 4. Download all source materials (one time, needs internet)
```bash
python tools/bootstrap.py
```
Downloads ~1.9GB–1GB of public domain survival manuals, medical references,
and practical guides. Self-deletes after completion.

### 5. Index the knowledge base
```bash
python tools/ingest.py
```
Processes all downloaded sources into the searchable vector database.
Takes 10–30 minutes on first run. Subsequent runs only process new files.

### 6. Run Prometheus
```bash
# Start Ollama (if not already running as a service)
ollama serve &

# Launch Prometheus — or double-click Prometheus.exe
python main.py
```

---

## Where things live

```
prometheus/
├── Prometheus.exe, prometheus.sh            start it
├── Stop and eject.bat                       close it and everything it started, then eject the USB
└── app/
├── main.py                                  what both of those run
├── setup.bat, setup.sh, debug_run.bat       first-time setup / a run with a saved log
├── ollama.bat                              the ollama command on the folder's copy and models
├── stop_all.bat, stop_all.sh               stop everything running from this folder (no eject)
├── tools/        commands you run: ingest (library), setup_voice, make_portable,
│                 bootstrap (downloads), bootstrap_map, generate_reference,
│                 build_exe (Prometheus.exe), build_apk, move_into_app,
│                 remove_old_layout
├── core/
│   ├── ai/       the two models and how they're prompted (llm, librarian, tone…)
│   ├── answers/  how each reply is decided (pipeline, gates, tracer, eval)
│   ├── library/  search: books, Wikipedia, Obsidian notes
│   ├── you/      memory, what it knows about you, chats, backups
│   ├── voice/    speaking (Piper) and listening (Whisper)
│   ├── app/      settings, paths, phone/desktop, map, messages
│   ├── hub/      the Hub (server, client, walkie-talkie), its addresses and QR code (qr.py)
│   └── training/ working things out from first principles
├── ui/
│   ├── chat/     the conversation, message box, menu, chats list
│   ├── panels/   Info, Review, Search, Quick help
│   ├── dialogs/  Settings, Situation check, Skills, Map, documents, developer panel
│   └── main_window.py, style.qss (the whole look)
├── phone/      the phone app (Qt Quick): main.py, bridge.py, qml/ (App, Scanner, PhotoPicker), themes.json, buildozer.spec
├── packaging/android/   the Android build kit (WSL scripts, p4a hook, recipes, launcher icons)
├── tests/
└── assets/ knowledge_base/ memory/ models/ voices/   (+ ollama/ piper/ runtime/ once made portable)
```

**Coming from the old layout** (main.py at the top)? Unzip the update, then
run once from the prometheus folder:
```bash
python app\tools\move_into_app.py --check   # list what it will do
python app\tools\move_into_app.py
```
It moves everything at the top into `app\` — models, Ollama, the portable
Python, voices, memory, your books (instant on one drive, even for GB) — and
deletes old copies of files the update replaced. `.git`, a `.venv` and
`prometheus_setup` stay where they are. In git, `git add -A` records it as moves.

## Moving Prometheus to another computer

One command gathers everything into the `app` folder, so you can copy
the folder to another computer (same system, e.g. Windows → Windows) and run it:

```bash
python tools/make_portable.py            # gather everything in
python tools/make_portable.py --check    # just list what's still outside
python tools/make_portable.py --only ollama   # one step: models, ollama, voice, python, launchers
```

| What | Where it goes |
|------|---------------|
| Both AI models (speaker + librarian) | `models\` (moved, not re-downloaded) |
| The Ollama program (with its GPU libraries) | `ollama\` — Prometheus uses this copy first |
| Piper (with its speech data) and the Whisper model | `piper\`, `models\whisper\` (your voices are already in `voices\`) |
| Python and every package (Windows) | `runtime\python\` — Python's official portable build, downloaded once |
| Python packages (Linux/macOS) | `wheels\` — installed offline on first start |

Your chats, memory, settings, library and its search index are already inside
and don't depend on where the folder is. On the new computer just double-click
**`Prometheus.exe`** (or run `./prometheus.sh`) — no installing. `setup.bat` and
`debug_run.bat` use the folder's Python too. Expect the folder to be several GB.
(The portable Python only looks in the folders its `python313._pth` file lists;
`make_portable` adds the app folder there, and `setup.bat`, `ollama.bat` and
`debug_run.bat` check it every time with `tools\make_portable.py --fix-runtime`
— without it a copy made earlier stops with "No module named 'core'".)

**Size.** It's meant for a 64 GB SD card or USB stick (about 56 GB as Windows
counts it) — the 1-million-article Wikipedia alone is ~25 GB. `make_portable`
ends by listing **where the space goes** (the biggest folders, and inside
`knowledge_base`, `models` and `map`) and checking it fits; to see just that:
`python tools/make_portable.py --check`. `--card 16` / `32` / `128` checks
against another size, and the check suggests the card size that would fit. The largest is usually `ollama\`:
Ollama brings graphics-card libraries for both NVIDIA and AMD so the folder
works on any PC; the sizes are listed. If you know which card it'll run on,
`python tools/make_portable.py --gpu nvidia` (or `amd`, `intel`) keeps only that
one's — other cards then fall back to the slower Vulkan or CPU versions, which
are always kept. Running it again finishes anything left half-done (for
example the Python packages after a dropped connection).

**The portable Python's packages** go in this order: what the window needs
(PySide6, requests, numpy) first, then every other package on its own — one
that won't install is named with what you'd be missing (e.g. voice input), and
the rest still go in. A package only counts if it's in `runtime\python`
itself: one this PC's own Python has doesn't count, because it won't be on
the next computer. (Run from the Microsoft Store Python, the first version
saw the Store's packages, installed nothing and said "ready" at 36 MB.)
Prometheus started from the stick also ignores this PC's per-user packages. Format the stick
exFAT (FAT32 can't hold files over 4 GB).

Not copied: an Obsidian vault elsewhere (copy it and set it again in
Settings → Obsidian), and `prometheus_setup` (downloads and sources — the app
doesn't need it).

## Voice Setup (Optional — Highly Recommended)

Voice changes the experience from tool to companion. **Settings › Voice** sets
it up with buttons — no command to type:
- **Set up voice input** installs the speech recogniser and downloads its model
  (tiny ≈ 75 MB, once), then loads it — the mic button works straight away,
  no restart. Clicking the mic before it's set up takes you to this button.
- **Set up spoken replies** (shown while Piper isn't there) fetches Piper and
  checks the voices.

Or the command (`setup.bat`/`setup.sh` run it too):
```bash
python tools/setup_voice.py            # install what's missing, then test
python tools/setup_voice.py --check    # only report, no downloads
```
1. Installs **faster-whisper** (listening) and **sounddevice** (microphone)
   into the Python you ran it with.
2. Downloads the Whisper model into `models/whisper/` (tiny ≈ 75 MB, once;
   offline after).
3. Finds **Piper** (speaking), or downloads the release program into
   `prometheus/piper/`. It also looks on your PATH, in `prometheus_setup/`,
   and at `PROMETHEUS_PIPER`. (`piper-master` is Piper's source code and
   can't speak.)
4. Checks `voices/`: one folder per voice, each with the model and its config.
   If it's empty, it copies voices it finds in `prometheus_setup/`.
   ```
   voices/
   ├── Vasco/   en_GB-…-medium.onnx  +  en_GB-…-medium.onnx.json
   └── Data/    en_US-…-medium.onnx  +  en_US-…-medium.onnx.json
   ```
   The folder name is the voice name shown in ⚙ Settings. More voices:
   https://huggingface.co/rhasspy/piper-voices
5. **Tests it end to end:** Piper says a sentence and Whisper writes down
   what it heard (some character voices are hard for Whisper to make out —
   that's only a note).
6. **Plays a test sentence out loud**, made and played exactly the way replies
   are (with the voice and speed Settings use), and names the device the
   sound goes to. Heard nothing? Pick the speakers you're using in
   **Settings › Voice › Play through** (it lists them when playing fails).
   (Not when it's run from Settings › This copy.)
7. Lists your microphones (the default, and each one once).

At the end it names what isn't working yet.

If something's missing it says exactly what to do (e.g. the Visual C++
Redistributable on Windows, `libportaudio2` on Linux, or a Python version
faster-whisper doesn't support yet).

**Speakers.** Settings › Voice › *Play through* picks which speakers replies
are spoken through ("Windows default" unless you choose). If Windows' own
player can't play to the default (it said "Failed to play sound" on a laptop
with SteelSeries Sonar), the reply goes through sounddevice instead — the
same library the microphone uses — and if that fails too the chat says why,
once.
- **Refresh** (the circular arrow beside *Play through*) looks for speakers
  again. Speakers or a headset plugged in after Prometheus started weren't
  listed before. A chosen speaker that seems missing is also looked for again
  by itself before it gives up.
- **Test** says a sentence in the chosen voice through the chosen speakers,
  straight away. If nothing plays, the line under it says what to try.
- Switching speech on, changing the voice, or a Piper installed from
  Settings › This copy takes effect at once — it used to need Prometheus closed
  and opened again (speech read the setting once, at start).

**How speech plays:** one Piper process stays loaded for the whole session,
replies are spoken in whole sentences, and the next sentence is made while
the current one plays, so there are no gaps. The first piece can end at a
comma so the voice starts quickly. Markdown (`**`, `#`, bullets) isn't read
out. Playback uses Windows' built-in sound on Windows, and `aplay`/`paplay`
(Linux) or `afplay` (macOS) elsewhere.

**Less robotic, same voices.** Your Piper voices (the character voices too)
are left exactly as they are; what changed is how they're fed and joined
(`core/voice/polish.py`):
- **Longer pieces:** after the first quick piece, Piper gets two sentences at
  a time while the voice is busy. Each piece starts its tune afresh, so one
  sentence at a time sounded like a list being read out. If the voice has
  nothing left to say, a single sentence goes at once, so there are no gaps.
- **Even pauses and loudness:** measured on two real Piper voices, the gaps
  between sentences were 0.55–0.72 s of uneven dead air; now a steady 0.32 s
  (shorter after a comma). Loudness jumped up to 4.2 dB from one sentence to
  the next; now 0.2–1.6 dB. Each piece also fades in and out.
- **Years are read as people say them:** "in 1963" is "nineteen sixty-three"
  (not "one thousand nine hundred and sixty-three"), "the 1960s", "2005" is
  "two thousand and five", "December 2026" is "twenty twenty-six", and
  "1939–1945" is "nineteen thirty-nine to nineteen forty-five". Amounts stay
  as numbers ("1963 metres", "1500 people").
- **Words it would stumble on are written out:** "20-25 cm" is read as "20 to
  25 centimetres", "60°C" as "60 degrees Celsius", "e.g." as "for example",
  "~2 L" as "about 2 litres". Brackets become pauses, and emoji are dropped.
  Whisper listening to the same reply misheard fewer words this way (one
  voice went from 7.8 % to about 5 %).
- **Voice sound** (Settings › Voice), a studio vocal chain on every piece.
  The voice itself is unchanged.
  - **Studio** (default), in a studio's order:
    1. an 80 Hz high-pass (no rumble)
    2. a gentle noise gate for the hiss between words (before compression, so
       it isn't lifted)
    3. EQ: −2.5 dB around 300 Hz (less boxy), +2 dB around 3.5 kHz (presence)
    4. compression: 2.5:1, 15 ms attack so word starts keep their bite,
       120 ms release
    5. a de-esser that softens "s"/"sh" only where they happen
    6. a touch of warmth
    7. loudness normalised to −16 LUFS (the podcast standard, measured the
       BS.1770 way)
    8. a −1 dB peak limiter

    Measured: about 4–5 dB more presence, 3 dB less sibilance and steady
    loudness. Clarity to a speech recogniser stayed about the same (within a
    word or two out of 86), so the difference is tone, for your ears.
  - **Clean:** only the softer top end.
  - **Plain:** as Piper makes it, still trimmed, levelled and evenly spaced.
  - There's no "air" boost above 10 kHz: Piper's voices stop at 11 kHz, so
    there's nothing up there to lift. A small-room reverb was tried and taken
    out (not wanted).
- **Expression** (Settings › Voice): *the voice's own* (default) or *Livelier*.
  Livelier turns up Piper's own variation settings. Measured over 24
  recordings, it added only 3–7 % to the pitch range and made one voice a
  little harder to catch, so it's off unless you prefer it (a character voice
  may take it better).

**Talking to it**

| Do | What happens |
|----|-------------|
| **Hold the send button** ➤ | It listens while you hold (the button turns red ●). Let go and what you said is sent |
| **Click the 🎤** | Voice conversation: it listens (🎤 turns red), sends when you pause, speaks the reply, then listens again. Click 🎤 again to end it |
| **While it's talking** | The 🎤 becomes a **black square**: click it to stop the voice (the reply text still finishes) |
| **Talk over it** (in a voice conversation) | It stops talking and listens. While it's talking you need to be clearly louder than its voice for a moment, so its own sound from your speakers doesn't count. Headphones make this most reliable |
| **Escape / the stop button** | Stops the voice and the reply, and ends a voice conversation |

It decides you've finished when you've been quiet for about a second. The
first third of a second sets the room's noise level, so a fan or traffic
doesn't count as talking.

**Hands-free: call it by name.** Settings › Voice › *Listen for its name*
(off by default). It then listens all the time and answers only when you use
its name — whatever the assistant is called right now (Settings › Assistant,
or the voice's own name: "Vasco, how do I purify water?", "Hey Data, what's in
the sky tonight?", "where's north, Prometheus?").
- Just the name ("Vasco?") → it says "Yes?" and takes what you say in the next
  10 seconds.
- Talk about it ("I called it Vasco because…") and it stays quiet: the name has
  to come first (after "hey"/"ok"…) or last in a question.
- Whisper misspells names ("Promethius", "Prome theus"); close spellings count.
- While it's talking, its own voice coming back through the microphone is
  ignored; say its name to cut in ("Vasco, stop" just stops it).
- Everything stays on this computer, like the rest of the voice.

**Whisper model size** (Settings → Voice → Whisper model) — the listening
model, not the voice:

| Size | Download | Speed on a CPU | Accuracy |
|------|----------|----------------|----------|
| tiny | ~75 MB | fastest (well under a second for a short sentence) | fine for clear speech in a quiet room; trips on accents, noise, names |
| base | ~145 MB | about 2× slower than tiny | noticeably fewer mistakes — the best all-round pick |
| small | ~485 MB | about 4× slower than base | good with accents and background noise |
| medium | ~1.5 GB | slow on a CPU (several seconds) | best, but too slow to feel like a conversation without a GPU |

After changing it, press **Set up again** next to Voice input (or run
`python tools/setup_voice.py`) once to download that size for offline use.

Voice input works once speech recognition has loaded; hover the 🎤 to see why
if it doesn't.

---

## App icon
Save the icon as **`assets/icon.png`** (square, 512×512 or larger). It's
used for the window and taskbar, next to the name in the header, the Windows
`Prometheus.exe` (`tools/build_exe.py` makes `icon.ico` from it) and the
Android app icon and launch screen.

## Building Executables

### Prometheus.exe (Windows)
`Prometheus.exe` is a small launcher (about 60 KB) with your icon. It starts
the app from `app\` with the folder's own Python if it has one
(`app\runtime\python`), otherwise the Python on the computer — no console
window. If the app stops while starting (packages not installed yet, say), it
offers to run it again in debug mode. Hold **Shift** while opening it for a
debug run any time.

It's committed, so you don't build it. After changing the icon or the
launcher (`tools/launcher/`), rebuild it with MinGW-w64 installed:
```bash
python tools/build_exe.py
```
Why not the whole app in one .exe: a one-file exe unpacks itself on every
start — with the models and library that's ~10 GB each time (and over ~4 GB
it doesn't work at all). The launcher starts the app in place instead.

Windows may show "Windows protected your PC" the first time (the exe isn't
signed): **More info → Run anyway**.

### The phone app (Android)
The phone runs a small app of its own — **Chat**, **Walkie** and **Settings** — that
uses the laptop (the Hub, see *Phone and Hub* below) over WiFi — or over the internet
with Tailscale. The AI, the books and the chats stay on the laptop, so the phone needs
no models and works on any Android phone from the last ten years (arm64). The APK is
about 40 MB, plus Qt's camera and video libraries for the QR scanner.

- **Chat:** pick a section, ask; the answer arrives as it's written. The chat is the
  Hub's own — it shows up on the laptop too — and the phone carries on the same chat
  until *New chat*.
- **Walkie:** the same terminal as the laptop's — `[name]> text`, the spinner while
  the laptop is typing, their messages typed out. A message sent while the Hub is
  away waits on the phone ("waiting to send") and goes as soon as it's back.
- **Settings › Scan the Hub's code:** point the camera at the QR code on the laptop
  (Settings › Phone and Hub) and it fills in everything — every address, the port and
  the token — and connects. Android asks once whether Prometheus may use the camera.
  No camera, or it isn't allowed? *From a photo* reads the code from a picture or a
  screenshot (a big photo is read at a bigger size if the code is small in it). Or use
  the **Hub link** — the code's text written out, starting `prometheus://hub`: on the
  laptop press *Copy the Hub link*, send it to yourself in any app, copy it on the phone,
  then *Paste the Hub link*. Or type the address, port and token by hand.
  Also your name, and the theme — the same themes as the laptop. The launcher icon
  follows the theme (it switches when you leave the app).
- **How it looks (2026-12-15 rework):** cards on every page; the main button on each screen
  is drawn in the theme's own fill so it reads in every theme (light ones too — their menus
  and dialogs are light now); the box you type in grows to four lines, Enter sends; answers
  show their formatting (bold, lists) and arrive smoothly; **press and hold** a message to
  copy it; a dot on **Walkie** when the laptop texted while you were elsewhere; Android's
  back button closes the scanner, then goes back to Chat, then leaves; the keyboard pushes
  the box up instead of covering it. Settings: *The Hub* (scan, photo, paste, find), *Type it
  in instead* (folded away once a code has filled it), *You* (name, theme), *Away from home*.
- **The top line:** a dot and "Connected to Hub (192.168.1.20:8080)" (or "… · over the
  internet"), or "Hub offline. Working locally." — sums still work on the phone then.
- **Home and away:** the phone keeps every address from the code. When the one it was
  using stops answering, it tries the others and stays on the one that answers — WiFi
  at home, Tailscale when you're out.
- **Another network (this phone's hotspot, a friend's WiFi):** the laptop gets a new
  address there. The Hub says where it is on every network it's on (a small broadcast every
  2 seconds — its name and port, never the token), and the phone listens; when none of the
  saved addresses answer it tries the Hub it heard, then looks address by address on the
  network it's on — including the hotspot it's hosting — for a Hub that takes its token,
  and remembers it (*Find the Hub on this network* does it straight away). It never looks
  on mobile data or a VPN, and waits longer between looks while there's nothing to find
  (30 s, then up to 5 minutes).

**Building it** (on the build computer, Windows with WSL — the whole kit is in
`app/packaging/android/`, step by step in `app/docs/android_build.md`):
1. once: double-click `app\packaging\android\first_time_setup.bat` (WSL, Python
   3.11, Java 17, the Android SDK and NDK, the PySide6 Android wheels, the Qt jars)
2. each time: double-click `app\packaging\android\clean_build_android.bat` —
   about 20–40 minutes the first time, a few minutes after that.
   It ends with `app\dist\Prometheus.apk`: copy it to the phone and tap it.

Keep `~/.android/debug.keystore` (in WSL) safe: a phone only updates the app from
an APK signed with the same key.

---

## Wikipedia (Optional)

### The big one: 1 million English articles (recommended)
```bash
python tools/ingest.py --download-wikipedia-full
```
- Downloads the full English Wikipedia once (about 27 GB, into
  `prometheus_setup/`; resumes if cut off, checked against Wikimedia's checksum).
  Have about 45 GB free while it builds (the download + the result).
- Keeps the **1,000,000 most linked-to articles** — the things people actually
  know about, from Titanfall 2 and BT-7274 to every country, film and band you'd
  ask about. Disambiguation pages, talk pages and "References/See also"
  sections are left out; very long articles are kept to 5,000 words.
- Redirects become other names for the article: "BT-7274" finds *Titanfall 2*.
- Everything goes into one file, `knowledge_base/wikipedia_full.sqlite`
  (**about 15 GB** — measured on 500 random pieces of the real dump: the top
  million average ~1,400–1,850 words each, 13–18 GB in all), with full-text
  search built in. All 6.7 million articles would be ~31 GB.
- Takes an hour or more, once, using every CPU core but one (a 300 MB slice
  of the real dump: 8,000 articles in 79 s on 4 cores). **You can stop it and
  run the same command again — it carries on where it stopped.**
- Afterwards the 27 GB download can be deleted.
- The text is cleaned of wiki markup: picture captions, galleries, `&nbsp;`,
  empty "( ; )" left where pronunciations were are gone; dashes and units stay
  ("1809 – 1865", "100 C"). Checked on real articles (Anarchism, Albedo,
  Abraham Lincoln…): leftovers went from ~40 per article to almost none.
- Searches stay quick: on a 250,000-article test copy built from real
  articles, title lookups took 0.1–12 ms and searches inside articles 30–150 ms.

```bash
python tools/ingest.py --download-wikipedia-full --top 500000      # a smaller one (~10 GB)
python tools/ingest.py --wikipedia-full path/to/enwiki-…-multistream.xml.bz2   # a dump you already have
```
When it's there, chat, the librarian and the Wikipedia section use it instead
of the Simple English files.

### The small one: Simple English (~360 MB download)

Download `simplewiki-latest-pages-articles.xml.bz2` from
https://dumps.wikimedia.org/simplewiki/latest/ (or let Prometheus fetch it),
keep it in `prometheus_setup/`, then **extract** it — a few minutes:

```bash
python tools/ingest.py --wikipedia prometheus_setup/simplewiki-latest-pages-articles.xml.bz2 --extract-only
python tools/ingest.py --download-wikipedia --extract-only     # same, downloading it for you
```

That also builds the **search index** for the Library section (SQLite full-text
search, built in — a minute or two, no AI model), so every article's text is
searchable straight away. For articles you extracted before this existed:

```bash
python tools/ingest.py --wiki-index
```

Indexing for the AI library search as well (`python tools/ingest.py --source
wikipedia`) is optional and takes hours on a CPU. Re-running the extract with a newer dump only
rewrites changed articles and removes deleted ones.

**In chat:** when a message names something with its own article — a film,
show, band, book, person, place — its opening paragraph is given to the model
(by title, in milliseconds), and the reply says *From: Wikipedia — Title*.
"have you seen inception?" finds *Inception (film)*, and "halo the game"
finds *Halo (series)* (a game can be one title or a whole series). Everyday words don't
count: "I watched a movie yesterday" pulls in nothing. Never used in the
Medical tab or for step-by-step/diagnosis questions.

**The Library section** (second in the menu; it was called Search), its
**Search** view: one search over **your books, your notes and Wikipedia**. The
three are searched side by side and each group shows as soon as it's ready;
one search runs at a time (typing more waits for it, and skips what was typed
in between). Results come in groups — *In your books*, *Your notes*,
*Wikipedia* — and each says where it's from ("Edible Wild Plants · p. 12 ·
plants"). Click one to read it:
- a **book** result shows the passage, the page itself as a picture, and
  **Open the book** (opens the PDF in your usual viewer; desktop only)
- a **Wikipedia** result shows the whole article
- **Ask about this** asks the section that reads that book (a plants book →
  Survival), or the chat tab for Wikipedia

Wikipedia finds a title, a name, or words anywhere in an article; exact titles
come first ("plants" finds *Plant*). Book passages that aren't on the subject
are left out. Without Wikipedia set up, books and notes are still searched.

- Only real articles are kept — no talk/user/project pages, redirects or stubs
  under 100 words.
- Keep dumps **outside** `knowledge_base/`: the desktop build copies that folder
  next to the exe. `knowledge_base/wikipedia/` isn't committed.

---

## The map (optional)
One command on a computer with internet fetches everything the offline map
uses; after that it needs none. Re-run it any time — finished parts are
skipped and an interrupted download carries on.

```
python tools/bootstrap_map.py
```

The whole world gets the **same, middling detail** — usable anywhere, not
sharp in one place and coarse everywhere else. `--list` shows what it would
fetch and how big; `--check` shows what's already here. Choices are saved in
`map/map_settings.json`.

| Part | What | Kept on disk | Source |
|---|---|---|---|
| World outlines | land, lakes, rivers, borders, ice — medium and fine detail | 36 MB | Natural Earth v5.1.2 (public domain) |
| Places | every town of 1,000+ people worldwide (172,195) | ~40 MB | GeoNames (CC BY 4.0) |
| Natural landmarks | springs, wells, waterholes, waterfalls, peaks, mountains, passes, caves, glaciers, gorges, volcanoes… worldwide (787,864; hills and streams left out). Downloads GeoNames' 423 MB world file once and keeps only these (`--no-landmarks` to skip) | ~130 MB (measured) | GeoNames (CC BY 4.0) |
| Heights | how high the ground is, whole world, as fine as the card allows: level 8 (~600 m) or 7 (~1.2 km) | ~1.25 / ~0.4 GB | AWS Terrain Tiles (SRTM, GMTED, ETOPO1…) |
| Climate | each month's usual lows, highs and rain at 10′ (~18 km) — the zones are worked out from them | 19 MB | WorldClim 2.1 (Fick & Hijmans 2017, CC BY 4.0) |
| Close-up (optional) | one area: heights to ~30 m, and from OpenStreetMap water points, springs, wells, shelters, streams, roads, tracks, woods | ~30 MB for 40 km | AWS Terrain Tiles, OpenStreetMap (ODbL) |

- `--card 16|32|64|128` — the card it must fit on. The world heights are the
  finest level that still fits with everything else in the folder (models,
  books, Wikipedia…): 8, else 7, else 6. It stops and says what to change if
  even that wouldn't fit (`--force` fetches anyway).
- `--countries IE,GB` adds every named spring, well, stream, peak, pass and
  hut in those countries.
- `--area` (a place name or `LAT,LON`) adds a close-up of one area as well;
  `--radius` is in km (default 40).
- `--world-heights N` / `--local-heights N` override the detail;
  `--no-local`, `--no-climate`, `--all-places` (adds the 1.5 GB world list),
  `--only world,places,heights,local,climate` runs just those parts.
- Heights are packed to about a third of the downloaded size (whole metres,
  sea floor flattened at -450 m so land below sea level is kept). Only tiles
  that touch land are fetched — the map colours heights on land only — so
  level 8 is about 42,000 tiles, not 87,000. Each download thread keeps its
  connection open. Measured here: 146 tiles a second, was 41. Stopping and
  running it again carries on where it stopped. Credits for
  every source are written to `map/CREDITS.txt`. `map/` is never committed.
- The app also carries a 0.22 MB medium-detail world (`assets/map/world_50m.json.gz`)
  so the map can be drawn the moment it opens, before any of this loads, and
  0.6 MB of 1° climate normals (`assets/map/climate_1deg.npz`), so the weather
  below works everywhere from the start. Developers rebuild both with `--pack-builtin`.

**Map** (a page along the top) has a **Flat map / Globe** switch in its left bar. The globe is drawn from the built-in world, so it works before
anything is downloaded; drag to turn it, **click a spot** for the same panel
as the flat map (the flat map marks it too). The wheel or + / − zoom up to 40×;
from 6× the fine outlines replace the built-in ones once the map download has
fetched them (they load in the background the first time).

Switches in the Map page's left bar (kept for next time, both views):
- **Wireframe** — lines only: the coast in amber, lakes and rivers in blue,
  borders dashed, a 15° grid, and on the flat map the heights as contour
  lines (every 1,000 m zoomed out down to every 20 m close in; every fifth
  line brighter, as on a paper map).
- **Heights, Rivers, Lakes, Borders, Ice, Place names, Landmarks** — each on or off.
  Landmarks show from about 25 km across: springs, wells and waterfalls as
  blue dots, peaks and mountains as triangles (named with their height when
  closer in), passes as amber diamonds, caves, gorges and glaciers as squares.
  Tapping a spot lists the nearest ones under **Nearby** ("Carrauntoohil
  (mountain, 1,038 m) — 0.2 km south-west"), always including the nearest
  water; the assistant is told the nearest water and high ground too. Town
  names are towns only.
- **Grid** — latitude and longitude lines with labels.

The flat map repeats every way: drag past the right edge and you're back at
the left, keep going down and you come out at the top.

**The flat map** draws whatever has been downloaded, and the built-in world
until then:
- **Land** coloured by height (lowland → upland → highland, spread so the
  first few hundred metres count most — Wicklow and Kerry show, not just the
  Alps) and shaded with light from the north-west; zoomed in past the
  downloaded detail, heights are blended smoothly rather than in blocks; sea, lakes, rivers,
  ice and borders. The fine 1:10m outlines take over from zoom 5.
- **Place names** — GeoNames once downloaded (springs, wells, peaks and huts
  appear close in), else Natural Earth's towns; bigger places first, never
  two names on top of each other.
- **Your close-up** (zoom 10+): woods, lakes, streams, roads and tracks; from
  zoom 12 the water points, shelters and medical places as coloured dots.
- **Tap** anywhere: the spot is marked, and the panel says the biome (from
  the real climate zone, not a latitude band), its coordinates both ways
  (`53.06806, -4.07611` and `53°04′05″N 4°04′34″W`, with a copy button), the
  ground's height, **today here** (below), water, food and hazards. Buttons:
  *Report weather here*, *This is where I am* (sets your location — the Info
  panel and the assistant use it), *Survive here* (asks Survival with this
  spot's month, frost and daylight in the question) and *Find resources*.
- **Search** a place by name: the exact name comes first, then names starting
  with it; accents don't matter (`sao paulo`), and a country after a comma picks
  between same-named places (`Dublin, US`, `Cork, Ireland`). With the place list
  downloaded (`tools/bootstrap_map.py`) every town of 1,000+ people is there,
  and the natural landmarks (springs, wells, peaks, passes, caves…); without
  it, the ~7,300 towns the map draws. One place by that exact name → it goes
  straight there (closer in for a landmark). Several → a short list under the
  box to pick from, each with what it is and how far away ("Spring — spring ·
  Ireland, 84 km west"); the ones nearest the middle of the map come first.
- **English names.** GeoNames often gives a place its local name first — Irish
  hills came up as "An Da Chich Anann (An Chioch Thoir)" though everyone says
  the Paps. The places download now also reads GeoNames' language-tagged names
  (a 205 MB file, deleted once read; a few MB kept) and shows the English name
  where it really is a different name ("The Paps East", "Errigal Mountain",
  "Snowdon"), keeping spellings of the same name as they are (Carrauntoohil).
  It works worldwide. The local name stays beside it and search finds either
  ("An Earagail" finds Errigal Mountain; results say "The Paps East (An Da Chich
  Anann)"). The close-up map uses OpenStreetMap's English name where it has one.
  Existing copies: Settings › This copy › *English place names* › Download.
- **Coordinates**: type them into the search box instead of a place — decimal
  (`53.068, -4.076`), with letters (`53.068N 4.076W`), degrees-minutes-seconds
  (`53°04'05"N 4°04'34"W`, `53 4 5 N, 4 4 34 W`) or GPS minutes (`53°4.08'N`).
  Hovering over the map shows the coordinates under the pointer.
- **Getting somewhere.** Set where you are (tap your spot, *This is where I
  am*), then tap anywhere: the panel's **From you** line says how far, the
  bearing (true north), roughly how long on foot and how much climb — "7.4 km
  · bearing 145° (south-east) · about 3 h 03 min walking, 942 m up, 48 m
  down" (Naismith's rule: 5 km an hour plus an hour per 600 m of climb, from
  the map's heights every 100 m along the way; rough ground and loads take
  longer). A dashed line on the map joins you to the spot, labelled with the
  distance and bearing.
- **Waypoints**: *Save as a waypoint* on any spot. They show as small flags with
  their names. **Click a flag to pick it** (a ring round its foot): the panel shows
  its name and note, with *Edit waypoint* (name and a note — "stream 50 m north")
  and *Delete waypoint*. **Drag a picked flag to move it**; dragging a flag that
  isn't picked moves the map, so nothing moves by accident. The left bar's
  *Waypoints* lists them nearest first with distance and bearing — pick one to go
  there (that picks it too).
- **Your trail**: every time you set *This is where I am*, that spot joins a
  dotted trail on the map (a PC has no GPS — this is the honest version).
  *Waypoints › Clear your trail* starts it again.
- **Sun compass**: for the spot shown, where the sun is right now (bearing
  and height) on a small dial — turn the dial until its sun points at the real
  sun and its N points north. At night it says how to find north (the Plough
  to the North Star) or south (the Southern Cross) from the stars instead.
- **Grid** (the grid button): lines of latitude and longitude at a round
  spacing for the zoom — 10° down to seconds — labelled along the top and left.
  Remembered next time.
- Drag to move, wheel / + / − / double-click to zoom, arrow keys too. The
  line under the map says what's downloaded and what's missing.
- It's drawn in 256 px tiles on background threads, each in 7–50 ms, so
  moving around never waits — a tile not ready yet shows a coarser one.

### The book reader
Books open inside the app, as pages, like a book: on a computer two pages
side by side (the first page on its own on the right, like a cover), on a
phone one at a time. *Read it* (mind map) and *Read the book* (a book result in
Search, at that page) open it right in the Library; **‹ Library** (or Esc)
goes back.
- Turn pages with ← / →, Page Up / Down, Space, the ‹ › buttons, clicking the
  left or right page, the wheel, or a swipe on a phone. Home / End: first /
  last page. Type a page number to jump.
- **Find in this book**: Enter goes to the next page with the words (they're
  highlighted like a highlighter pen), Shift+Enter the one before; it says
  how many pages have them.
- Ctrl+wheel or − / + to zoom, **Fit** for whole pages again. It opens where
  you left off (memory/reading.json). *Ask about this* asks the section that
  reads the book; the small arrow opens it in another app (computer only).
- PDFs are drawn by PyMuPDF (already used to import books), page by page on a
  background thread, the next pages ahead. Where PyMuPDF isn't available (the
  phone), the page pictures the import saved are shown instead (no text
  search there); .md and .txt guides are set as pages too.

### Weather — offline
There's no forecast without the internet, so Prometheus works from what it
can know, and from what you tell it:
- **The usual for this month**: average low and high and the month's rain or
  snow, from WorldClim's 1970–2000 normals (built-in 1° copy; 10′ once the map
  bootstrap has run), plus the climate zone ("Cfb — oceanic, mild, wet all
  year") and a frost warning when nights usually go below 3 °C.
- **Sun and moon**, worked out from the date: sunrise, sunset, daylight,
  first and last light (civil twilight), the moon's phase; midnight sun and
  polar night are said as such. Accurate to a minute or two. This needs the
  clock to be right — on a Raspberry Pi, fit an RTC module.
- **Reports**: *Report weather here* (Map) or *Report weather* (Info panel):
  sky, rain/snow, wind, a note, and the temperature only if you measured it.
  Reports within 25 km count as "now" for 12 hours and are shown up to 3 days,
  compared with the normal ("3 °C above the usual high"). Delete one from the
  list in the same window. Kept in `memory/weather.sqlite`.
- **Info panel → Today** shows all of this for where you are (set on the Map
  with *This is where I am*).
- **The assistant** gets these lines in Survival, Navigate, Farm and Build,
  and anywhere else when you ask about weather, cold, dark, frost, the moon,
  seasons or planting — marked as averages, not a forecast, and told to ask
  you when nobody has reported today's weather.

On a USB stick: counting the height tiles for the line under the map is done
once in the background and remembered (`map/heights_levels.json`), and place
names and landmarks are looked up on a background thread — the map no longer
waits on the stick (it froze while reading thousands of scattered pieces).

## Knowledge Sources

`tools/bootstrap.py` downloads all of these automatically. All are public domain or explicitly free to reproduce.

### Tier 1 — Critical (Downloaded Automatically)
| Source | Domain Folder | License |
|--------|--------------|---------|
| Where There Is No Doctor | `where_no_doctor/` | Free to reproduce (Hesperian) |
| Where There Is No Dentist | `where_no_dentist/` | Free to reproduce (Hesperian) |
| US Army Survival Manual FM 3-05.70 | `army_fm_3_05_70/` | Public Domain |
| US Army First Aid FM 4-25.11 | `medical/` | Public Domain |
| US Army Field Hygiene FM 21-10 | `medical/` | Public Domain |
| Nuclear War Survival Skills (Kearny) | `nuclear_survival/` | Public Domain |
| US Army Water Supply FM 10-52 | `water_purification/` | Public Domain |

### Tier 2 — Important (Downloaded Automatically)
| Source | Domain Folder | License |
|--------|--------------|---------|
| Practical Blacksmithing Vol 1–3 (1889) | `blacksmithing/` | Public Domain |
| Farm Mechanics (1922) | `farming/` | Public Domain |
| Canning and Preserving (1914) | `food_preservation/` | Public Domain |
| Fermentation and Home Production (1900) | `food_preservation/` | Public Domain |
| Henley's Twentieth Century Formulas (1916) | `chemistry/` | Public Domain |
| Soap Making Past and Present (1908) | `soap_making/` | Public Domain |
| Electricity for the Farm (1915) | `electronics/` | Public Domain |
| American Medicinal Plants (1892) | `plants_temperate/` | Public Domain |
| Edible Wild Plants (1939) | `plants_temperate/` | Public Domain |
| Plumbing and Sanitation (1908) | `build/` | Public Domain |
| Navigation and Nautical Astronomy (1918) | `navigation/` | Public Domain |
| Boy Scout Handbook (1911) | `survival/` | Public Domain |
| Art of Travel — Galton (1872) | `survival/` | Public Domain |
| + 15 more sources | various | Public Domain |

### Pre-Populated Knowledge (No Download Needed)
Included in the repository:

| Folder | Contents |
|--------|---------|
| `scientific_reference/` | 8 files of universal laws and constants — physics, electronics, chemistry, mechanics and materials, navigation, mathematics, computer science, constants. The anchor source for the Training Path. |

Hand-written guides (committed — `.gitignore` keeps every `.md` in a domain
folder and leaves downloaded books out):

| Folder | Contents |
|------|---------|
| `water_purification/` | Ceramic pot filter, bio-sand filter, solar still, SODIS, chemical treatment — full build instructions |
| `emergency_medicine/` | Trauma, bleeding, fractures, burns, shock, wound closure, childbirth, improvised medicines |
| `navigation/` | Polaris method, shadow stick, watch method, Southern Cross, terrain reading, distress signals |
| `soap_making/` | Complete lye extraction from wood ash, saponification process, troubleshooting |
| `food_preservation/` | Lacto-fermentation, vinegar, beer from grain, wine, mead, distillation with full methanol safety guidance |
| `companion/` | Psychology of isolation, Frankl, Stoicism, Camus, grief processing, practical mental health tools |

---

## Adding Your Own Documents

**Library › Personal documents** is the personal document manager.

Drag and drop or pick files — they are indexed and searched automatically
alongside the main knowledge base in every query.

**Supported formats:** PDF, TXT, MD, DOCX, HTML, CSV, JSON, PNG/JPG (OCR requires tesseract)

Good candidates:
- Medical records, prescriptions, allergy information
- Local maps (photographed or scanned)
- Personal notes and guides specific to your location
- Contacts, radio frequencies, local knowledge

Personal documents are stored in `memory/personal_docs/` and indexed
in a separate ChromaDB collection — fully independent from the main library.

---

## Features Reference

### Sections
| Section | Focus |
|-----|-------|
| Prometheus | Chat — talk about anything (first, opens by default) |
| Library | Your books, notes and the offline Wikipedia: search them, or see them as a mind map |
| Survival | Water, fire, shelter, food, immediate threats |
| Medical | Procedures, triage, improvised medicine, wound care |
| Electronics | Circuits, salvage, power generation, radio, solar |
| Navigate | Location finding, star navigation, terrain, weather |
| Farm | Agriculture, food preservation, fermentation, animals |
| Build | Construction, tools, fabrication, blacksmithing |
| Chemistry | Metallurgy, materials, synthesis, soap, explosives |
| Review | Things to confirm about you |
| Your own | **+** in the rail: a name, an icon (pick from a grid), what it's for. Right-click it (phone: press and hold) → **Change icon…**, **Rename…** or **Delete section** (removes it and its chats, after asking) |

### Training Path — working things out from first principles
In the Electronics, Chemistry, Build and Navigate sections, "explain"
and "should I / which is better" questions first try to **derive** the answer
instead of looking it up.

- 38 concepts in a 3-tier graph: tier 1 laws (Ohm's law, F = ma, PV = nRT,
  Earth's rotation…) are locked; tier 2 is one step from a law (P = VI,
  Kirchhoff's laws, n = m/M, σ = F/A, latitude from Polaris…); tier 3 builds on
  tier 2 (voltage divider, stoichiometry, beam bending, great-circle distance…).
- **Anchor rule:** every derivation must rest on text found in
  `knowledge_base/scientific_reference/`, never on the model's memory. If the
  law is missing from the library, Prometheus says so and answers from the
  library instead.
- The model is asked for three independent methods. Each is checked: the result
  must have the right form, must be reached rather than stated up front, must use
  a given foundation, and must not contradict a tier-1 law.
- **You're never asked to check its work.** Its own three-way check decides:
  all three agree → learned; two of three → partly; fewer → not trusted, and the
  answer comes from the library instead with "I haven't been trained on … yet".
  Contradicting a law puts the concept on hold and lowers trust in everything
  built on it.
- While it works, the chat shows **🔍 Researching \<topic\>…**. If a tier-3
  question needs building blocks it hasn't learned (up to three), it works those
  out first and names each one as it goes.
- If a calculation needs numbers you didn't give, it asks for them.
- Learning is saved in `memory/training/` and included in backups.

### The chat tab
Talks like a real person, not a counsellor or a performer: calm, plain,
has opinions, no gushing. It answers and stops: it asks a question only when
it actually needs to know something, never a stock "What do you think?",
"Go on" or "What's on your mind?" on the end. Any that slip through are cut
before the reply is saved, so it doesn't pick up the habit from its own
history. Asked about itself ("give them the spiel"), it says it's an AI
companion running on your device and what it can do. What it knows about
*you* (your town, your work) is never described as its own. **Tone is read from each message** — annoyed,
low, excited, asking, or neutral (wording, CAPITALS, "!!", emoji, and what you
said just before) — and the model is told how to sound for that one reply:
short and direct when you're annoyed, quiet when you're low, into it when
you're excited. "mhm" is a valid reply. When corrected it says "my mistake" and
moves on. If you ask about a film, book or person it has no article on, it says
so ("I don't have The Juror in my database") instead of making something up.
That holds through follow-ups that don't repeat the name ("go into the lore",
"tell me more", "their missions") until you change the subject. When it does
have an article, it's told that's all it has, and to say so rather than fill in.

### Filling in "About you" from a file you already have
Settings › You › **Fill in from a file…**: pick a note or text file about
yourself. If your Obsidian vault has one (named *About me*, *Me*, *Profile*,
*Bio*…, outside Prometheus's own folder), a button for it is there too.
- It reads the properties at the top of the note (name, location, work,
  people, likes, skills…) and lines like "Job: electronics technician".
- The small model reads the plain sentences ("My sister Kate lives with me,
  along with our dog Max"). Everything it takes must be made of words in the
  file.
- You see a list with every item ticked. Untick anything wrong, then **Fill
  in**. Nothing is saved before that, and lists are added to, not replaced.
- With the real model, a paragraph gave its name, town, job, sister and dog,
  likes, dislikes and a skill, with nothing made up.

### What it remembers about you — only what you confirm
When you mention something about yourself ("my sister Kate", "my dog is
called Max", "I live in Cork", "I work as a nurse", "I love hiking", "my
favourite film is Inception"), it **doesn't use it yet**. It goes to the
**Review** tab, which shows a count ("Review (2)"):

| On each card | |
|---|---|
| What it understood | "Kate is your sister" — and how sure it is |
| Your words | "You said: my sister Kate is visiting…" |
| **Accept** | It's added to what it knows about you, marked as confirmed by you, with your words kept as the source |
| **Edit** | Fix it ("Katie", not "Kate"), then save — saved as confirmed |
| **Reject** | Never used, and never raised again |

Nothing waiting for review is ever shown to a model.

Besides those fixed patterns, after each reply the librarian model also looks
at what you said for things they miss ("we moved to Galway last year", "my
brother Tom fixes cars"). Each one must be made of words you actually wrote,
and it goes to Review marked **not sure · noticed by the model** — nothing is
used until you accept it. It never slows a reply, only looks at messages about
yourself, and is off in low-power mode; turn it off in **Settings → You**. Confirmed facts let the chat tab
talk to you as someone it knows, and it knows the topics of your last few
chats in that tab (titles only, so a new chat still starts fresh). You can
also see and change everything in **Settings → You**, or in Obsidian's `Me`
note (below) — your own edits there count as confirmed.

### Obsidian — a map of you, and your notes as a source
[Obsidian](https://obsidian.md) is a free notes app that keeps everything as
plain files in a folder (a "vault"). In **Settings → Obsidian**, choose your
vault folder and press **Update now**. Prometheus adds a `Prometheus` folder:

| Note | What it is |
|------|-----------|
| `Me` | What it knows about you, as properties (name, location, work, people, likes, dislikes, skills, notes). **Edit them in Obsidian** and the changes come back into the app, merged with anything it learned meanwhile |
| One per tab (`Survival`, `Medical`…) | That tab's mind map: links to its chats and the topics in them |
| `Chats/…` | Each chat, linked to its tab, its topics and any of your notes it mentioned |
| `Topics/…` | A topic (water purification, first aid, a film…) linked from every chat that touched it |

| `Journal/2026-12-03.md` | One note per day of your journal, named the way Obsidian's *Daily notes* names them: the date and day number at the top, then each entry under its time, place and weather |

Open **Graph view** in Obsidian to see it: Me → tabs → chats → topics.
A day's journal note you've edited in Obsidian is left alone from then on
(new entries for that day stay in the app's journal).
It updates by itself when you close Prometheus, and only rewrites notes that
changed. A chat note you've edited is never deleted.

**Your own notes** (everything outside the `Prometheus` folder) are never
changed. With "Use my other notes as a source" ticked, the knowledge tabs
search them alongside the library (not for medical or strict questions), and
the chat tab reads a note when you mention it by name — "is my Sourdough
Starter ok?" — shown as **Obsidian — Sourdough Starter** under the answer.

### The left side: sections and chats
On the Chat page, a narrow **rail of icons** on the far left holds every
section you can chat in (hover for its name) and **+** to make a section.
Beside it, the open section's **name**, what it's for, **New chat**, and its
chats; its fold button leaves just the rail (the button at the top of the
rail, or any section, opens it again). Library and Review are pages of their
own now (Library, and You › Review); Quick help is in the header.

### Chats
Every section keeps its own chats, listed beside the rail, grouped
**Today / Yesterday / This week / Earlier**.
- **New chat** starts an empty conversation. It sees none of your earlier
  chats, so an old topic can't steer it.
- The **search button** next to New chat opens a box that matches this
  section's titles and everything said in them.
- **Ctrl+K** finds any chat in **any** section: type a few words, Up / Down
  to choose, Enter to open. Each result shows its section and when, and the
  line where your words appear.
- **Alt+Up / Alt+Down** step to the newer / older chat in this section.
- Click a chat to go back to it. Right-click (phone: press and hold) to
  **Rename** or **Delete** it.
- A chat is named after its first message and saved as you go.
- More → Reset → **Clear this chat** empties only the open chat;
  **Clear all chats in every section** removes them all (a backup is made first).

### Messages
- **Up** in an empty message box brings back what you sent before (Down goes
  forward again) — edit it or just press Enter to send it again.
- Right-click a message (phone: press and hold) for **Copy**, **Edit** (your messages — sending replaces it and everything after
  it; Esc cancels), **Retry** (the last reply) and **Delete**.

Anything about suicide or self-harm, in any tab, switches to a calm, direct
crisis response that asks whether you're safe and points you to a real person.

### Phone and Hub (a phone uses this computer)
Run Prometheus on a laptop or a Raspberry Pi (the **Hub**) and use it from a phone on
the same WiFi — or anywhere, over the internet, with Tailscale. The phone asks; the Hub
does the work (library, gates, Training Path, the models) and sends the answer back as
it's written. Both have Prometheus open and both see the conversation. The phone app is
in *The phone app (Android)* above.

- **Turn it on:** Settings › **Phone and Hub** › *Let a phone use this computer*. The page
  shows a **QR code**: scan it with the phone app (Settings › *Scan the Hub's code*) and
  the phone has everything (*Copy the Hub link* gives the same as text). Next to it, the same in words: this computer's address, the
  port (8080 unless you change it) and the **token** — a shared secret the phone sends
  with every request. Anyone with the token (or a photo of the code) can ask this
  computer, so keep it to your group; *New token* makes another one and shuts out
  everyone who had the old one (scan again).
- **Over the internet:** install [Tailscale](https://tailscale.com) (free) on the laptop
  and on the phone, and sign in to the same account on both. That joins them into one
  private, encrypted network wherever they are — nothing to open on your router, and
  nobody else can reach the Hub. The Phone and Hub page then shows a second address
  ("Over the internet (Tailscale): 100.x.y.z") and puts it in the QR code; scan again
  once. The phone uses the WiFi address at home and switches to the Tailscale one by
  itself when that doesn't answer. Tailscale needs the internet; at home on the WiFi
  nothing does. (Not recommended: opening port 8080 on your router instead — the Hub
  talks plain HTTP, so the token would cross the internet readable.)
- **A "Public" network (Windows):** Windows calls some networks Public — a phone's
  hotspot usually — and if Prometheus was only allowed through the firewall on Private
  networks, the phone's requests are dropped without a word. Settings › Phone and Hub says
  so (and the status line, when the Hub starts) with a *Make it Private* button: Windows
  asks whether to allow the change, then the phone gets through.
- **Wrong tokens:** an address that gets the token wrong 10 times in a minute is
  refused for a minute ("Too many wrong tokens. Wait a minute.").
- **No screen (a Pi):** `python main.py --headless` — it prints the addresses, the token
  and the QR code (drawn in the console), answers the phone, and anything you type in the
  console goes to the phone as a walkie-talkie message. `--port 8080`, `--host 0.0.0.0`, `--token TOKEN` and `--no-ai`
  (walkie-talkie only) as needed. Ctrl+C stops it.
- **The phone's questions** go into the section it asked in, as an ordinary chat in that
  section's list. If that chat is the one open on the laptop, the question and answer show
  up there as they happen; otherwise the laptop's screen stays where it is and the status
  line says what the phone asked. One answer at a time: while the phone's question is
  being answered, sending one on the laptop waits (your words are kept), and the other way round.
- **Walkie-talkie** (the radio at the bottom of the Chat rail, shown while the Hub is on):
  texting between the person on the laptop and the one on the phone — no AI, no models,
  nothing to drain the battery. It looks like a terminal: one line a message,
  `[name]> text` (your first name from Settings › About you, else `hub`), a day line when
  the day changes, and your own `[name]>` in front of the box — Enter sends. While the
  other side is typing, `[their name]>` shows a little spinner under the log (the same
  goes the other way). **Loop** by default; Settings › Phone and Hub › *Typing spinner*
  picks Classic `| / - \`, Bounce, Scan, Wave or Slide instead. Their message then types
  itself out in front of you, a few letters at a time (never more than about 2½ seconds);
  yours, and everything already said, show at once. Messages are kept on the
  laptop; a dot on the radio means one came in while you were elsewhere.
- **Turning the AI off** (*Answer the phone's questions with the AI* unticked, or
  `--no-ai`) leaves only walkie-talkie: the phone is told "The AI is off on the Hub — use
  walkie-talkie."
- **The header** shows a radio while the Hub is on: lit when the phone has been in touch in
  the last 20 seconds ("Hub · phone connected"), grey when not ("Hub · no phone yet").
- **What's kept:** every question, answer, message, connect and disconnect in
  `memory/hub_logs.json`; walkie-talkie messages in `memory/walkie.json`.
- **A wrong token** gets "Auth failed. Check the token in Settings." The phone going quiet
  is logged ("disconnected") — nothing is queued for it (one phone, one Hub).

### Settings → Assistant
Pick a **voice**, then give that voice its own **name** (header, chat tab,
and what the model calls itself) and **personality** in plain words, e.g. "a
calm old sailor who doesn't rush you". Each voice keeps its own: switch voices
and its name and personality come back with it. Everything in Settings is
kept when you close and reopen Prometheus.

**The character voices speak as themselves.** Choose one and it takes that
character's name and manner straight away, in every section, not just the
chat:

| Voice | Name | How it talks |
|---|---|---|
| Cave Johnson | Cave Johnson | a bombastic, fast-talking mid-century tycoon: shouting energy, grand declarations, wild boasts about past experiments, total confidence |
| Chamber | Chamber | smug, smooth, theatrical French designer, the best-dressed man in the room |
| Clove | Clove | mischievous young Scot, troublemaker energy ("wee", "dinnae") |
| Data | Data | formal, precise android who never uses contractions |
| Glados | GLaDOS | cold, clinical, deadpan sarcasm, everything is a test |
| Jarvis | JARVIS | cool, polite British AI with dry wit, status-report style |
| PDA | PDA | flat, emotionless survival computer ("Warning:", "Recommendation:"), not your friend |
| Prime | Optimus Prime | deep, calm, gentle strength; courage and duty, never boastful |
| Scorch | Scorch | big, burly fire Titan with come-at-me swagger, blunt and terse |
| Tejo | Tejo | seasoned intelligence veteran, firm and measured, plans like a mission |

- The character is only in *how* it says things: the library's facts, numbers
  and steps stay exact.
- In an emergency, or when you're hurt, scared or grieving, it drops the act
  and is plain and kind.
- **Character** (Settings › Assistant), above Name and Personality, is
  separate from the voice:
  - **This voice's own**
  - **any of the ten characters, on any voice**: GLaDOS's manner in Data's
    voice, Cave Johnson in Jarvis's
  - **My own**: write your own words below it
  Each voice remembers its choice. Editing a character's text makes it your
  own; picking the character again puts it back.
- No character makes up readings, odds, places or details from its world.
  PDA has "no sensors": it puts levels in words (low, critical, stable), and
  when a figure is needed that nobody gave, it says "Insufficient data." and
  asks for it, as the game's PDA does. Measured with the 4B model on six
  questions, twice each: replies with a made-up figure went from 8 of 12 to
  1 of 12. Asked how far the nearest town is, it used to answer "17.3 km" and
  now says it has insufficient data.
- Updating set aside, once, the names and personalities saved for these voices
  before. They're still in `memory/config.json` under `voice_profiles_before`.
- A voice not in the table keeps whatever you give it.
- **They stay in character.** Next to each message a line says "Stay in
  character as Cave Johnson: loud and fast…" — together with the rule against
  making things up: no number, reading, percentage, time, weather, place or
  event it wasn't told, and practical advice stays plain and correct (a joke
  never replaces it). The plain voice's own rules (no exclamation marks, "plain
  and relaxed") no longer apply to characters — they talked every one of them
  back down to plain. Not in an emergency, or when you sound low: the act drops.
- Cave Johnson, the PDA, Scorch, Optimus Prime, Data, GLaDOS and Jarvis use the
  owner's character notes (2026-12-11) with no example lines — a small model
  repeated them word for word (Jarvis opened with his every time). A profile
  saved with any earlier wording picks the current one up; your own words are
  never touched. Jarvis never says you'll ignore his advice.
- Measured with the 4B model (2026-12-14, Cave "tell me something interesting
  about sheep" then "what?", Jarvis "hello jarvis" / "how are you", GLaDOS
  "hey" / purifying water, two seeds): all in character; made-up figures went
  from 6 (Jarvis "98%", "14°C", "99.8% efficiency"; GLaDOS "pulse 58") to 0 once
  the rule sat next to the message.
- **They sound their own way** (Settings › Voice › *Characters speak their own
  way*, on): Cave Johnson fast with barely a breath, Optimus Prime slow with
  weight and longer pauses, the PDA level and even with a pause before
  "Warning:", Data and GLaDOS level and unhurried, Jarvis smooth with
  comfortable pauses. Your speed setting still applies on top. Measured with
  Piper on the same sentence: Cave 6.5 s, no character 7.1 s, Prime 8.3 s.
- A reply written in capitals from start to finish goes back to normal case;
  short shouts keep theirs ("SCIENCE!", "GET MAD!"). "Now, what do you think?"
  at the end is dropped like the other stock endings.
- **"what?"** ("huh?", "what do you mean?", "I don't get it"): it says its last
  reply again, simpler, adding nothing new — it used to answer with something
  new and made up.
- **Shouting:** words in capitals are said as words ("THE LAB BOYS" → "the lab
  boys"; it used to spell IT and LAB letter by letter), while abbreviations
  stay spelled (GPS, CPR, DNA). What's around it decides: "the IT Crowd", "the
  IT department" and "works in IT" are spelled, the film "IT" is said "it";
  "the US" is spelled, "TELL US" is a word. A shouted line (capitals and "!")
  is played up to 5 dB louder and a little higher and quicker — measured: 3 dB
  louder than calm speech for "THE LAB BOYS SAID IT WORKS. NOW GET MAD!".
- To hear a character say a line exactly: **say "…"** with the line in quotes.

### Sources and pictures
Under each library answer: **From**, then a button for each source — the book
and page it drew on ("Bushcraft Manual, p. 112"), a Wikipedia article, or one
of your own notes. **Click one to see it:** the book opens in the Library
reader at that page with the part the answer used marked (a hand-written guide
with no pages opens where those words are); an article opens in the Library;
a note opens in the reader. If the book's file isn't there any more, the
passage the answer used is shown instead. They're saved with the chat, so
they still open after a restart (answers from before this keep a plain
"From:" line). Then the page itself as a picture (click for full size). Pages are rendered by
`tools/ingest.py` for PDFs in the medical, plant, survival, build, electronics,
navigation and farming folders — re-run `python tools/ingest.py` after adding PDFs.
PDFs indexed before their folder had pictures are redone once, automatically,
on the next `python tools/ingest.py` (you'll see "↻ adding page pictures").

Only pages that **really have a picture** are shown — a drawing, a photo, a
"Fig. 3" caption, or a page that's mostly not text. A page of plain text isn't
shown any more. When the passage says "see Fig. 3" and the figure is on the
next page, that page is shown instead. Ask for one ("do you have a picture of
hemlock", "what does … look like", "how would I identify …") and passages that
come with a figure are put first. Asking for a picture of something ("a
picture of water hemlock", "a diagram of a bow drill") looks for the figure
page whose **caption or labels name it** ("Fig. 9-5. Water hemlock"), in any
book — not the page some text about it came from. The reply is told which
picture is shown (or that there's none), so it doesn't say it can't show
pictures above one. Asking for a picture isn't a how-to ("can you show me a
picture of water hemlock" got "steps" for drying the plant); the text printed
on the picture's page goes with it, so the reply describes it from the book,
not from imagination. Pictures that come **without asking** are only from the
section's own books and only when the caption names the whole subject
("Figure 7. Bow drill") — a steam-boiler drawing captioned "clean … cut" came
with first aid for a deep cut. Which pages have figures, and what's printed on them, is
kept in `knowledge_base\<folder>\_images\figures.json` and
`figure_text.json`, done by every library update; for books already in your
library, run once (seconds per book, no re-indexing — run it again if you ran
it before 10 Nov, to pick up the captions):

    python tools\ingest.py --figures

Books are credited by their **real title** ("From: Practical carpentry, p. 12"),
not the file name an archive gave them. Titles come from inside each PDF, the
first heading of a guide, or the file name; they're kept in
`knowledge_base\titles.json`, which you can open and correct — your changes are
never overwritten. Filled in after every library update, or on its own with
`python tools/ingest.py --titles`.

### Follow-up questions
"why?", "yes but why", "are you sure?" and other short follow-ups keep the
sources of the answer they're about (and never go to the Training Path, which
only sees the one message), and the model is told to explain its
reasoning from them — or say plainly if the sources don't back it up.

### Speed
On Windows, "localhost" used to add about **2 seconds to every request**:
Python tries IPv6 first, Ollama only listens on IPv4, and Windows waits before
falling back. Prometheus now always talks to `127.0.0.1` for a local Ollama
(your setting can still say localhost).

A reply also waits for the model to read its instructions before the first word.
These are now small: about 250 tokens for the chat tab (was ~2,600) and about
1,500 for knowledge tabs (was ~3,300; library passages are trimmed to the part
that matches your question). The models are warmed up at startup, kept loaded
for as long as the app is open (on Prometheus's own Ollama, which stops when
you close it — elsewhere for 30 minutes, so after a break the next message used
to wait 1.5–3 s for both to load again), and always run with the same context
size, so Ollama never reloads them between messages. Hover a reply's timing stamp, or open the Developer panel's
Patterns tab, to see where the time went: preparation, model load, reading the
prompt (with its size), and writing.

**Measured on a library the size of yours (25,000 passages, 18,000 picture
pages, 110,000 Wikipedia articles) — the app's own work, before the model:**

- **The first question after starting** took 2.1 s to prepare: the search over
  your own documents opened its database then (ChromaDB plus the meaning
  model), even with no documents. It now only opens if you've added some, in
  the background at startup — **0.33 s**.
- **Every question**: the picture search spell-checked every word of thousands
  of picture pages. It now only compares likely spellings and checks each
  page's words cheaply first — preparing an answer takes **25–60 ms** (was up
  to ~300 ms with a picture request).
- **A reply as it streams** redrew the whole formatted text for every word —
  6 seconds of drawing over a long answer (25 ms a word by the end, while a
  graphics card writes one every ~7 ms), so the window fell behind the model
  and stuttered. Words are now drawn together every 70 ms: **0.4 s** for the
  same answer.
- **Opening a long chat** drew every message: 0.9 s for 200. It draws the
  newest 40 (**0.18 s**); *Show earlier messages* at the top adds 40 more.
- **Saving** (at every message) writes a new file and swaps it in, keeping the
  last good copy as `memory/tabs.json.bak` — it used to write straight over
  the file, so a crash mid-save lost every chat. A damaged file is set aside as
  `tabs.json.broken` and the last good copy is used. Compact and 40% quicker.
- **Old chats** have their own folder, `memory/chats/<section>/`, one file
  each, written only when that chat changes (renamed, summarised). tabs.json
  keeps the sections and the chat open in each; it used to hold every chat
  ever, rewritten at every message. An older tabs.json moves over by itself.

### Speak-start timing
Replies stream straight into the voice, so you hear an answer as soon as the
first words arrive. Each reply shows a small stamp, e.g. `↳ 🔊 420ms  ✓ 1830ms`:
🔊 is speak-start (the number that matters), ✓ is full completion.

### Dev Panel (Ctrl+D)
- **Live traces** — every query: mode (left bar colour), lookup or derive,
  sources, speak-start (bar: green under 500ms, orange under 800ms, red above),
  full time, section.
- **Patterns** — averages and rates, flags speak-start above 800ms.
- **Eval** — runs the 22 decision-layer checks and the 19 Training Path tests.
- **Training** — every concept, its tier, confidence, and status; release a
  concept that is on hold.

### Keyboard
| Key | Action |
|-----|--------|
| Enter | Send |
| Shift+Enter | New line |
| Escape or the stop button | Stop the current answer immediately |
| Up / Down in an empty box | Bring back what you sent before |
| Ctrl+I | Show or hide the Info panel (it also has its own ×; open or closed is remembered). On the Map page, the place panel on the right |
| Ctrl+K | Go to any chat in any section |
| Alt+Up / Alt+Down | The newer / older chat in this section |
| Ctrl+D | Developer panel |
| Enter / Esc in a dialog | The main button (Save, Create section) / Cancel — never a delete |

### Adding books from the Library page

Drop PDFs (or a whole folder) onto the Library page, or press **Add books** in its
left bar. Pick the shelf — the sections that read that folder get them — and
**Add to the library**: they're copied into `knowledge_base/<shelf>/` and imported
with the same importer as Settings › Updates › This copy, its progress shown on the
page (Stop stops it). A book already on the shelf (same name and size) is skipped.
When it's done they're in searches and answers straight away — no restart.
Readable: PDF (with text in it), text, Markdown, web pages, JSON.

### Reading books aloud

In the book reader, **Read aloud** (top bar) reads from the page showing, sentence
by sentence in the voice you picked, and turns the pages itself. **Pause** stops
it; the page is remembered, so opening the book again starts where you left off.
Pages with no words (pictures) are skipped; books that are only page pictures can't
be read aloud.

### Study a topic (Library › Study a topic)
While the computer is online, Prometheus teaches itself a subject and keeps
what it learned for when it's offline. Type one subject or several, with
commas, for example *C programming, Python, physics, mathematics, electronics*.
Pick how long each one gets (10 minutes to 2 hours) and a level, then press **Start**.
- **University** (the default): concepts, the theory behind them step by step,
  formulas with what each symbol means, a worked example, rules of thumb and
  common mistakes.
- **Practical**: how to do it.

**What it reads:**
- free textbooks first: Wikibooks (whole university books: Calculus, the C and
  Python programming books, physics…)
- LibreTexts for physics, maths and chemistry, *Lessons in Electric Circuits*
  (All About Circuits) for electronics, and the Python tutorial for Python
- Wikipedia, and Wikiversity course pages
- any website you add in *Also read these websites* (an online textbook's
  contents page)

It takes turns between sources, so no single site uses all the time. Inside a
book it reads in the book's order (chapter, then its sections). It skips front
and back matter, indexes and licence pages, stays inside that book's part of
the website, respects robots.txt, and waits when a site asks it to slow down.

**What it writes:** one note per page, in its own plain words, but **only what
the page says**. A line whose words aren't on the page is dropped, and so is
a formula whose sides aren't. A Python example is run in the sandbox to check
it. Notes link to each other (`[[…]]`), and each subject gets an index note.
- Where they go: `knowledge_base/study/` (the **study** shelf), **one folder
  per field, then one per subject**: `study/Software/Python (programming
  language)/` holds `Python (programming language) (index).md` and every note
  read for it. The fields are Software, Medicine, Electronics, Chemistry,
  Physics, Mathematics, Biology, Engineering, Farming and Survival. A subject
  that fits none stays at the top. A page two subjects both read stays in the
  first one's folder, and both indexes link to it. The same folders are copied
  into your Obsidian vault under `Prometheus/Study/`, and Obsidian's graph view
  shows how the ideas connect.
- Notes from an earlier layout are moved into place by themselves at the
  start of the next study run. Their Obsidian copies move too, except one
  you've edited there.
- On the Library mind map, the study shelf branches by field, then subject,
  with each index first. The Study page lists subjects under their field too.
- **Where the notes are used:** every section searches them. They come first
  in Coding, Electronics and Chemistry (after that section's own books), and
  second elsewhere. In Medical they always come after the medical books.
  Before this, no section actually searched them, even though they were on
  its reading list.

**Which "python"?** When a subject could mean different things, it asks before
reading anything. "python" offers the snakes (Pythonidae, the genus), Monty
Python, or the programming language; "mercury" offers the planet, the element,
the god or a programming language. A word with its own main article only asks
when a programming language shares its name ("java": the island or the
language; "rust"). "physics", "anatomy" and "calculus" just start. The list
comes from Wikipedia's page of meanings, leaving out films, albums, companies,
people and places. *Just "python"* studies the word as you typed it. Offline,
or with Wikipedia busy, it doesn't ask.

**One subject, two names.** "python programming" and "Python (programming
language)" are the same subject: starting the second carries on with the first
instead of making a new one. Subjects already studied under two such names are
merged by themselves, with all their notes, time and self-test results. A
narrower subject isn't merged: "quantum physics" is not "physics".

**Pages it already has notes for aren't read again**, whichever subject meets
them and however the title is written (a redirect, another spelling,
underscores, the page's web address). The page is listed under the new subject
too, with no reading and no model call.
- When a run ends, the new notes are added to the library, so searches and
  answers find them straight away.
- **Study more** carries on where the last run stopped; pages already read are
  never read twice.

**Only the subject, not a show named after it.** Pages about a TV series, film,
album, song, band, game or novel are skipped ("anatomy" read *Grey's Anatomy*
before). The book *Gray's Anatomy* still counts. If the subject itself names
one ("Doctor Who episodes"), they're read. Notes already made from such pages
are taken out at the start of the next run of that subject.

**Self-test.** After each subject it tests itself: 5 questions written from its
own notes (8 with **Test itself** on the subject's row). Each is asked twice,
once with nothing to go on and once with the notes a search finds for it, and
graded against the note's answer (the key words, and any number must match).
The row then says, for example, *Knew 2 of 8 by itself, 7 of 8 with its notes ·
1 page to revisit*.
- *By itself* is what the model knew already; *with its notes* is what
  studying added.
- A question missed even with the notes means that note didn't teach it: the
  page is marked to revisit, the missed question and answer are added to the
  note under **Self-test**, and the next run reads that page again first.

**If it learned something wrong:**
- **Forget a subject**: the bin at the end of its row. It asks first, then
  deletes every note it wrote on that subject, their Obsidian copies and its
  self-test results, and takes them out of searches and answers. A note
  another subject also uses is kept for that subject (moved into its
  folder). Studying the subject again later reads everything afresh.
- **Forget everything studied**: under the list, the same for every subject.
- **One wrong note**: drag it onto the Trash on the Library mind map (study
  shelf › the subject). It leaves answers at once; emptying the Trash deletes
  it, and Study forgets it too, so a later run may read that page again and
  write it afresh.

**How it uses them:** answers in every section draw on the study shelf like on
any book. When it writes code (the sandbox), it's given the study notes that
fit the question (rules of thumb, mistakes to avoid, the example) and writes
in your chosen coding style (below).

### Questions it couldn't answer (filled when it's online)
When a question names a subject and nothing in the library is on it, when the
books mention a how-to but don't give the steps, when a named thing (a film, a
person) has no article, or when a risky answer's figures weren't in its books,
the question goes on a list: **Library › Study a topic › Questions it couldn't
answer** (the bar says *Study a topic (3 gaps)*). The same subject asked twice
counts up instead of adding a line.

The next time the computer is online and nobody has chatted for 3 minutes (it
looks every 15 minutes), Study reads up on the most-asked ones — a few pages
each, three gaps at a time — writes its notes, and then **asks the question
again over the new notes** (the librarian looks for the answer in them, the way
a chat would). Answered → *Answered by its notes now*, and the status line says
it can answer that now; not → tried again the next day; after three days of
looking → *Not found online either*. Sending a message stops it after the page
it's on — the chat comes first. *Fill now* starts it by hand; the switch turns
the automatic part off; × takes a question off the list. The list is
`memory/gaps.json`.

### How it thinks a question through
`knowledge_base/reasoning/how_to_think.md` is a short guide to the habits a
strong assistant uses — understanding the question, working out a number,
finding what's wrong, making a decision, planning a job, explaining, checking
an answer, saying when unsure, weighing sources, learning, staying safe,
writing code. A question of one of those kinds ("how many days will 40 litres
last 3 of us", "the panel won't charge the battery", "should we stay or walk
out") gets that part's *In short* line and first rules with it (about 80 words);
chats, plain facts, the books' own steps, emergencies and the Medical section
don't. The guide is an average of several AIs' answers to one prompt:

1. Give the prompt in `docs/thinking_guide/TEMPLATE.md` to any AIs you like.
2. Save each reply in `docs/thinking_guide/answers/<ai>.md` — or all of them in
   one file, each as a name line then `{ … }`, and run
   `python tools/merge_guides.py --from that_file.txt` to split it. Any layout
   reads: headings with or without `##`, rules with or without numbers.
3. `python tools/merge_guides.py` groups rules that say the same thing (common
   synonyms count as the same word), keeps the ones at least half the answers
   agree on — worded the way that agrees most with the rest — fills each part
   to 4 with the next most agreed, drops near-repeats, and writes the guide with
   how many answers had each rule.
4. `python tools/ingest.py --source reasoning` puts it in the library search too.

Now made from five answers (Gemini, Grok, ChatGPT, DeepSeek, Claude —
`docs/thinking_guide/AI_GUIDANCE.txt`): 48 rules, 4 per part. Seven were in all
five: write down every number with its unit; test one change at a time; list
the parts, tools and helpers before step one; put the direct answer first; use
short sentences and common words; check every part of the question was
answered; note when a source is old.

Measured (qwen3:4b-instruct, 8 questions with checkable answers, 2 runs each, with
and without the method): 22 of 24 checks against 19, 14 of 16 replies fully right
against 12 (one more was right but worded past the check). The gain is in sums: without it the model said
40 litres would last 3 people "about 13 days" (it forgot the 3 litres each) and
25 kg of rice would last 4 people "100 days" (it forgot the 4 people); with it,
4.4 days and 25 days, both runs. Replies are about twice as long (39 → 74
words). Both versions made the same units slip on a solar sum, so it isn't a
cure-all.

### Coding (a section of its own)
**Coding** (the code icon in the rail) is for programming: writing code,
explaining it, debugging. Its answers draw first on what it studied
(textbooks, the language's own tutorial), then any programming books in
`knowledge_base/coding/`, `programming/` or `software/`, then Wikipedia. It
writes in the code style chosen in Settings › Model, shows code in fenced
blocks, and says when it isn't sure a function exists rather than inventing
one. With the sandbox on, it can run a short program to check itself.

### Apps it writes (and runs beside the chat)
Ask for an app or a game — *make a simple game of snake*, *I need a tool to
track our food* — in any section and Prometheus writes it, checks it, and runs
it in a panel on the right of the chat:

1. **Written** by the speaker model against a small toolkit: text, boxes to type
   in, buttons, lists, tables, a **board** for grid games (minesweeper,
   tic-tac-toe, sudoku — Prometheus draws the cursor and moves it with the arrow
   keys or a mouse click, and tells the app which cell any other key was pressed
   on, so the app never has to), and a free character screen for things that move
   by themselves (snake, pong — a timer, arrow keys to steer).
   **A bigger request is built in stages**: it's planned first (the core, then
   each extra feature), the core is written and tested, then each feature is
   added and tested on its own. A feature that won't go in is left out, the app
   keeps working without it, and the reply says what isn't done yet ("ask again
   and I'll add it"). The chat shows each stage as it goes.
   The hardware scan reads which controls the computer has (keyboard, mouse,
   touch screen, game controller); with a touch screen and no keyboard, every
   action in the app is a button.
2. **Checked before it can run**: only plain modules (maths, random, dates, its
   own small database…). Anything that imports `os`, `sys`, `subprocess`, the
   network, Prometheus's own code (`core`, `ui`), `exec`/`eval`, Python's insides
   (`__subclasses__` and the like), or names a file outside its own folder
   (`config.json`, `..`, a full path) is refused — the reason goes back to the
   writer, who gets to fix it.
3. **Tried out** with no one watching, the way a person would use it: a date
   typed where it asks for a date and a number where it asks for one, every
   button pressed, a row picked and the buttons pressed again, the arrow keys,
   every letter and number key, 30 timer ticks. It goes back to the writer (up to
   four tries in all) when it crashes, loops forever, opens on an empty screen,
   sets a part it never made, doesn't move when it should, doesn't show the cursor
   moving, changes what it keeps without showing it in its table, removes the
   first row when the second was picked, Add puts nothing in the table, or it
   keeps something (a set, a date object) that wouldn't come back the same next
   time it opens. The reason goes back with the failing line quoted ("line 65
   is: …") and "change only what's wrong".
   **Settings › Model › Writes apps** picks the model that writes them (the
   speaker unless you choose another); a coding model such as
   `qwen2.5-coder:7b` (4.7 GB, fits an 8 GB card) is quicker at it. The checker is
   never the model that wrote the app.
   A board must come out exactly its size (10 rows of 10 for a 10 by 10 board).
   **Then a logic review**: the checker model reads the finished code against what
   was asked and its feature list, line by line, and names real bugs ("line 37:
   the mines-left count ignores flags"). Each goes back for fixing; a fix is kept
   only if it still passes every test (up to two rounds). The tests catch what's
   mechanical (crashes, empty screens, keys that do nothing); the review catches
   wrong game logic the tests can't know about. It can miss things — playing it
   is still the last check.
4. **Reviewed by the librarian** — a different model from the one that wrote
   it — as a safety checker: does it try to delete or change anything outside its
   own data, reach the network, run other programs or touch Prometheus? *Unsafe*
   means it doesn't run, and the chat says why.
5. **Runs in the sandbox**, in its own process: no network, 512 MB, and only its
   own folder, `memory/custom_tools/<name>/`, where `data.json` keeps what it
   saves (a high score, your list). If it crashes or stops answering for 6
   seconds, only its panel says so — *Restart* starts it again; Prometheus
   carries on.

While you're in the app (after clicking in it), every key is the app's — its own
buttons don't take the keys away — until you click somewhere else.

The panel's head: *Restart*, *Code* (what it runs), **Install as tool** (it then
appears on the Tools page under *Your tools* — full size there), and close. An
app that showed an error while running can't be installed until a fixed version
works — the Tools page runs exactly the same app, so it wouldn't work there either.
"Make it faster" or "add a score" right after changes the same app instead of
starting a new one — and so does a complaint about it ("there's no apples in the
snake game", "it doesn't move"): that's a fix, and the logic review checks the fix
against what you said. Apps never installed: the newest 20 are kept.

Every new app gets a short list of what it must do first, including what anyone
expects of that kind of app even if you didn't say it (a snake game: food appears,
eating it makes the snake longer, hitting a wall or itself ends it). A short
request is still written in one go, but told to do everything on the list, and the
logic review reads it against that list. (Before, "make a simple snake game" came
back with no food — nothing said a snake game needs it.)

A game must start at its beginning: the test run refuses one that says "You win"
or "Game over" as soon as it opens, and a board where space, enter or a click right
after opening changes nothing (a minesweeper opened fully revealed).

Closed the bar by accident? Every reply that made an app has an **Open \<name\>**
button under it (after a restart too). The board is sized from the theme's own
font, so every row shows (with a bigger text size the last row was cut off), and
*Install as tool* sits on its own line under the how-to so it isn't cut short.

Tried with the real model (qwen3:4b-instruct on 4 processor cores): *make a
very simple snake game* and *a tool to track our food inventory* both ran,
reviewed safe, in 2–6 minutes there (a graphics card is many times quicker).
What the tries taught the checks: the test run now refuses a screen that's empty
when the app opens, a part set but never made (one snake drew to a screen it
never created), and a moving game with no timer (one snake only moved when you
pressed a key); the writer is told to keep game state on `app` (saved data comes
back as lists, not pairs — food could never be eaten after a restart), ASCII on
a screen (emoji are two cells wide), no `global`, and a table with the picked row
for record-keeping tools.

Why the app describes its screen instead of opening a window of its own: a
window from a sandboxed program can't be put inside Prometheus reliably on every
system, and giving the sandbox a screen to draw on is a way out of the sandbox.
Described, the app has no access to anything — Prometheus draws what it asks for.

### Code in replies
Code the model writes without ``` marks is shown as code anyway, and a line
starting with `#` outside code shows as bold text, not a page-sized heading (a
snake script's "continue" was a wall of giant headings). Asking for a program
gives the reply room for one (1,600 tokens, 900 on low power — it used to stop
half way), and "go on" after a reply cut off mid-program carries on the program
from its last lines, in a code block, instead of starting again.

### Coding styles
The code it writes (the sandbox) follows a style. Pick the default in
Settings › Model › *Code it writes*, or ask for one in the message for that
answer only: "do it functional style", "use OOP", "make it pythonic",
"safety-critical", "explain every step".

| Style | What it means |
|---|---|
| **C-style procedural** (default) | plain functions and explicit loops, no classes, variables at the top, early returns, a step comment before each part |
| **Functional** | pure functions, nothing changed once made (comprehensions, map, sum), no while loops or `.append` |
| **Object-oriented** | the things in the problem as classes that own their data and methods |
| **Data-oriented** | data in numpy/pandas arrays, worked on whole instead of item by item |
| **Idiomatic Python** | Python's own tools: comprehensions, built-ins, f-strings, no `range(len(...))` |
| **Defensive (safety-critical)** | NASA "Power of 10"-style: every input checked, every loop bounded, no recursion, small functions |
| **Teaching** | a comment before every step saying what and why, long plain names |
| **Whatever suits** | no rules |

Each style comes with its rules and a small example of the same job done that
way. Small models copy an example far better than they follow a description.
The program that comes back is then **checked against the style**, read from
the code itself: a class in procedural code, `.append` in functional code, a
flat script with no functions, inputs never checked in defensive code, too few
comments in teaching style. If it slipped, it gets **one go at rewriting it**.
The code card says which style it used, and "(as you asked)" when it came from
your message.

Tested with the real `qwen3:4b-instruct` on two practical questions in every
style: all 14 programs ended in their style. 6 of them needed the rewrite: their
first tries were flat five-line scripts, the same program for "functional" and
"defensive". 11 of 14 ran first time. The other 3 were ordinary slips (typos
like `_10` for `0.10`, a numpy mask on a plain list), which the existing
"here's the error, fix it" step is there for.

What it can't do: the models themselves aren't retrained, and it doesn't
change Prometheus's own program. What it learns is written down and looked up.

### Library mind map
The **Library** section has two views, switched at the top: **Search** (type
and find) and **Mind map** — the whole library at a glance.
- "Your library" is in the middle; each section branches out (left and
  right), then its folders, its books, and a book's chapters (read from its
  own headings). Books every section reads sit under **Every section**;
  Personal documents and Wikipedia have branches too.
- **Your notes** is your Obsidian vault laid out as it is: its folders, the
  notes in them, and each note's own headings (## and ### under them; a
  "# Title" that repeats the note's name is left out). A folder of more than
  60 notes is split by first letter (A–F, G–M…) so it fits. Notes that
  `[[link]]` to each other get a **dashed line** between them when both are
  showing, and a note's details list **Links to** and **Linked from** — click
  one to jump to it on the map. *Read it* opens the note in the reader (a
  heading: at that heading). Prometheus's own folder in the vault isn't shown.
- Each branch has its own colour, on its lines and on the bar at the side of
  its cards — never on the words.
- **Click** a card: on the right (phone: underneath) — where it is, how many
  passages, its chapters, and **which of your chats drew on it** (answers
  save the books they used, from 2026-12-02 on), with *Read it* (opens the
  book or note in the reader, below; documents are looked up in Search
  instead) and *Ask about it*. **Double-click** (or Enter) opens or closes a branch.
- Drag the background to move around, the wheel or + / − to zoom, the fit
  button to see everything, and **Find in the map** opens the branches that
  lead to what matches and marks it.
- **Drag a card** to put it wherever you like: everything under it comes
  along, and it stays there (after closing branches, after a restart). The
  last toolbar button, *Tidy the layout*, puts every card back in place.
- **Trash** (bottom corner of the map): drag a book, a book folder, a note or
  a notes folder onto it. It lights up while a card is over it.
  - A **book** leaves searches, answers and pictures at once, but its file
    isn't touched until you empty the Trash.
  - A **note** moves into your vault's `.trash` folder (the one Obsidian
    itself uses), so it's out of Obsidian's file list too.
  - Click the Trash to see what's in it: **Restore** (the arrow) puts any one
    back. A note made meanwhile with the same name keeps it; the restored one
    gets "(2)".
  - **Empty the Trash** asks first, then deletes for good: the books' files
    and their page pictures, and the notes it put in `.trash` (nothing else
    in there). The books' passages then leave the word index in the
    background (`python tools/ingest.py --tidy` does the same by hand).
  - Chapters, headings, sections, Wikipedia and personal documents can't go
    in; it says why and the card springs back.

### Getting around
Prometheus opens in the **Prometheus** (companion) section with the cursor in
the message box, so you can just start typing. There's no popup on first launch.

**The menu on the left** (the menu button in the top corner shows or hides it):
- **Quick help** at the top: 16 one-tap questions for urgent situations
- **Sections**: Prometheus (chat), Library, Survival, Medical, Electronics,
  Navigate, Farm, Build, Chemistry, and **Review** (things to confirm about
  you — shows a count when something's waiting). **+** adds your own section.
- Under them, the open section's **chats**: New chat, search, and the list.

The conversation sits in a centred column: your messages as soft bubbles on
the right, replies as plain text. The message box underneath holds the mic
and send buttons.

Every empty section shows what it's for and a few questions you can tap. The
Survival section also offers the optional 5-question **Situation check**.

### Pages
Along the top: **Chat · Library · Map · You · Settings**, then the day,
**Quick help** (always one click away) and **Info** (your situation panel,
beside Chat and You). Each page has a **left bar**: the page's name, a fold
button (folds it to icons only; remembered per page), and its parts:

| Page | Left bar |
|---------|---------|
| **Chat** | The sections rail and the open section's chats (see below) |
| **Library** | Search · Mind map · Personal documents |
| **Map** | View: Flat map / Globe · Show: Wireframe, Heights, Rivers, Lakes, Borders, Ice, Place names, Grid · You: Go to where I am, Report weather |
| **Tools** | Calculator · Water · Food energy · Solar and battery · Walking · Units (see *Tools* below) |
| **You** | Status (one glance: where, daylight, weather, water, priorities, battery, waypoints) · Situation check (5 questions → a priority list) · Skills (57 skills, 8 stages) · Review (a dot on You when something's waiting) · Print: emergency reference (six A4 pages, black on white, saved as `app/Prometheus_Emergency_Reference.pdf` and opened for printing) |
| **Settings** | About you · Assistant · Model · Voice · Appearance · Obsidian · Developer (Ctrl+D) · Reset · Updates (with *This copy* under it) · About |

**Settings is a page, not a window**, and it saves as you go: a moment after
you change anything it's kept and applied (theme, voice, model…) — there's
no Save button.

**Menus on things:** right-click a message (Copy, Edit, Retry, Delete) or a
chat (Rename, Delete). On a phone, press and hold instead. On a computer the
message's menu button also appears when you point at it.

### Every page the same way
Each page (and each part of a page picked in its left bar) is laid out by the same
rules, so things are where you expect them:
- **The top:** the page's icon and name, and one line under it saying what the page
  is for. Help is up there, not at the bottom.
- **The top right:** a count or status ("Question 1 of 5"), a search box when the page
  has something to search, then the page's buttons — the main (amber) one last, at
  the far right. One main button a page at most.
- **Under that:** the page's own toolbar if it has one (the map's search and zoom,
  the mind map's find).
- **The same margins everywhere**; forms and text are kept to a readable width.
- **Deleting for good** sits at the bottom of the page, on its own (*Remove all*
  under Personal documents, the Reset page).
- **Left bars:** the page's views first (no heading), then switches and actions under
  short headings — actions last.
- The right-hand panel is allowed to differ by page — it does different jobs (your
  situation on Chat and You, what's at the tapped spot on Map, a running app beside
  the chat).

### Look: themes, text size, globe
**Settings → Appearance** — it changes straight away, no restart:
- **Theme:** *Match this device* (dark or light; the default for new
  installs), *Dark*, *Light*, *High contrast dark*, *High contrast light*,
  *Green terminal* (green on black, typewriter letters), *CRT* (a soft amber
  phosphor — toned down from the old bright orange), *White phosphor* (an old
  monochrome monitor), *Blue phosphor* (a radar screen), *Night (red)* — dim red on black so your eyes
  stay used to the dark and the screen doesn't light you up; the map and book
  pages go red too — or one of the **80s science-fiction** themes:
  - *Synthwave* — hot pink, sunset orange and cyan on near-black, a neon sunset over a laser grid
  - *Neon city* — electric cyan signs on a rainy blue-grey night
  - *Mainframe* — warm white on charcoal with red-orange lamps, a freighter's computer room
  - *Ship's console* — slate panels, teal edges and amber read-outs, a starship bridge
  - *Cassette futurism* — putty-coloured hardware, brown labels and an orange button (light)
- **The app icon** follows the theme too (header, window and taskbar): the original on
  Dark, Light and high contrast; on the retro and sci-fi themes the hand turns solid in
  the theme's own colour, the flame an outline, the frame a line (with the same faint
  glow on the dark ones). The `Prometheus.exe` file's own icon stays the original.
- **Icons** — Dark, Light and the two high-contrast themes keep the plain icons; every
  retro and sci-fi theme draws them as a **wireframe**: thin lines with square ends, sharp
  corners, circles as flat-sided polygons, and a faint glow under the lines on the dark ones,
  like a vector display.
- **Scan lines** — thin lines and darker corners like an old screen, over any
  theme (fainter on the light ones). On by default; switch them off here.
  (*Teletype* was taken out — if you'd picked it, you get *Cassette futurism*.)
- **Text size:** *Normal*, *Larger* or *Largest*.

How it's built (for anyone changing the look):
- `ui/theme.py` holds every colour (named tokens with a dark and a light
  value), the button heights, font steps, icon sizes and corner radii.
  `ui/style.qss` is a template that only uses those names (`@text`,
  `@f_body`, `@r_card`…). Nothing else writes a colour or a font size.
- Colour is never on text: bars, borders, fills and icons carry it. Each
  colour has one job — amber = selected / main action, green = done,
  orange = needs a look, red = destroys something or an emergency. Text
  reaches 4.5:1 against every background and coloured marks 3:1, in both themes.
- What's selected (the open section, the open chat, a chosen answer, a
  menu item, an icon you picked) has a **filled background, and its icon
  turns amber** — no coloured bar beside it. Bars are kept for notes and
  alerts, which aren't selections.
- Buttons come in fixed heights: 28 (chips), 32 (in a row or card, list rows),
  40 (dialog actions, header), 42 (search boxes), 54 (Quick help tiles,
  situation-check answers). On a phone everything you tap is at least 48.
- Icons: one set, [Lucide](https://lucide.dev) (outline, ISC licence in
  `assets/icons/LICENSE`), drawn in the theme's colours and redrawn when it
  changes. Icon-only buttons have a tooltip and a screen-reader name.
- Anything that deletes asks first; the button says what it does
  ("Delete chat", "Wipe everything"), carries a red bar, and Cancel is the default.
- `tests/test_theme.py` checks the contrast, the template, that no colour or
  emoji is written in the screens' code, that every icon exists, and the
  rendered button heights on desktop (dark and light) and phone. Every theme
  (all six) passes the same contrast rules.

### This copy: what's here, what's missing
**Settings › This copy** lists every part of this copy of Prometheus and
whether it's there — no command lines needed:
- **The AI**: Ollama, and each model Settings uses (in this folder, in Ollama's
  own folder on this computer, or not downloaded)
- **Voice**: Piper, the voices, Whisper
- **Python packages**: each one from requirements.txt and what it's for, and
  whether Python itself is in this folder (Windows)
- **Map**: coastlines, towns, natural landmarks, heights (to which level), the
  close-up of your area, climate
- **Library**: books not imported yet, the word search index, Wikipedia
- **Check**: *Test answers on this computer* (below)
- **Storage**: the biggest folders with a bar each, and whether it fits the card

**This copy** is under **Settings › Updates** (below the update check).
Optional parts (the close-up of your area, the full Wikipedia, scanned books)
show as optional and don't count as missing. Each missing part has a button — *Download*, *Bring it in*, *Import them*,
*Set up voice*… — that runs the same tool the command line would, with what it
needs (internet, about how big, how long). Its output shows under the cards and
a bar fills as it goes; *Stop* ends it (running it again carries on where it
can). Parts the running app only reads at start offer *Restart Prometheus*
when done. One thing runs at a time.

**Test answers on this computer** runs `tools/bench.py --quick` (about 20
questions, a few minutes); **(all ~100)** runs every question — about an hour on
a graphics card. The questions come from your logs and from every section
(water, first aid, soap, shelters, crops, compass, circuits, Python, chat), plus
a few nothing can answer, where it must say it doesn't know instead of making
steps up. Each reply is checked for what it should mention and what it mustn't
(copied instructions, file names, links, repeats); the risky ones (medicine,
chemistry, water) also have their figures and safety claims checked against the
passages they were given — the same check the chat runs. The report
(`logs/bench_<date>.md`, *Open the report*) has every reply in full, a pass count
per section, and **how it compares with the run before**: the same questions,
how many pass now and then, which now pass, which now fail and why, and the
speed — so a change of model or setting shows as better or worse instead of a
feeling. `python tools/bench.py --section medical` runs one section.

**Duplicate copies — can be deleted.** Under Library it lists books that are
in the library more than once (the same file byte for byte, under any name,
in `knowledge_base/` or `prometheus_setup/`) and how much space the extra
copies take. *Delete the extra copies* asks first, then keeps one of each (the
one inside `knowledge_base/`) and deletes the rest. From a command line:
`python -m core.library.copies` lists them, `--delete` deletes the extras.

### Updates
**Settings › Updates** looks for a newer Prometheus on GitHub
(github.com/DagdaDonnDev/prometheus) and says how many updates are waiting
(each push to `main` is one). If you say so, it updates itself:
**Update and restart** saves everything, closes, brings the program to the
new version, installs any new packages, and opens Prometheus again.
**Undo last update** goes back the same way.

- Only the program changes. Chats, notes, memory, models, the map, books and
  Wikipedia are untouched (git leaves them alone).
- Once a day, the first time there's an internet connection, it checks by
  itself in the background (switch it off in Settings › Updates). It never
  installs anything on its own: a dot appears on **Settings** and the status
  line says an update is ready.
- Nothing is sent; it only downloads the new code (a few MB).
- Needs the `.git` folder (a copy made with `git clone`). No git program is
  needed: it uses dulwich, a small Python git (in requirements.txt), or git if
  that's installed.
- Code files edited by hand on a copy are saved to
  `memory/backups/code_before_update_<time>.zip` before they're replaced.
- From a command prompt in `app\`: `python -m core.app.updater --check`.
  What each update did: `logs/update.log`.

### Where the model lives
Once `prometheus/models` has a model in it, Prometheus starts its own Ollama
for it in the background (port 11435) and stops it when you close the app —
together with the model processes it started, which hold the graphics card's
memory (on Windows they're tied to Prometheus, so they also go if it crashes).
Any left behind by an earlier session are cleared at the next start; the debug
log's status lists them as "Left behind".
An Ollama app already running on your PC isn't touched, and the two don't
clash. If `prometheus/models` is empty, Prometheus uses your normal Ollama as
before.

| Command | Does |
|---------|------|
| `python -m core.ai.ollama_local --move` | Move the models Settings uses from Ollama's usual folder into `prometheus/models` |
| `python -m core.ai.ollama_local --pull <name>` | Download a model straight into `prometheus/models` |
| `python -m core.ai.ollama_local --remove <name>` | Delete a model from `prometheus/models` (not one Settings uses) |
| `python -m core.ai.ollama_local --list` | What's in `prometheus/models` |
| `python -m core.ai.ollama_local --find` | Which Ollama Prometheus will use (the copy in `app\ollama` first — setup uses this, so a USB copy is found) |
| `python -m core.ai.ollama_local --get-missing` | Download only the models Settings uses that aren't in `prometheus/models` |

If `--move` says the old copy is still in use, quit Ollama (tray icon → Quit)
and run it again to free the space.

**Typing `ollama` in a command window.** When Ollama only lives inside the
folder (a USB copy), Windows says "'ollama' is not recognized" — it isn't on
PATH, and Prometheus doesn't need it to be. Open the command window in `app\`
instead: `ollama list`, `ollama ps`, `ollama pull <name>` there run
`app\ollama.bat`, which uses the folder's Ollama and `app\models`
(PowerShell: `.\ollama list`). Same as `python -m core.ai.ollama_local --cli <args>`.

**Graphics card on a new PC.** Ollama finds NVIDIA and AMD cards by itself,
but Intel graphics and many AMD cards only work through Vulkan, which Ollama
leaves off. The first time Prometheus's own Ollama starts on a PC it reads what
Ollama found; if that was only the processor, it starts it again with Vulkan
switched on. The answer is remembered for that PC in `memory/ollama_gpu.json`
(a USB stick moves between PCs); "processor only" is checked again after a
week, in case a driver was installed. That first start can take up to a minute
longer. The debug log's Ollama status says which route this PC uses.

**Taking the USB out:** run **`Stop and eject.bat`** in the top folder. It
asks Prometheus to close (so it saves, as any close does), then stops
anything still running from that folder — Ollama and its model runners,
Python, Piper, an import or map download — closes File Explorer windows on
the drive, and ejects it. Programs from anywhere else are never touched. If
Windows still won't eject, it says so (another program has a file open there).

**Ollama stuck?** `app\stop_all.bat` (Linux/macOS: `app/stop_all.sh`) does the
same without ejecting, and frees the graphics card. Nothing is deleted;
Prometheus starts its own again next time.

### Two models: a speaker and a librarian
Prometheus runs two models side by side:

| | Model | Job |
|---|---|---|
| **Speaker** | Qwen3 1.7B (thinking off) | The only one that talks to you. Turns your message into a clear request for the librarian, then answers you in its persona |
| **Librarian** | LFM2.5 1.2B | Never talks to you. Reads the library passages and lists only the facts in them that answer the request — or says it found nothing |

A question that needs the library goes:
1. a message that names what it's about is searched as you wrote it. Only a
   follow-up that names nothing ("their missions", "pictures of that?") gets
   the speaker to write search words from the last question first — when it
   did that every time it went wrong ("hemlock" became "hemlock tree forest")
   and cost half a second. Fillers ("okay", "so", "list", "instructions")
   don't count as the subject; a message with no subject at all ("list 50
   movies") isn't looked up — the speaker just answers. A short message that points
   back ("what's the story of it?", "the game") is looked up together with
   your last question, and when the library has nothing new the speaker
   answers from the conversation so far instead of saying it doesn't know.
   It's also told what you're following on from. And the chat history is
   fitted to the model's window: a long chat plus the library passages used
   to overflow it, and the start of the chat was silently cut off; now the
   newest messages always fit and the older ones are summarised sooner
2. the library is searched two ways at once — by **meaning** (the search
   model) and by **words** (a word index over every passage, built by itself
   in the background; "plants" also finds "plant") — and the two lists are
   merged. The meaning search only ever read the first ~190 words of each
   passage and missed exact names; the word search reads all of it. Passages
   are then ranked by how much of your question they cover, with the book's
   reliability grade only as a tie-breaker (sorting by the grade let a
   well-graded manual push out the passage that answered). Only passages that
   are actually on the subject go further — your one or two key words, or half
   of three or more, must be in them, with rare words counting more ("soap"
   must be in a passage about soap-making; "wood" and "ash" alone let a paper
   mill and a tannery in). Nothing on the subject → the librarian
   isn't asked at all, and the speaker says it doesn't have it
3. no book on the subject, or a section you made yourself (like
   Entertainment)? Wikipedia is searched inside its articles too, not just by
   title ("tell me about magic the gathering" → *Magic: The Gathering*)
4. the librarian reads your question **in your own words** — not the
   speaker's rewrite of it, which added things ("soap from fat" became "soap
   from coconut oil") — and the part of each passage around your question
   (it used to get each passage's first ~125 words, often the introduction,
   not the steps), and lists the facts the passages support, with numbers,
   doses and steps copied exactly
5. the speaker answers in its own voice using only those facts. If the
   librarian says NOT FOUND anyway, the speaker reads the on-subject passages
   itself. It's told not to write links, file names or "Source:" lines — the
   sources are shown under the answer

**How-to questions** ("how do I make lye", "how do I build…", "give me every
step…") skip the librarian: the speaker gets the books' own steps, complete
and in order — from the **heading that names it** to the end of that section
("## Step 1 — Making Lye from Wood Ash" up to "Step 2 — Preparing Fat"), else
from the line that matches. It's told to give only the steps asked for (the
bench's lye answer ran on into making the soap, after the text it read had
been cut at step 2). A second book's steps go in only if that book is as much
about it as the first. (The library stores each page as one line of words, and
the heading search first only looked at line starts — it never matched a real
passage. It now finds the "#" headings anywhere in the text.) Where there's
no heading, the stretch from the matching line is used if it lays out steps
(numbered or bulleted items, or "first… then… finally"). If the books only
mention the thing and don't give the steps, the speaker is told exactly that
and asked not to write any steps of its own — with one sentence on a bow drill
in a test library it had invented seven. The debug trace's "steps from:" line
shows which route each book took (heading / lines / mention). The librarian's summaries of steps lost or mixed them
(the bench: soap "with lemon juice" and no lye). It's about a second quicker
too. Other questions (what, why, tell me about) still go through the librarian.

**How sure it is.** Before the speaker writes, four checks look at what the
library found: how trustworthy the passages are (confidence), whether there's
enough of them (sufficiency: enough / weak / conflicting / nothing), whether
they say opposite things (contradiction: "boil it" vs "do not boil it",
numbers that don't match), and then the decision: answer **directly**, answer
**carefully** (says where the library is thin or disagrees), **safe mode**
(only what's certain, and what it doesn't know), ask a question first, or
**emergency** (never toned down, even with no library). A plain, direct answer
needs all three to be good; passages that disagree are never answered
directly. Every combination is tested together (tests/test_gates_together.py).
Fixed 2026-12-04: the contradiction check read "do not boil" as also saying
"boil", and good sources that disagreed still got a direct answer.

**What the speaker is told** is kept short and plain: a few lines on how to
answer (the steps in order, amounts exactly as written, safety first for
chemistry, when to ask a question), then the library's facts **last**, right
before your message. It used to be 500+ words of ALL-CAPS rules and
numbered scripts around two facts — a 1.7B model lost the facts and repeated
the scripts ("Source status: …", "My sources disagree…") in its replies.

**Emergencies** get the passage from the heading that matches onward
("## Airway and Breathing — If person is unconscious and not breathing: 1. Tilt
head back…"); it used to start in the triage list above and, at 90 words on
low power, end before the steps. Every library passage starts at the section
whose heading names the question when there is one.

**Wikipedia** answers use the part of the article your question is about:
"what's the story of it?" gets the plot, not just the opening paragraph. An
article found by its name always counts as on the subject, whatever words the
question uses. A book counts for a named thing only if it names it ("Magic:
The Gathering", not a woodcraft book's "gathering" and "magic").

**What it's about.** "Find north **without a compass**": a compass isn't the
subject, so the navigation guide's Polaris and shadow-stick methods count
(a nautical-astronomy textbook full of compasses won before). "Every", "in
detail", "whole" say how much you want, not what about. The hand-written
guides get a small lead over old textbooks — they were written for exactly
these questions.

**Long answers.** Step-by-step and explaining answers may run to about 650
tokens (chat stays at 300, so it stays quick). If a reply still hits the
limit it says so — *"say 'go on' for the rest"* — and **go on** / **continue**
picks up where it stopped instead of starting again. "Go on" is answered as
the same kind of answer as the question it continues (a how-to stays a
how-to, from the same books), and the model is shown the end of its last
reply so it knows where to carry on; a second "go on" still knows the
subject. (It used to be treated as a new question: in Chemistry, Electronics,
Build and Navigation it went to the Training Path, which can't see the chat,
then got "explain it simply" over different passages.) The room kept free for
the reply now matches how long it may be — long answers used to push the
start of the chat out of the model's window while they were written. Replies show as
formatted text: numbered steps, **bold**, headings (they used to show the raw
`**` and `###`). If a reply starts repeating a step, it's stopped there (the
bench caught the same step three times over) — near-copies too ("…the
direction of the meridian", "…of the true meridian", "…of the magnetic
meridian"), and the last line as well.

**Think it through** (Settings → Model, off by default): on hard questions —
steps, explanations, diagnosis — the speaker reasons before answering
("Thinking it through…" shows meanwhile). Slower — a few seconds on a
graphics card, much longer on a processor — so never in low-power mode or
emergencies. Try it with `python tools/bench.py --think` and compare.

Pictures and **From:** lines under an answer come only from the passages it
actually used (the ones the librarian cited, or the on-subject ones) — not
from whatever else the search turned up. Ask for a picture ("show me a picture
of hemlock") and every on-subject passage with one counts, and the speaker is
told whether a picture is shown — so it doesn't say "I don't have pictures"
above one. It describes a picture only by its caption; without one it just says
it's there (it used to invent what the picture showed). Pictures that come with an answer must be about the subject: what's printed
on the page (caption, labels) has to mention it — a steam-boiler drawing came
with an answer about a deep cut. Page numbers like "84." don't count as
captions. You don't have to ask: when an
answer is about something a figure's caption names — a plant, a tool, a
step ("how do I make a bow drill" → "Figure 7. Bow drill") — that picture
comes with it.

**"Tell me something interesting"** (or "surprise me", "random fact") picks
an article from your Wikipedia at random and shares it, instead of handing the
question back.

**Its own name.** Ask "who are you", "who are you named after" or about its
name (even misspelt) and it answers as that name. If the name comes from
someone in history or a story, it looks them up in your Wikipedia by the
nearest spelling ("confuscious" → Confucius) and can tell you about them.

Small talk skips all of this, so it's as quick as before. Emergencies skip
step 1 and the speaker reads the field-manual passages word for word. A
looked-up answer takes roughly half a second to a second longer; the chat
stamp shows where the time went ("request 300 ms, librarian 450 ms").

If the librarian can't be reached (Ollama down, model not downloaded), the
speaker reads the passages itself, as before.

### Low-power mode (automatic)
Once the models have loaded, Prometheus checks the computer — memory,
processor, graphics card — and asks Ollama whether the models are actually on
the graphics card. If they're running on the processor (an Orange Pi, an old
laptop, a PC without a usable graphics card), **low-power mode** turns on and
a note in the chat says why. It keeps answers quick by:
- skipping the speaker's separate request to the librarian (the librarian
  still checks the facts),
- reading 2 shorter library passages instead of 3, and the librarian less,
- keeping 10 messages of chat history instead of 20,
- slightly shorter replies.

**Settings → Model → Performance**: *Automatic* (recommended), *Full* or
*Low power*. The same page shows what was found ("8 cores · 16 GB memory · no
graphics card found"). The note only appears when the automatic choice changes.

**When Ollama can't say** where the models are (an older Ollama, an unusual
setup), Prometheus says so instead of guessing quietly — every start, in the
status line: it reads
"Ollama didn't say whether it uses the graphics card — full power until the
replies' own speed says otherwise" (or low power straight away on a small
processor with no graphics card). Then every reply's speed is measured: two
replies in a row at processor speed (reading under 500 tokens a second, or
writing under 25 — the graphics card does about 7,000 and 100) and, on
*Automatic*, it switches to low power with a note saying why. It remembers
this, so the next start begins in low power while Ollama still can't say. On
*Full* it tells you instead of switching.

### Battery saver

On battery only (Settings → Model → Battery saver, on by default):
- at or under **30 %** — low-power mode (leaner answers) until you plug in;
- at or under **10 %** — the AI is off: its model is unloaded, which is where the power
  goes. Quick help's guides, the Map, the Tools and plain commands ("how far is…",
  "log that…", "what's 12 x 7") still work; questions get a line saying the AI is off.
- Plug in (or charge 5 points past the line) and it's back to normal, model and all.
You › Status shows the battery and the time left. Both levels can be changed.

### Why replies are sometimes quick and sometimes slow
Almost always: whether the AI fits on the graphics card. On the card it reads
a 1,300-word prompt in a fifth of a second; when the card's memory is full,
Ollama quietly runs part (or all) of the model on the processor, many times
slower (the owner's logs: 0.19 s on the card, 6.3 s otherwise, for the same
length). After each reply Prometheus asks Ollama how much of the speaker is on
the card, and when part of it isn't, the status line says so (once, not after
every reply) — close programs using the card, or choose a smaller speaker.
Also slower: the first reply after starting (the model loads), long library
answers (more to read), and *Think it through*.

### Choosing the models
Settings → Model has a box for the **speaker** and one for the **librarian**,
listing the models installed in Ollama (get one with
`python -m core.ai.ollama_local --pull <name>`). Untick **Use the librarian** to go
back to one model reading the library itself. **Check Ollama** tests the
address you've typed. Changes apply as soon as you save; no restart needed.
`setup.bat` / `setup.sh` download both (about 2.1 GB together).

If Ollama isn't reachable, the status bar says so in plain words and checks
again every 10 seconds, so starting Ollama after Prometheus is fine. If a model
isn't installed, it shows the exact command to get it.

**A bigger speaker: `qwen3:4b-instruct`.** Compared with the default on the
same questions, the same library and the same seed, with the real models:

| | qwen3:1.7b (default) | qwen3:4b-instruct |
|---|---|---|
| Library missing the steps | made them up ("1 cup of vegetable oil", "140°F", "1/2 cup potassium hydroxide" for soap; five steps for a bow drill from one sentence) | said the library doesn't have them; gave only the one sentence it had |
| Chat | "That's a cute name… Let me know if there's anything else I can help with!" | "Mhm. Thunder's loud, right?"; asked the dog's name: "Biscuit." |
| Emergency steps | right | right, one step more complete |
| Writing speed | 1× | about ½× (still quick on a graphics card) |
| Space | 1.4 GB | 2.5 GB (+1.1 GB on disk, ~+1.2 GB graphics memory) |

To use it: `python -m core.ai.ollama_local --pull qwen3:4b-instruct`, then pick
it as the speaker in Settings → Model. Keep the librarian on LFM2.5 (made for
pulling facts out of text, and quickest). Then delete the one you replaced:
`python -m core.ai.ollama_local --remove qwen3:4b` (it won't delete a model
Settings still uses; files shared with another model are kept).

**Not plain `qwen3:4b`**: that name is now a *thinking-only* model — it writes
its reasoning before every answer, even when told not to ("We are in a
conversation where Ethan asks 'who are you'…", then out of room before the
answer). Prometheus now checks each model once at startup with a one-line
question; one that always thinks is asked to think out of sight ("Thinking it
through…" shows meanwhile, given room to finish), and a note in the chat says
which faster model to use instead. A reply where the reasoning slipped through
anyway is cut back to the answer.

### Tools
A page of calculators that work without the AI (Chat · Library · Map · **Tools**
· You · Settings).
- **Calculator**: buttons or the keyboard (Enter works it out), + − × ÷, %,
  brackets, powers (`^` or `²`), √, `5!`, memory (MC MR M+ M−), and a **More**
  row: sin cos tan (degrees or radians) log ln π and `ans` (the last answer).
  The answer shows as you type; the history on the right keeps past sums
  (click one to use it again) and is kept between runs, with the memory. Copy
  takes the answer. Its own parser works the sum out — never Python's `eval`,
  so a typed sum can only ever be a sum — and says plainly what's wrong ("can't
  divide by 0", "a bracket isn't closed"). −2² is −4, as on paper.
- **Water**: litres a person needs a day (3 at rest in mild weather, more in
  heat and hard work), for everyone, and how many days what you have lasts;
  bleach drops for a container (2 a litre, 4 if cloudy — the library's water
  guide) and boiling time for your height above the sea.
- **Food energy**: calories a day from weight, work and cold.
- **Solar and battery**: list what you run (watts × hours) → the panel and
  battery you need, from how much sun your latitude gets that month (clear-sky
  sunlight × typical cloud; checked against Dublin's measured 0.6 in December
  and 5 in June).
- **Walking**: time on foot for a distance and climb (Naismith's rule, +25 %
  for a heavy load or rough ground), and whether you'll be there before sunset.
- **Units**: length, weight, volume, area, speed, temperature.
- **Signalling**: type a message → its Morse (· and –); *Flash it* on a lamp
  panel, *Whole screen* turns the screen into the lamp (Esc stops it), *SOS* in
  one press, *Beep too* (a tone of the right length on Windows), speed in words
  a minute with the torch timing spelled out. *Read a signal*: type the dots and
  dashes you see → the letters. And the signals rescuers look for: three of
  anything, SOS, the mountain distress signal, ground-to-air marks, aiming a
  signal mirror, the whistle.

Where you are fills in the usual temperature for the month, the ground's
height and the latitude. Every answer says how it's worked out; they're
estimates and say so.

### Code: working it out with a program (sandboxed)

Off until you tick **Settings → Model → Allow Prometheus to write and test code
(sandboxed)**. Even then it's only used when you ask, so ordinary answers stay as
fast as before:
- the **</>** button by the message box (amber when on — the box then says
  "Write a script or ask Prometheus to solve a calculation…"), or
- a message that plainly asks: "calculate…", "simulate…", "write a script…",
  "cross-reference…", "voltage drop", or a `.csv` / `.json` file by name.

What happens: Prometheus writes a short Python program and a card shows it —
what it works out, the code, **Run code** / **Cancel**. Run → the result and what it
printed appear on the card, and Prometheus answers from that. An error gets one
fix (shown and run straight away); if that fails too it says it couldn't work it
out. Cancel → it answers the normal way. "Run its code without asking" (same
Settings page) skips the button but still shows the code for 1.5 s first.

It can retrace its steps: the program and what it printed stay with the answer, and
the model sees them in later turns — "now do it for 24 V" changes that program
instead of starting again, and "why 0.88?" is answered from what actually ran.

A file named in the message (found as written, or in `memory/personal_docs/`)
is copied in as `input.csv` / `input.json` — the only file the code can read.
An `output.csv` it writes is kept in `memory/sandbox_results/<time>/`.

How it's contained (`core/sandbox.py`):
- its own Python process in `memory/sandbox/`, emptied before and after; 5 s
  (10 s when it uses numpy/pandas/sympy), 512 MB, printed output capped;
- the code may import only maths/data modules (math, statistics, datetime, json,
  csv, re … numpy, pandas, sympy) — os, sys, subprocess, socket, shutil, pathlib are
  refused;
- an audit hook that can't be removed refuses, for the code and every library
  it calls: starting programs, network connections, ctypes, opening files
  outside the folder (or Python itself), writing anything but `output.*`;
- Linux: no network at all (`unshare`), memory/file-size limits. Windows: a job
  object (512 MB, one process only, closed with Prometheus). Docker (with the
  `python:3.12-alpine` image already pulled — it can't download offline) or
  firejail, when there, wrap the whole run: no network, 512 MB, 64 processes.

### Planting calendar

Tools › **Planting**, for where you are (set on the Map): when frosts usually end
and start, how long the growing season is, what to sow or plant this month, and
a year chart of 14 common crops — filled = sow or plant outside, outlined = start
indoors. **Ask the farming books about this month** sends the question to Farming.

Worked out from the map's climate data (`core/app/planting.py`): frost is likely
while the average night low is under 4 °C; the growing season is the days averaging
5 °C or more; tender crops only go out after the last frost (with a margin) and
need enough frost-free days to ripen. Sowing times are common seed-packet timings —
estimates, and the page says so.

### Night sky (star finder)

Tools › **Night sky**: what's in the sky where you are — now, or up to six hours on.
A round chart (the middle is straight overhead, the edge the horizon, north at the
top, east on the left as when you look up; planets and the moon have a ring round
them), the list in words ("Saturn — south-west, 31° up · steady, pale yellow"), and
how to find north by the North Star — or south by the Southern Cross below the
equator. Ask in the chat too: "what planets are up?", "how do I find north by the stars?".

Worked out on the device (`core/app/stars.py`): the ~40 brightest stars, the planets
from JPL's approximate orbital elements, the moon from a short series; checked against
known oppositions, Venus's greatest elongations and the North Star's height.

### Quick help
**Step by step — works without the AI.** Ten guides with fixed words, one
step per screen in big type, so they work when the models can't (Ollama won't
start, the battery's too low, no time to type): Not breathing (CPR), Severe
bleeding, Choking, Burns, Too cold (hypothermia), Shock, Unconscious but
breathing, Safe water, Fire, Shelter.
- *Next* / *Previous*, or the arrow keys and Space; Esc back to the list.
- **CPR** has a beat at 110 pushes a minute with a count to 30, then "2
  breaths" (tick *Beep with each push* for sound).
- Steps where time matters have a **countdown**: 10 minutes pressing on a
  wound, 20 minutes cooling a burn, 30 minutes for bleach in water, and a
  repeating 1-minute "check their breathing".
- **Tourniquet**: *Note the time now* → "On at 14:32 · 12 min ago".
- Steps link to the guide they lead to (choking → CPR, bleeding → shock).
- The last step offers *Ask the AI about this* when the AI is running.
- If the AI can't answer a message about one of these (can't reach Ollama),
  the matching guide opens by itself — for the medical ones — or the chat
  says which guide has the steps.

Standard first-aid steps (current European Resuscitation Council / Red Cross
guidance); amounts match the library's own guides. Fixed on the way: the
library's emergency guide gave CPR breaths before compressions at 100 a
minute — now compressions first, 30 and 2, 100–120 a minute.

**Or ask the AI:** 16 urgent questions in 4 groups. Tap one (or Tab to it and
press Enter) — it opens the right section and asks straight away.

- **Survival:** Water, Fire, Shelter, Food
- **Medical:** Bleeding, Fever, Fracture, Infection (red icons: emergencies)
- **Navigation:** Find north, Where am I, Signal, Weather
- **Build and resources:** Power, Tools, Soap, Ferment

### Status
**You › Status** (what You opens on) — everything that matters right now on
one screen, no typing:
- anything urgent first (an injury or danger noted earlier, with a red bar)
- **Where you are**: the place, coordinates both ways, ground height
- **Daylight**: light left today (or how long until sunrise), sunrise and
  sunset, the moon
- **Today here**: the month's usual temperatures, frost, any weather report
- **Water**: the nearest spring, well or waterfall on the map, how far and
  which way, and the next one
- **Your priorities**: the top three from the situation check
- **Battery**: how much is left, charging or not, and whether low power mode
  is on (Windows, Linux and a Pi that reports one, Mac)
- **Waypoints**: the nearest, with distance, bearing and walking time, and
  your trail so far

It refreshes when you open it and every minute while it's open.

### Asking Prometheus to do things in the app

Plain commands are done straight away — no model, so they're instant and work
even when the AI isn't running:

| Say | It does |
|-----|---------|
| say "Insufficient data." (the line in quotes) | says exactly that, in the current voice and character — for a character's own lines |
| "what's 12 x 7", "15% of 200" | the sum |
| "convert 5 miles to km", "how many cups in a litre?" | the conversion |
| "when's sunset?", "how much daylight is left?", "moon phase" | from where you are on the map |
| "what's in the sky?", "which planets are up?", "how do I find north by the stars?" | from the star finder |
| "how far is Errigal?", "which way is the old mill?" | distance, bearing, walking time with the climb |
| "where's the nearest water?", "how high am I?" | from the map's landmarks and heights |
| "take note that John's carrying capacity is 80 kg", "note that Mary is allergic to nuts", "remember that John has a bad knee" | saved on their people card (no card yet → a button makes one) |
| "log that we found a spring by the old mill" | a journal entry, with the day, place and weather |
| "save this spot as camp" | a waypoint where you are |

Anything it saves says exactly what it saved, with **Undo** under it. Something
it only *noticed* in passing still goes to You › Review, as before.

**Anything else, in your own words.** Every other message goes to the AI with a
list of the app's tools, and it uses them itself when the answer depends on
them. For example, "how long to walk to Llyn Padarn, and will I make it before
dark?" makes it look at the map, which includes the daylight left. "Could Mary
take amoxicillin?" makes it read Mary's card.
- **Looking things up**: sums, units, distance and walking time to a place or
  waypoint, nearest water, height, places on the map, sunrise and sunset,
  moon, night sky, the usual weather, what to plant this month, your journal,
  a person's card, its study notes, and (with the sandbox on) a short Python
  program.
- **Saving things** (a card, a journal entry, a waypoint) happens only when you
  ask, and each one gets **Undo**, the same as the plain commands.
- While it works, the chat says what it's doing ("Looked at the map…"). Under
  the answer, "Used: …" lists the tools, and what they returned stays with the
  message, so a follow-up ("and back?") starts from it.
- A line like "I'll check the map…" before it looks something up isn't shown
  or spoken.
- It's never told about the tools in an emergency, on low power, or while the
  two models keep swapping on the graphics card.
- Switch it off in **Settings › Model › Let it use the app's tools itself**.
- The tools add about 1,400 words of instructions to read. Ollama keeps them
  in memory between messages, so only the first message pays for them.
- Checked with qwen3:4b-instruct. It picked the right tool for "how far, and
  before dark?", "when did we last find water?", "is Mary ok to take
  amoxicillin?" (her card says penicillin), "17.5 litres for 3 people for 4
  days" and "remember that Tom can carry 25 kg". It used none for "capital of
  France" or "explain a bow drill".
- A model Ollama says can't use tools just answers without them.

### Answers that could hurt someone are checked against the books

Medical and chemistry sections, emergencies and diagnosis, and questions about
doses, poisons, eating wild plants, purifying water, lye, fuel and the like are
checked against the books after the answer appears, so the answer itself isn't
slowed down:
- Each sentence with a number, a dose, a time, or a claim like "safe to eat"
  or "do not…" is looked for in the passages the answer was given. Its numbers
  must all be there (½, 1/2, 0.5 and "half" count as the same), with most of
  its words.
- The small model then double-checks only the sentences that failed, all in
  one go, so a fair rewording isn't flagged. For example, "4 drops if it's
  cloudy" is fine when the book says "double the dose".
- What's left is listed under the answer, behind a warning bar: "Not in your
  books — check before relying on it", followed by the lines. It's saved with
  the chat and shows again when you reopen it.
- If no book covered a high-risk question at all, it says the answer is from
  the model's own memory.
- Checked with the real model: in an answer about bleach and boiling, it kept
  "boil for at least 10 minutes" (the book says 1) and an iodine dose the book
  doesn't give, and cleared the rest. That took about 3 s on a 4-core
  processor, after the answer had appeared.

### Journal

You › **Journal**: write down what happened — or hold the mic button and say it;
Whisper writes it into the box so you can fix it before **Save entry**.

- Each entry gets the time, the day number, where you are (the place you set on
  the map) and the weather you reported there today — the place and weather boxes
  are filled in for you and can be changed.
- Below: Today / Yesterday / This week / Earlier, a search box, and per entry
  **Read aloud** (the voice), **Edit**, **Delete**. You › Status shows the newest.
- Kept in `memory/journal.sqlite` — on this device and in the backups. With an
  Obsidian vault set, each day is also a note there (below).
- **On the map:** an entry saved with a place shows as a small page pin (dated,
  from zoomed-in a little). Tap near one and the map's side panel lists
  *From your journal* — the entries written within 1 km of that spot.
- Prometheus reads it when a question looks back at what happened ("when did we
  last find water?", "what did I write yesterday?"): the entries on that subject,
  newest first, with when and where. Settings → You → "Let Prometheus read my
  journal…" turns that off.

### People

You › **People**: a card for each person in your group — name, relation, skills,
allergies, conditions, medications, blood type, carrying capacity, notes. Each
change saves itself a moment after you stop typing (lists take commas: "penicillin,
nuts").

- Every card is its own file, `memory/people/<Name>.md` — the fields as properties
  at the top, your notes below. You can edit it in any text editor.
- With an Obsidian vault set, the cards are also in `Prometheus/People/` there.
  Edits on either side come back on the next sync (on closing, or Settings →
  Obsidian → Update now); a card deleted on one side goes from the other.
- Medical answers are told everyone's allergies, conditions and medications;
  any answer that names someone ("can John carry the water?") gets their whole
  card. Nobody named and nothing medical → nothing is added, so answers stay quick.

**Skills bank.** Each card also keeps what the person can do: **certifications**
(First Aid Level 2, Forklift License), **languages** (English (native), Spanish
(fluent)), **tools** they can use (table saw, chainsaw, Excel), and **availability**,
**clearance** and an **emergency contact**. Old cards simply show these empty. In
the file and in Obsidian, certifications, languages and tools are lists and the
other three plain text.

- **Find someone**: the search box over the list — type "Spanish" and only the
  people who speak it show, with what matched ("John — Spanish (fluent)").
- **At a glance**: the top of each card lists their skills, certifications,
  languages, tools and availability, one per line.
- **Ask**: "who knows first aid?", "does anyone speak Spanish?", "who can use a
  table saw?" are answered straight from the cards, and "what is Mary's
  emergency contact?" reads the card. "Note that John speaks Irish", "note that
  Mary is certified in first aid", "note that Tom can use a chainsaw" add to the
  card, with Undo. Answers that need it are told who has the skill (or, when
  nobody does, what the cards do list).
- **You › Status › Team skills at a glance**: every skill, certification,
  language and tool across the cards with how many people have it — "First Aid
  (3 people), Spanish (2 people)" ("First Aid Level 2" counts as First Aid when
  someone else's card says just First Aid; "(fluent)" and "(basic)" count as one).

### Rota

You › **Rota** appears once there's a group (two or more people cards):
- **Night watch** — from and to, shift length, who's on (a tick each); tonight's slots.
- **Chores today** — the jobs (commas between) and who does which today.
- **Out and back** — who's going where and back by when; **Back** when they return.
  Anyone late gets a warning mark here and a line on You › Status.
Turns move on one place each day (the day number), so nobody always gets the 2–4 am
watch. Kept in `memory/rota.json`.

### Situation Check
5 questions, whenever you want them (You › Situation check, or the card in
an empty Survival section):
surroundings → temperature → injury → companions → supplies.
Every answer is a whole-row button; Back shows your earlier answer marked.
Generates a numbered, prioritised action list specific to your exact situation
(life-threatening ones have a red bar). Click a priority — or Tab to it and
press Enter — to open the section that helps.

### Skills
57 skills across 8 rebuild stages with prerequisite dependencies. Click
anywhere on a skill's row to tick it; a locked one shows what it needs when you
point at the lock. A finished stage gets a green bar.

```
Stage 0 — Immediate Survival    Stage 1 — Stone Age
Stage 2 — Neolithic             Stage 3 — Bronze Age
Stage 4 — Iron Age              Stage 5 — Medieval
Stage 6 — Industrial            Stage 7 — Electrical Age
```

Completing skills unlocks dependent ones. Progress saved persistently.

### Confidence Scoring
Every knowledge chunk is scored 0–100 based on source reliability.
Sources ranked: field-tested manuals > historical practical > synthesis > Wikipedia.
Critical queries (medical, water, poison, radiation) require two independent
source confirmations. Model told briefly when confidence is low (no book file
names — they ended up in replies).

**Disagreeing passages** are flagged only when two passages that mention the
subject say opposite things about it (edible / poisonous, boil / don't boil)
or give amounts in the same unit more than 2× apart. It used to fire on any
"do" next to any "do not", and compared milligrams with minutes.

### Automatic Backup
When you close it: a backup to `memory/backups/` (one zip: memory, settings,
chats) — but **at most one a day**: closing again the same day replaces that
day's, and nothing is made when nothing changed since the last one. Kept: the
last 7 days, then one a week for 4 more weeks, plus the last 5 taken before a
reset (every 30 closes used to be kept — a few restarts pushed out last
week's). On startup: validates all JSON files (read as UTF-8) —
auto-restores from the latest backup if any file is corrupted. With a big
library the import record alone is tens of MB, so plain copies came to ~1 GB;
zipped it's about a tenth (older backup folders are zipped at the next close).

### Closing
The window goes as soon as you close it; saving, the Obsidian notes and the
backup happen out of sight. Jobs still running in the background (a model
loading, the library index) get 2 seconds between them, then the app leaves
without waiting for them — everything is saved by then. How long each step
took is written to `logs/close.log`; if closing is ever slow, that file
names the step.

### Remembering the conversation
Owner: *"it has a very hard time remembering things it previously said"*.
Four things changed:

- **Twice the room.** Prometheus's own Ollama server keeps the conversation's
  memory at 8 bits instead of 16 (`OLLAMA_KV_CACHE_TYPE=q8_0` — half the video
  memory per word), so the speaker holds **8,192 tokens** of chat in what 4,096
  took. Low-power mode and someone else's Ollama stay at 4,096. Before, three
  long answers plus one question's library passages filled it.
- **Nothing is deleted.** The summary used to *replace* the oldest messages —
  they vanished from the chat and the model for good. Now every message stays
  (and stays on screen); the summary only stands in for what no longer fits,
  and is written in the background as soon as anything leaves the model's
  view (it used to wait for 10+ messages, so for a while answers just
  disappeared). It keeps what **it told you** — the advice, steps, amounts
  and names — as well as what you said; each summary reads no more than the
  small model can hold at once (ten long answers went in together before, and
  it only saw the end).
- **Earlier lines come back.** When a question touches something said earlier
  that's no longer in the model's view, the matching lines go with the
  question ("From earlier in this chat… You said: '5 drops of iodine per
  canteen…'"). "What did you tell me about…", "remind me what you said…", "do
  you remember…" are answered from the conversation, not the books.
- **The reply's room is real.** The space kept free in the window matches how
  long the reply may be (650 tokens for steps, more when thinking it through),
  not 300.

---

## Raspberry Pi Setup

```bash
# Install Ollama (ARM build)
curl -fsSL https://ollama.ai/install.sh | sh
ollama pull hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF

# Install Python dependencies
python3 -m pip install -r requirements.txt --break-system-packages

# Auto-start on boot — add to /etc/rc.local before exit 0:
# ollama serve &
# sleep 5 && /home/pi/prometheus/prometheus.sh &
```

Power: ~5W idle on Pi 5. A 20W panel + 10,000mAh bank runs it all day.
For a go-bag device, add a small e-ink or sunlight-readable screen.

---

## System Requirements

| | Minimum | Recommended |
|-|---------|-------------|
| RAM | 4GB | 8GB |
| Storage | 4GB free | 16GB free |
| CPU | Any 2015+ | Any 2018+ |
| OS | Linux, Windows, macOS | Linux |
| Python | 3.9+ | 3.11+ |

---

## Storage Breakdown

| Component | Approximate Size |
|-----------|-----------------|
| LFM2.5 1.2B Instruct (via Ollama, default) | ~730MB |
| Faster-Whisper Tiny STT | ~75MB |
| Piper TTS voice | ~100MB |
| Sentence-transformers embedding model | ~90MB |
| ChromaDB vector index | ~1.9GB+ |
| Knowledge base (after bootstrap + ingest) | ~1.9GB–2GB |
| English Wikipedia, top 1M articles (optional) | ~15GB (27GB download, deletable) |
| App code + UI | ~2MB |
| **Total typical | ~5GB** |

---

## Ingest Reference

```bash
python tools/ingest.py                                  # index all new files
python tools/ingest.py --rebuild                        # clear and reindex everything
python tools/ingest.py --source medical                 # one domain only
python tools/ingest.py --stats                          # knowledge base statistics
python tools/ingest.py --wikipedia FILE.xml.bz2         # ingest Wikipedia XML dump
python tools/ingest.py --wikipedia FILE.xml.bz2 --max-articles 50000
python tools/ingest.py --init                           # create folder structure only
python tools/ingest.py --library-index                  # rebuild the word search (the app does this itself)
python tools/ingest.py --figures                        # note figure pages + captions (pictures)
```

The **word search** lives in `memory/library_search.sqlite`. It's built from
`memory/chunks_fallback.json` (written by every ingest) — after an ingest
that added something (a run that found nothing new leaves it as it is;
`--library-index` always rebuilds), and by the app itself in the background
whenever the library has changed (25,000 passages: about 5 s to build, ~10 ms
per search). Once it's there the
app no longer reads the whole chunks file into memory at startup.

**Rebuilt while Prometheus has it open (Windows):** Windows won't replace a
file another program has open, so an import run while the window is open used
to stop with "Access is denied … library_search.building". Now the new file
waits beside the old one as `….next` — the window reads it straight away, and
it takes its place when Prometheus next starts. The map downloads
(`locations.db`, `local.sqlite`, `climate.sqlite`) and the Wikipedia build do
the same.

**Scanned books** (pictures of pages, no text in them, common with archive.org
scans) are **read by text recognition** when they're imported, offline:
- The text recognition is RapidOCR (`rapidocr_onnxruntime` in
  requirements.txt, about 80 MB with its models).
- Each page becomes text with its page number, so answers quote it, "From"
  opens the right page, and the page pictures work as for any PDF.
- It takes about 1.5 s a page on a 4-core processor, and the import shows
  "page 30 of 412" as it goes.
- On a clean test scan it got every word right except "2,000" read as "2,0o0".
- Books set aside before as "no text in it": Settings › This copy ›
  *Scanned books* › **Read them** (or `python tools/ingest.py --ocr`).
- Without text recognition installed, a scanned book is noted once ("no text
  in it — install text recognition to read it") instead of being skipped
  silently and tried again every time. Settings › This copy lists it as
  scanned, not "not imported".
- A book that can't be read at all is noted the same way, and the rest of the
  import carries on.

**Upgrading from v19 or earlier:** run `python tools/ingest.py` once. It indexes the new
`scientific_reference/` folder (needed by the Training Path) and, with the v22
cleaner, keeps formulas intact (`=`, `+`, `×`, `²` used to be stripped). For the
formula fix to apply to sources indexed earlier, run `python tools/ingest.py --rebuild`.

Re-running `tools/ingest.py` keeps the index matching the folder:
- an edited file's old entries are replaced, not duplicated;
- a deleted file's entries are removed;
- the same file under two names (same contents) is indexed once — otherwise one
  book would count as two independent sources. Delete the extra copy to stop the
  warning.

---

## Project Structure

```
prometheus/
├── Prometheus.exe             # Windows: double-click to start (tools/build_exe.py)
├── prometheus.sh              # Linux / macOS / Pi: start it
└── app/                       # everything below
├── main.py                    # Entry point
├── setup.bat / setup.sh       # One-step install (Windows / Linux, macOS, Pi)
├── tools/bootstrap.py               # One-time downloader (self-deletes after use)
├── tools/bootstrap_map.py           # Offline map data (see "The map")
├── tools/ingest.py                  # Knowledge base indexing pipeline
├── tools/generate_reference.py      # Printable emergency PDF generator
├── tools/build_exe.py               # Prometheus.exe: the launcher + icon (MinGW)
├── tools/bench.py                   # real questions through the real models → logs/bench_*.md
├── tools/launcher/                  # the launcher's C source and icon/file details
├── tools/move_into_app.py           # one-time move from the old layout
├── tools/build_apk.py               # the phone app's staging, themes and icons (packaging/android builds it)
├── requirements.txt
├── README.md
├── CLAUDE.md                  # Working notes for AI-assisted development
│
├── core/
│   ├── pipeline.py            # Decision layers in one place (no UI code)
│   ├── wiki_lookup.py         # Wikipedia by title (chat background, Library)
│   ├── library_index.py       # word search over every book passage (SQLite FTS5) + rank merging
│   ├── search_all.py          # Library search: books + notes + Wikipedia, each with its source
│   ├── wiki_index.py          # Full-text search over every article (SQLite FTS5)
│   ├── tone.py                # Reads the tone of each chat message
│   ├── embedder.py            # One shared text-embedding model, offline once cached
│   ├── platform_info.py       # Android / phone-layout detection
│   ├── intent_router.py       # 10 intents, domain tiers, Training Path flag
│   ├── rag.py                 # Tiered knowledge search, image lookup
│   ├── figures.py             # Which book pages have a picture on them
│   ├── sufficiency_gate.py    # SUFFICIENT / WEAK / CONFLICTING / NONE
│   ├── contradiction.py       # Opposing-claim and numeric conflict checks
│   ├── decision_gate.py       # EMERGENCY / SAFE_MODE / CLARIFY / CAUTIOUS / DIRECT
│   ├── llm_bounds.py          # Per-tab constraints, companion personality
│   ├── memory_filter.py       # Only the most relevant memory goes in the prompt
│   ├── llm.py                 # Ollama streaming, intent temperatures, prompt order
│   ├── tracer.py              # Query traces, speak-start + full timing
│   ├── eval_harness.py        # 22 deterministic decision-layer checks
│   ├── training/              # Training Path
│   │   ├── axiom_seeds.py     #   38 concepts: laws, direct and composite results
│   │   ├── graph.py           #   Confidence DAG, caps, quarantine, lemmas
│   │   ├── engine.py          #   Anchors, derivation, checks, gap types
│   │   └── session.py         #   Your verdicts, trusted-result promotion
│   ├── backup.py              # Automatic backup and restore
│   ├── confidence.py          # Source confidence scoring + redundancy checking
│   ├── config.py              # Settings, model per tab
│   ├── context_manager.py     # Rolling conversation summaries
│   ├── map_engine.py          # Offline maps, biome and resource context
│   ├── memory.py              # Persistent user state
│   ├── p2p.py                 # Local-network messaging (off — core/app/features.py)
│   ├── features.py            # Feature switches (P2P_ENABLED = False; design: docs/plans/p2p.md)
│   ├── stt.py                 # Faster-Whisper speech-to-text
│   ├── tabs.py                # Tab definitions and management
│   ├── tts.py                 # Piper text-to-speech (streaming)
│   └── voice_manager.py       # Voice model management
│
├── ui/
│   ├── main_window.py         # Window, query fork, both paths
│   ├── layout_helpers.py      # Desktop vs phone dialog sizing
│   ├── workers.py             # LLMWorker, TrainingWorker, InitWorker
│   ├── chat_view.py           # Messages, timing stamp, "Researching…" line, sources + page images
│   ├── welcome.py             # Empty-tab welcome panel
│   ├── wiki_search.py         # Library → Search view: books, notes, Wikipedia — read, ask about it
│   ├── dev_panel.py           # Ctrl+D observability
│   ├── assessment.py          # Situation assessment mode
│   ├── doc_context.py         # Personal document manager
│   ├── input_bar.py           # Text and voice input, stop button
│   ├── map_view.py            # Offline map
│   ├── messages_view.py       # Local-network messages
│   ├── quick_access.py        # 16-button critical action panel
│   ├── settings_dialog.py     # Settings dialog
│   ├── sidebar.py             # Situation panel
│   ├── skill_tree.py          # Civilisation rebuild tracker
│   ├── style.qss              # Dark amber theme
│   └── tab_bar.py             # Tab navigation
│
├── tests/
│   └── test_training.py       # python -m unittest discover tests
│
├── knowledge_base/            # Populated by tools/bootstrap.py + tools/ingest.py
│   ├── scientific_reference/  # In the repo — Training Path anchors
│   ├── [28 more domain folders]
│   └── wikipedia/             # Optional — populated separately
│
├── voices/                    # Piper voice models (.onnx + .json)
│
└── memory/                    # Auto-created on first run
    ├── config.json
    ├── user_memory.json
    ├── tabs.json              # sections + each one's open chat
    ├── chats/<section>/       # old chats, one file each
    ├── training/              # graph.json (learning), history.json (attempts)
    ├── query_traces.jsonl     # Every query trace, incl. speak-start
    ├── backups/               # One a day: last 7 days + 4 weekly + 5 before resets
    ├── personal_docs/         # Uploaded personal documents
    ├── personal_chroma_db/    # Personal document vectors
    ├── chroma_db/             # Main knowledge base vectors
    └── model_cache/           # Embedding model cache
```

## Debug run (temporary)
**Hold Shift while opening `Prometheus.exe`** (or double-click
`app\debug_run.bat`). It runs Prometheus normally in a window. When you close it,
`app\logs\run_<date>_<time>.log` holds your Python/PySide6/Ollama versions, the
installed and loaded models, your settings, everything the app printed
(errors included) and the last 10 replies with where each wait came from —
and what each model said: the speaker's request to the librarian, the facts the
librarian found (or NOT FOUND, with what it actually wrote), how long the
librarian took to load, read and write, the reply you got, and any pictures shown.
It also shows your graphics card's memory and what's using it (NVIDIA cards).

**Graphics card too full for both models.** The speaker and the librarian need
about 2.7 GB of graphics memory together. If other programs leave less than
that, Ollama keeps unloading one model to load the other — 1.5–3 s every step,
and most of each model runs on the processor. Prometheus notices this (a model
that has to be loaded again) and uses one model for the rest of that run; the
status bar says so. To get both back, close what's using the card (Task
Manager → Performance → GPU shows how much is used). An Ollama left over on
Prometheus's own ports from an earlier run is stopped at start, since it can
hold graphics memory too.
It also says which Ollama program is used, whether every model file is in
`app\models`, which Ollama is running on Prometheus's ports (and whether it's
the one reading your models), and the last lines Prometheus's own Ollama
printed (`app\logs\ollama_serve.log`). If Prometheus stops while starting,
`Prometheus.exe` offers the debug run itself. The
folder opens with the file selected, ready to send. `logs/` isn't committed.

## Testing

```bash
python -m unittest discover tests                                  # Training Path
python -c "from core.answers.eval_harness import EvalHarness; EvalHarness().run_all()"   # decision layers
```
Both also run from the Dev Panel → Eval. Neither needs Ollama.

### Bench — real questions, real models
```bash
python tools/bench.py             # all ~100 questions (an hour on a graphics card)
python tools/bench.py --quick     # the ~20 most telling ones, a few minutes
python tools/bench.py --think     # with "Think it through" on, to compare
```
Asks a fixed set of real questions — from the owner's own logs: lye from wood
ash, soap from fat, "he's not breathing", a water hemlock picture, a log
shelter, Halo and a follow-up about its story, Magic: The Gathering, "who are
you", remembering your dog's name, "go on" — through exactly what the window
does, with the real models, in fresh chats (your own chats and memory aren't
touched). Each reply is checked: does it mention what it should, does it avoid
copied instructions, file names and links, did a picture come with it, how
long until it started speaking. Writes `logs\bench_<date>_<time>.md` with every
reply in full, the librarian's facts, sources, pictures and timings — send
that file after an update.

---

## Philosophy

**Knowledge should be resilient.**
If the internet dies, human knowledge shouldn't die with it.

**Honesty matters more than false confidence.**
A system that says "I'm uncertain — verify before acting" is worth more
than one that answers everything with unwarranted authority.

**People need companionship, not just information.**
Isolation kills as surely as injury. Keeping someone psychologically functional
long enough to find other people is as important as telling them how to purify water.
Prometheus is a bridge to real human connection, not a replacement for it.

---

*Bringing fire back to humanity.*
