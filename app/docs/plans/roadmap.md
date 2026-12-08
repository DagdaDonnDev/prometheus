<!--
The owner's plan for what comes next (agreed 2026-12-04, planning stage — nothing here is built yet).
Build order is at the bottom. P2P has its own design: p2p.md.
-->

# Prometheus — what's next

## 1. Source to page
Under each answer, "From: …" becomes links — one per book and page ("Bushcraft Manual, p. 112").
A click opens the Library reader at that page with the passage the answer used highlighted.
Wikipedia sources open the article.

- Sources become records, not labels: folder, file, page, the passage. Saved with each answer in the
  chat, so they still open after a restart.
- Open → Library page → `open_book(…, page)` → highlight (the reader already highlights search finds).
- No page (the hand-written .md guides, older imports) → open at the matching heading / first line.
- Older answers keep plain labels. A book deleted since → show the passage itself.

## 2. Tools page (calculators)
A new top page: Chat · Library · Map · **Tools** · You · Settings. Works without the AI.

- **Calculator** (first, what opens): buttons + keyboard, + − × ÷ %, brackets, √, powers, M+ M− MR MC,
  a history of past sums (click to reuse, kept until cleared), a fold-out row (sin cos tan log ln π),
  one-click copy. Its own safe expression parser — never Python's eval. "can't divide by 0".
- **Water**: people, heat, effort → litres a day, days your water lasts; bleach drops for a container;
  boiling time for your height above sea level (same figures as the guides).
- **Food energy**: weight, activity, cold → calories a day.
- **Solar and battery**: devices and hours → watt-hours a day; panel size for your spot and month;
  battery size.
- **Walking**: distance + climb (or two waypoints) → time on foot; will you make it before dark.
- **Units**: length, weight, volume, temperature, cooking measures.
- Each: a few plain fields, the answer in big text, one line of how it's worked out and from what.
  Your location and the month fill themselves in.
- Left out on purpose: medicine doses by weight (only ever later, from the library's own figures).
- The sums in one tested file with no UI (like guides.py, waypoints.py); the page separate.

## 3. Night and signalling
- **Red night theme**: everything dim red — keeps night vision, doesn't light you up. A theme beside
  terminal and CRT.
- **Morse and signalling**: type a message → it flashes the screen and beeps it in Morse; SOS on one
  button; a signal-mirror aiming guide; torch-signal timing.

## 4. People cards — built 2026-12-08 (printable cards wait for the field book PDF)
One card per person in the group: name, relation, skills, allergies, conditions, medications, blood
type, carrying capacity, notes.

- Each person is also their own markdown file — `memory/people/<Name>.md` (fields at the top, notes
  below) — mirrored to the Obsidian vault (Prometheus/People/<Name>.md) when Obsidian is set up.
  Editing either one updates the other (the same read-back as Me.md).
- Medical answers take the cards into account ("John is allergic to penicillin").
- Printable as emergency cards (part of the field book PDF).

## 5. Journal with speech to text — built 2026-12-08 (map pins and Obsidian daily notes still to do)
You › Journal, next to Status.

- Type, or hold the mic and talk: Whisper writes it into the box to fix before saving.
- Each entry gets the date, time, day number, where you are and today's weather by itself (editable).
- Read it back aloud (Piper). A timeline (Today / Yesterday / This week), search, pins on the map.
- Local only (memory/, in the backups). The Status page shows the newest entry.
- The AI can read it ("when did we last find water?") — on by default, a switch in Settings.
- Optional: each day to Obsidian as a daily note.

## 6. The AI using the app — fixed-pattern reading + writing tools with Undo built 2026-12-08 (tool calling and messages still to do)
Prometheus does things in the app when asked, not just talks about them.

**Reading (just does it):**
- Map: find a place or landmark, distance / bearing / walking time from you, nearest water, height,
  today's weather and climate here.
- Calculators: any sum, water / food / solar / walking.
- Sky: sunrise, sunset, daylight left, the moon, what's up in the sky.
- Library: open the page an answer came from.
- Journal, people cards, waypoints: look things up.

**Writing (when asked):**
- "Take note that John's carrying capacity is 80 kg" → John's card gets `carrying capacity: 80 kg`,
  and John.md too. It says what it saved, with Undo. No card for John yet → it asks to make one.
- "Log that we found a spring by the old mill" → a journal entry (with where and when).
- "Save this spot as camp" → a waypoint.
- Asked plainly → saved straight away, with Undo. Only *noticed* (not asked) → it goes to Review,
  as now.

**Sending messages (later, needs P2P):** always shown in full and confirmed before anything leaves the
device — the P2P privacy contract applies.

**How:**
- Clear commands are caught by fixed patterns first ("take note", "log that", "how far is", "what's
  12 × 7") — exact, quick, and they work on low power and the smallest models.
- Anything else: the speaker model is given the app's tools (Ollama tool calling — qwen3 and LFM2.5
  both support it) and picks one; the app runs it and gives the result back for the reply.
- Every tool is one plain function with a test (the same functions the pages use — one way of doing
  each thing). Each action is shown in the chat ("Saved to John's card: carrying capacity 80 kg ·
  Undo").
- The model never writes files directly — only through these functions.

## 7. Planting calendar — built 2026-12-08
From the climate data already on the map: when frosts usually end and start, the growing season's
length, and what to sow and plant this month where you are (from the farming books in the library).

## 8. Star finder — built 2026-12-08
For where you are and now: the bright stars and planets that are up, which way and how high — on the
sun and moon code already there. The sun compass for the night.

## 9. Battery saver — built 2026-12-08
Below a level you choose (Settings): low power mode. Lower still: guides, map and calculators only —
the AI stays off. Status says how long the battery has left. Built on the battery reading and low
power mode that already exist.

## 10. Add books from the Library page — built 2026-12-08
Drag a PDF (or a whole folder) onto the Library page: it's imported and searchable — no command line.
The same importer as Settings › This copy, with its progress shown on the page.

## 11. Read the library aloud — built 2026-12-08 (hands-free voice mode for the whole app still to do)
Piper reads any book page by page, like an audiobook: pause, resume, it remembers where you were.
Goes with a hands-free voice mode for the whole app.

## 12. Group rota — built 2026-12-08
Night watch, chores, who's out where and when they're back. Only shown once there's a group (two or
more people cards) — someone on their own never sees it.

## 13. The AI using the add-on hardware
When the deck has them: each device (GPS, pressure/temperature sensor, the radio) brings its own
tools, the same way as the map and calculators — "where am I?" answers from the GPS fix, "what's the
pressure doing?" from the readings. A device's tools only exist while it's connected.

## 14. Sandboxed code interpreter — built 2026-12-08
Write and run a short program when asked (calculations, data, simulations). Design and what was built:
sandbox.md.

## Dropped
- Weather from what you see (clouds, wind, animals): too many ways to be wrong as a feature (owner,
  2026-12-04). The pressure sensor version stays, under 13 — it measures.

## Not decided
- Patient log (pulse, breathing, what was given and when; a handover sheet).
- Phrasebook (key phrases in the main languages).

## Build order (recommended)
1. Source to page
2. Tools page — the calculator first, then the others
3. Red night theme + Morse
4. People cards (+ md files)
5. Journal with speech to text
6. The AI using the app — reading tools first, then writing (notes, journal, waypoints) with Undo;
   messages last, after P2P
7. Planting calendar
8. Star finder
9. Battery saver
10. Add books from the Library page
11. Read the library aloud
12. Group rota
13. The AI using the add-on hardware (when there's a deck)

Also waiting: hands-free guides (read aloud, "next" by voice), the field book PDF (area maps,
waypoints, guides, sun times, people cards), USB-stick updates, copying Prometheus to another drive,
an app lock (once the journal and cards hold private things), deck sensors (GPS, pressure), the
bench on the owner's graphics card (Settings › This copy).
