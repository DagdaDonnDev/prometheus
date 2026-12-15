# Prometheus — working notes

Offline AI survival and rebuilding companion. PySide6 desktop app, LFM2.5 1.2B Instruct (default)
through Ollama, ChromaDB + sentence-transformers retrieval (JSON keyword fallback),
Piper TTS, Faster-Whisper STT. No network after setup.

## Run and test
- From `app/`: `python main.py` (needs Ollama installed and the default model in prometheus/models: `python -m core.ai.ollama_local --move` or `--pull hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest`)
- `python -m unittest discover tests` — Training Path (no Ollama, no Qt)
- `python -c "from core.answers.eval_harness import EvalHarness; EvalHarness().run_all()"` — 22 decision-layer checks, must stay 22/22
- Both run from the Dev Panel (Ctrl+D → Eval)
- Offscreen UI check: `QT_QPA_PLATFORM=offscreen`, patch `LLMEngine.stream/complete`

## Top folder + Prometheus.exe (2026-11-09)
- Repo root = `Prometheus.exe` (committed, ~60 KB), `prometheus.sh`, README.md, CLAUDE.md, .gitignore
  (.venv/prometheus_setup), .gitattributes, and `app/` = everything else (its own .gitignore).
  Run commands and tests from `app/`. `PROJECT_DIR` = app/. `setup_dir()` also checks app/../..
  (owner's prometheus_setup sits beside the prometheus folder).
- Exe = `app/tools/launcher/prometheus_launcher.c` + `prometheus.rc` (icon, version info), built by
  `app/tools/build_exe.py` (Pillow → assets/icon.ico 10 sizes; x86_64-w64-mingw32 gcc/windres;
  `-municode -mwindows -static`). Runs app\runtime\python\pythonw.exe (if PySide6 is in it) →
  pythonw on PATH → python/py (CREATE_NO_WINDOW), cwd app, PYTHONUTF8=1, args passed; exits ≠0
  within 8 s → MessageBox + opens app\. Tested under wine64 (sandbox: apt gcc-mingw-w64-x86-64 wine64,
  run /usr/lib/wine/wine64). The old PyInstaller freeze is gone (it excluded torch anyway).
- `app/tools/move_into_app.py [--check]`: owner's one-time migration (moves top-level entries into
  app/, deletes top copies where app/ has the file, drops Prometheus.bat/__pycache__; STAY = .git,
  .venv, prometheus_setup …). Launcher: Shift held or `--debug` → app\debug_run.bat; early exit →
  Yes/No "run in debug mode". A folder Windows won't rename (a file in it open — owner hit WinError 5 on
  voices/) is merged file by file; files still in use are listed, exit 1, re-run continues. make_portable step 5 writes ../prometheus.sh, checks ../Prometheus.exe.

## After the move (owner, 2026-11-09 16:09 log): "no models installed but Ollama running"
- An Ollama left on 11435 from before the move (OLLAMA_MODELS = the old top\models) answered with
  no models; start() reused anything answering. Now `ollama_local.PORTS` 11435–11438, `_pick_port`
  reuses only a server whose /api/tags lists our `local_models()` (`serves_ours`), else first free
  port; `pull` too. Our serve's output → app/logs/ollama_serve.log. `--status` (in debug_run.bat):
  exe, models + missing blobs, ports and whose, serve log tail. Window message says when the models
  ARE in app\models but the answering Ollama isn't reading them.
- Same log: exit -1073740791 + "QThread: Destroyed while thread is still running" on close →
  `MainWindow._finish_threads` (gc-found running QThreads: requestInterruption/quit/wait 2 s, then
  os._exit(0) after everything's saved).

## Log 2026-11-10 08:41 ("still quite dumb", "entertainment tab never works")
- Root cause of NOT FOUND everywhere: LFM writes "[1] fact … NOT FOUND", the parser kept only "- "
  lines. `librarian.parse_facts` accepts [n]/-/•/n. lines, splits "[1] a. [2] b", drops "PASSAGE
  REFERENCE", meta lines ("The passage lists…"), trailing NOT FOUND.
- Knowledge path: librarian QUESTION = `about` (their words; prev question + message when
  `subject_words` is empty, e.g. "do you have pictures to demonstrate?") — brief.question is no
  longer used (it invented "coconut oil"). Passages filtered by `relevant(about, …)` BEFORE the
  librarian; none → not asked (`facts_block(Facts("",False))`). `relevant`: 1–2 subject words → all,
  ≥3 → half; `_GENERIC` grew (seen/watched/movies/now/reference…).
- No on-subject book, or `tab.custom` → `_wiki_search_passages(about)` (wiki_lookup.search on the
  subject words, disambiguation skipped). Custom tabs route with the prometheus partition, domains
  ["general"] — they had nothing but off-subject passages.
- `wants_picture` → images from every on-subject passage with one + "PICTURE: … shown / none" line.
  `NO_LINKS` sentence in facts/loose blocks (it wrote example.com links and file names).
  ROLE_CONSTRAINTS/FAILURE_INSTRUCTIONS no longer give quotable phrases ("I don't have a verified
  procedure…" was repeated verbatim).
- Companion: `_name_origin` (says/misspells the name, "who are you", "named after", "based on") →
  `wiki_lookup.closest_article(name)` (exact, else difflib ≥0.75 over same-first-2-letters titles,
  cached) → "About you: your name is X, after T…" + 120-word lead; skips the wiki/missing step.
  Companion passages are relevance-filtered before the librarian too. COMPANION_PERSONALITY: "never
  say you don't have one" (it said "I'm confuscious. I don't have a name.").

## Right picture (owner, 2026-11-10: "says no images then shows images", "not the right one")
- `figures.scan(path)` → {page: `_shows(text)`} (caption lines | ≤6-word label lines || first 60
  words); `record` also writes `<domain>/_images/figure_text.json`; ingest uses scan; `--figures`
  rebuilds both. `find_pictures(question)` → figure pages passing `relevant`, ranked by subject words
  in the caption/labels, then in the text; only existing jpgs.
- Pipeline: `_pictures_for(about, …)` when `wants_picture` (knowledge + companion, Step 4d) → images
  from find_pictures (else the on-subject passage pictures); `picture_note(lines, asked)` is added
  WHENEVER images are attached ("PICTURE shown under your reply … never say you can't") or asked
  and none ("no picture of this"). Picture books go into `sources`.

## Log 2026-11-10 13:01
- `Librarian.brief` now only when `follow_up` or (prev and no `subject_words`) — it rewrote subjects
  ("hemlock tree forest", "materials construction safety" for a log shelter → straw-bale pages).
- `subject_words(about)` empty → no library at all on knowledge tabs (relevant() passes everything
  then: OCR noise reached the librarian for "list 50 movies"). `_GENERIC` += fillers (okay/so),
  knowledge/instructions/steps/guide/build/simple/list…
- `parse_facts` drops "(Book title) " prefixes, meta lines ("The guide mentions…", "It references…")
  and lines < 60% word-like tokens (OCR).
- Parroted labels removed: build_bounds "SOURCE STATUS:"/"SCOPE:" → plain sentences; contradiction
  note → titles (titles.title_for) and no numbered script. `picture_note`: no caption → "you can't
  see it, don't describe it" (it invented a description); no "Source:" line.
- COMPANION_PERSONALITY: "tell me something interesting" → do it, don't hand it back.

## Owner 2026-11-10 13:12: "doesn't remember the context of the last message", "halo the game is in there"
- History WAS sent; the per-turn context overrode it: "what's the story of it?" → searched "story" →
  "nothing in the library, say you don't have it". Now `leans_on_last` (≤10 words + it/they/that/
  story/lore/sequel/the same…) → `about` = prev + message (knowledge path; brief when about ≠
  message); companion `about` = carried question. "Nothing" note: "nothing NEW … if the
  conversation above answers it, answer from that".
- wiki_lookup: MEDIA_HINTS values may be lists; game/games/videogame → _video_game,
  _video_game_series, _series, _franchise (added to ALL_SUFFIXES). A single word within 2 of a hint
  word is admitted hint-only (only suffixed titles), so "halo the game" → Halo (series).

## Memory + automatic pictures (owner 2026-11-10: "memory is a huge issue", "instructions/plants should show images")
- `ContextManager.messages_for(tab, reserve_chars)` fits newest messages into (context_window −
  max_tokens − 200)×3.5 chars minus system+turn context (window passes reserve); 20 messages + passages
  overflowed 4096 → Ollama dropped the chat's start. `should_summarize` also when history > half the
  window (and > SUMMARIZE_OLDEST messages).
- Facts/loose blocks allow "what was already said in this conversation"; Step 7f adds "They're
  following on from: <prev>" when `about` ≠ message.
- Not asked for a picture: `find_pictures(about, limit=1)` attached if `in_caption ≥ min(wanted, 2)`
  (caption names the subject) — bow drill / water hemlock come with their figure.

## Model swapping (owner's ollama_serve.log 2026-11-10 13:12)
- RTX 5070 Laptop 8 GB had 1.1 GB free before load → qwen (1.8 GB) and LFM (0.93 GB) evicted each other
  on every call (1.5–3 s load, 8/29 layers on GPU, one reply 9.8 s). `LLMEngine._note_load(model,
  load_ms)` (stream + complete): a model seen before needing >700 ms = swap; 2 swaps → `thrashing`
  → `Librarian.enabled()` False (raw passages path), notice off, status message once, trace note.
- `ollama_local.clear_stale()` in start(): on PORTS, answering but not `serves_ours`, listening pid
  (netstat -ano / lsof) whose process is ollama* (tasklist / /proc comm) → taskkill /T /F / SIGTERM.
  Windows path untested here. `gpu_report()` (nvidia-smi used/total + compute apps) in `--status`.

## Competence pass (2026-11-11/12, owner: "go all out")
- Retrieval: `core/library/library_index.LibraryIndex` = SQLite FTS5 (porter) over
  memory/chunks_fallback.json → memory/library_search.sqlite (meta signature = json size:mtime).
  `KnowledgeBase.__init__` skips loading the JSON when `index.fresh()`; `ensure_index()` (InitWorker,
  background) builds when stale then frees `_fallback_chunks`; ingest `build_library_index()` after
  every run + `--library-index`. `_search_domains` = `fuse(vector, keyword)` (RRF, `relevance` 0–1);
  `_keyword_search` uses the index when ready. `chunks_in_domain()` (Training Path anchors).
  Why: MiniLM truncates at 256 tokens (~190 words of a 400-word chunk). 25k passages: ~4 s build, ~9 ms/search.
- `_score_and_format` ranks by `match` = 0.55·coverage + 0.35·relevance + 0.10·reliability (was
  reliability only). `librarian.coverage(message, passage) → (hits, wanted)`; `relevant` uses it.
- Librarian `_numbered(…, question)` trims each passage around the question (was its first words).
  EXTRACT_SYSTEM has a 2-line example.
- `trim_passage`: splits on headings/list items/numbered steps too; scores ':'-headings and
  step-introducing lines higher; grows FORWARD first (75%) — emergency "not breathing" steps.
- Lean turn context: ROLE_CONSTRAINTS / DRIFT_GUARDS / FAILURE_INSTRUCTIONS ("When the library falls
  short:") rewritten as short plain lines, no quotable scripts; emergencies get role + guard only.
  `build_system_prompt` order: bounds → "How to answer:" → "About them:" (skipped if just "Day: 1") →
  confidence note → "From the library (answer from this):" LAST. Confidence/redundancy notes carry no
  file names. `facts_block` strips [n]. Lye prompt 520 → ~230 words (test).
- `ContradictionDetector.detect(chunks, tab_id, query)`: only passages mentioning the subject, only
  sentences naming it, OPPOSING_PAIRS without bare do/should, numbers compared per unit.
- `LLMEngine.reply_tokens(intent)`: LONG_INTENTS ≥650 (low power ≤450), chat = max_tokens (≤220 low).
  done_reason "length" → `CUT_SHORT_NOTE` appended; `wants_continue` ("go on", "continue"…) →
  CONTINUE_NOTE (knowledge + companion). Assistant bubbles render `Qt.MarkdownText`.
- `config.think_hard` (Settings → Model): `llm.thinks(model, intent)` → `think: true`, num_predict +1200,
  `on_thinking` → `LLMWorker.thinking` → "Thinking it through…" (hidden on first token). Never in
  emergency/low power/thrashing.
- `wiki_lookup.passage_for(path, title, question, words)`: opening, or first sentence + the stretch with
  the question's non-title subject words; `_wiki_passages(text, words, question)`.
- `llm.summarize`: notes-style prompt (names, numbers, places, their situation, last topic); speaker
  when thrashing (+ think off, strip_thinking).
- `tools/bench.py [--quick] [--think]`: CASES from the owner's logs through route→prepare_knowledge→
  stream in fresh tab copies; checks expect/avoid/NEVER/pictures; logs/bench_*.md. Tested with stubs.

## From the first real bench (owner, 2026-11-12, 20/21 by the old checks)
- Intent patterns matched as substrings ("ill" in "drill" → DIAGNOSE): `_pattern_re` = word start,
  whole word for ≤3 letters.
- `LibraryIndex.weights(words)` = IDF (count(MATCH word) per word, cached; df 0 → 0);
  `KnowledgeBase.word_weights(text)`; `librarian.weighted_share` (rare words count more) in rerank
  `match`; `relevant(message, passage, weights)` uses it for ≥3 words. Pipeline passes weights.
  `_seen` quick-no on the first 2 letters before difflib.
- PROCEDURE intent with on-subject book passages → `steps_block` (top 2 book passages, trim 170 / 110
  low power, forward from the matching line), NO librarian (its summaries lost lye, mixed tanning in).
- `build_bounds`: "clarifying question" lines only when weak (bench: "Clarification Needed:" list).
  Facts lead is "What the library says about … without a heading" (was echoed as **Library Facts:**).
  `parse_facts` drops "Not explicitly listed…/Not provided…".
- Stream loop guard: `_repeat_point` (lines ≥30 chars, numbering stripped) → stop, on_done(trimmed);
  `ChatView.replace_reply`; options `repeat_last_n: 256`.
- Pictures with an answer: passage page images only if `figures.page_shows()` text covers a subject
  word (None = book not scanned → kept). `_shows` labels need a 3-letter word; captions without letters
  → "". `find_pictures` quick-no per page (18k pages ≈ 58 ms).
- Custom-tab wiki full-text search only when no article was found by title (Halo + haloes of light).
- `wants_something_interesting` → `wiki_lookup.random_article()` (no lists/years/disambig, ≥60 words)
  → companion shares it. Trace `search_ms` (breakdown + bench). Bench warms the librarian too, records
  speaker stats, checks repeats; soap must say "lye".

## Second bench (owner, 2026-11-12 10:50, 19/21, median speak-start 555 ms)
- Loop guard: `_repeat_point(text, seen: list, checked, final=False)`; `_same_point` = difflib ≥0.85 on
  word lists, both ≥12 words (near-copies "…true meridian"/"…magnetic meridian"); `final=True` at done
  checks the last line (no newline). Bench `check` uses the same function.
- Bench: "source:" → `SOURCE_LINE` (a line starting "Source:"); NEVER += source 1/2/3, dependency
  chain, "i don't have a library". `format_for_prompt` headers are "[Title — trust]" (no "Source N:").
- `subject_words`: `_EXCLUDING` (without/except…) skips the next word (+ "or X"); `_AMOUNT`
  (every/detail/whole/all…) ignored. Intent: PROCEDURE += every step/the steps/step to/steps for/show me
  how; "can you show" removed (a picture ask is EXPLAIN).
- Picture asked: `find_pictures(about)` first; the figure page's passage (`KnowledgeBase.on_page` /
  `LibraryIndex.on_page`) inserted at the front of `used` with its image; `_pictures_for(…, found)`.
  No caption → "say only what the library's words here say". Auto pictures: `find_pictures(…,
  domains=tier1+tier2)`, caption needs ALL subject words (≤3) or 3/4. Passage pictures:
  `relevant(about, page_shows, weights)`.
- Step 7c: title-found wiki articles (label in `wiki_sources`) are always on-subject (Halo story);
  multi-word article names → book passages must contain `_name_phrase(title)` (MTG/woodcraft).
- `steps_block`: `from_heading(text, message, words)` (a ## heading naming the subject — all of 1–2
  words / half of 3+, heading's own `subject_words`, skips a guide's "# Title" — to the next heading of
  the same level), else `trim_passage`; first passage 1.5× words; "Only the steps for what they asked".
  2nd book only if `weighted_share` ≥ 0.8× the first's. `rag._hand_written` (.md guide) +0.08 match.
- Chemistry tab prompt: no "Include the dependency chain" (it made "Dependency Chain:" sections).
  Something-interesting note: "from the Wikipedia in your library … using only what's written here".

## "Go on" loses the thread (owner, 2026-11-27)
- Not the history (it was sent): "go on" was routed as a NEW question — EXPLAIN by default → Training
  Path in chemistry/electronics/build/navigation (no history there), then "Explain it simply" over
  different passages; elsewhere CONTINUE_NOTE + FOLLOW_UP_NOTE ("explain the reasoning") fought.
- `previous_question` skips "go on"/no-subject messages and takes a leaning question's predecessor
  along (≤2). `pipeline.route(…, tab=)` (window + bench pass it): continue → route(prev) intent, no
  Training Path; follow-up/leans-back/no-subject → no Training Path. prepare_knowledge: `continuing` →
  about = prev, same intent, no brief, no FOLLOW_UP_NOTE, `continue_note(last_reply)` LAST (quotes the
  reply's end, ≤220 chars). Companion uses continue_note too.
- `messages_for(tab, reserve, reply_tokens)`: budget uses `llm.reply_room(intent, model)` (reply_tokens
  + THINK_TOKENS when thinking; was config.max_tokens 300); the last reply always goes in (its tail if
  too long); CUT_SHORT_NOTE stripped from assistant messages sent. Bench: two "go on"s + a survival one.

## "Can't remember what it said" (owner, 2026-11-27)
- Measured (stand-in replies the bench's length, turn context ~4,500 chars): at 4,096 the first reply
  left the view by turn 5; nothing summarised until >10 messages; `apply_summary` DELETED the summarised
  messages (`tab.history = history[n:]`) and fed 10 long ones (~20k chars) to the 4,096 librarian.
- `ollama_local._env` sets `OLLAMA_KV_CACHE_TYPE=q8_0` (setdefault; FA is auto — docs.ollama.com/faq);
  `compact_cache(url)` = our server. `LLMEngine.context_for(model)`: speaker on our server at full
  power → `SPEAKER_CONTEXT` 8192, else config.context_window; used by stream/complete/warm_up/summarize
  and `ContextManager._window`. One number per model (no reloads).
- `Tab.summary_upto` (saved, in chat records): the summary stands for history[:upto]; messages are never
  removed. `messages_for` sets runtime `tab._first_sent`; summary head dropped only if start == 0 and
  upto > 0 (upto 0 + summary = legacy, stands for deleted messages). `should_summarize` = gap ≥ 2;
  `summarise_job` → ((start, end, first msg), text) for the gap, ≤ SUMMARY_CHARS 9000 (replies ≤1200,
  questions ≤400, YOU/THEM); `apply_summary(tab, job, text)`. `forget_summary_from(i)` on delete/
  retry/edit. Old blocking `prepare_messages` removed. Summary prompt: "what YOU told them", 5-8 lines.
- `ContextManager.recall(tab, topic)`: messages before `_first_sent` passing `relevant(topic)`, top 2 by
  coverage (replies first), `trim_passage` 110 words → "From earlier in this chat…". Window + bench:
  messages_for → recall → messages_for again with its size reserved; `trace.recall`.
  `PreparedAnswer.topic` (= about; companion: question, or prev + message when it names nothing).
- `wants_recall` (what did you say/tell, you said, remind me, do you remember…) → `RECALL_NOTE` last.
  `_GENERIC` += remind/said/told/tell/earlier/before/again/mentioned/remember.

## Performance pass with the real models (2026-11-27, owner: "as many improvements as possible")
- Sandbox can run them now: Ollama 0.32.15 CPU build from conda-forge (scratchpad/ollama_pkg), models
  pulled from registry.ollama.ai / hf.co (env "prometheus" allows registry.ollama.ai, huggingface.co,
  hf.co, us.aws.cdn.hf.co). 4 cores: qwen3:1.7b ~15 tok/s, ~100 tok/s prompt; LFM ~22 tok/s. Confirmed
  with the real server: 8192 × q8_0 K/V = 476 MiB, flash attention auto-enabled.
- Test library: scratchpad/make_biglib.py (25k passages of WikiText + the .md guides, 18k figure pages)
  + Simple English extracted (110,470). run_bench.py / ab_sampling.py drive tools/bench.py from there.
- First question 2.1 s → 0.33 s: `KnowledgeBase._init_personal_searcher` opened ChromaDB + embedder on
  the first search even with no personal docs; now only if `PersonalDocIndex.all_docs()`, and
  `warm_personal()` in InitWorker. Prep per question 25–60 ms.
- `librarian._seen`: difflib only over words with the same first 2 letters and ±3 length;
  `subject_words` lru-cached (`_subject_words`). `figures.find_pictures`: quick-no needs the heads of
  as many words as relevant() will (all of ≤2, half of more); `_lowered()` caches lower-cased page text.
- `ChatView`: `SHOW_AT_ONCE` 40 + "Show earlier messages" (`#earlierBtn`, `_show_earlier` keeps the
  scroll); 200 messages 906 → 175 ms. `append_token` buffers, `_draw_tokens` every `TOKEN_DRAW_MS` 70
  (546 tokens: 546 draws/6 s → 55 draws/0.4 s); finish/replace_reply flush first.
- `TabManager.save`: tabs.json.saving → os.replace, previous → tabs.json.bak, compact UTF-8
  (`ensure_ascii=False`); `_read_saved_tabs` falls back to .bak and moves a bad file to .broken. 113 → 66 ms.
- `LLMEngine.keep_alive()`: -1 on our own server (stopped at close), else config (30m).
  `sampling_for(model, intent, temperature)` = the Ollama sampling options in one place.
- Ingest stores passages as ONE line (`_clean` collapses whitespace) — `from_heading` (line-based)
  never matched a real passage. Now `_HEADING_MARK` finds "#" marks anywhere; `_heading_words` (≤8
  words, ends at two lowercase non-`_JOINING` words); tie → soonest + in question order. `best_part`
  (from_heading or trim_passage) used by steps_block, loose_block, `_numbered`, format_for_prompt.
  `_search_domains`: wide max(n×4, 12); a candidate whose heading names the subject +0.3 relevance
  before the cut ("## Finding North" was 9th under "North-South" ×12); rerank match +0.15 too.
- steps_block: "Use only what is written below … never fill gaps from memory" (bench: invented bow
  drill steps, "coconut oil"); continue_note: say so instead of re-numbering. Bench `repeats_last`.

## Speaker comparison + thinking-only models (owner, 2026-11-27: qwen3:4b speaker, qwen3:1.7b librarian)
- Plain `qwen3:4b` (2507, context 262144) is THINKING-ONLY: think:false → reasoning in `content`
  (no <think>, ends with a lone </think>); think:true → 300 tokens of thinking, no answer. Registry
  has `qwen3:4b-instruct` (= 4b-instruct-2507-q4_K_M) — answers directly, think:false accepted.
- `LLMEngine.probe_thinking(model)` (from warm_up; only `_thinking_off` families): "Reply with just
  the word OK", think off, 24 tokens; >3 words or "</think>" → `_thinks_anyway` + `self.notice`
  (suggests `<family>:<size>-instruct`) → window `_NoticeBridge` → chat note + status (once).
  `thinks_anyway` → stream/complete send think:true + THINK_TOKENS. Stream: a lone "</think>" in
  content → drop what came before (seen_lines/checked reset), mark the model. `strip_thinking` handles
  a lone </think>. Reply tokens lstripped until the first word.
- Real-model comparison (scratchpad/compare_speakers.py, seed 7, test library): 4b-instruct refused to
  invent missing steps (1.7b: "1 cup vegetable oil, 140°F, 1/2 cup KOH"), better persona tone; ~½ the
  writing speed (6.3 vs 12.3 tok/s on 4 CPU cores). README "Choosing the models" has the table.
- Same run: "what's the story of it?" found "The Game (album)" + "The Story" (film) over Halo — n-grams
  starting with an everyday word whose other words are MEDIA_HINTS/_STOP/`_TALK_WORDS` need a capital,
  quotes or a lead-in now. `closest_article`: a word other titles start with (`_names_titles`, "Alfred
  Hitchcock"…) is a real name → its "(name)" page or None, never difflib (Alfred → Alfeld).

## Top-1M Wikipedia, checked on the real dump (2026-11-13)
- Session environment "prometheus" allows dumps.wikimedia.org (and online.fliphtml5.com). Dump 2026-11-07:
  27.0 GB, index 286 MB, 259,950 streams, 25.99M index lines. A 300 MB slice (268 streams) built with
  the real `wiki_full.build`: 7,995 articles in 79 s on 4 cores; 9.6 B/word (text 6.35 + FTS ~40%).
- Size: 500 random streams → 6.68M articles, 3.21B cleaned words; top 1M ≈ 1,400 (by outlinks) –1,850
  (by length) words each → 13–18 GB (~15). Everything ≈ 31 GB.
- `clean_wikitext`: galleries/imagemaps dropped; dash/space/convert/lang/nowrap templates kept as words;
  links innermost-first (`_INNER_LINK`, File/Image/Category/other-language → ""); double html.unescape +
  nbsp; empty "( ; )"; ":" indents. Leftovers ~40/article → ~0.7.
- 250k-article test DB from real bodies (5.66 GB, FTS 148 s): lookups 0.1–31 ms, FTS 30–175 ms.
  `wiki_index._fts_query` drops `_COMMON` words ("the" took 2.2 s), prefix only for 4+ letters, ≤6 words.
  `_DbTitles.keys_near(prefix, length)` for `closest_article` (the 20k shortest keys missed long names).
  Search tab de-duplicates redirects to one article.
- `make_portable --card N` → `card_limit_gib(N)` (16→14, 32→28, 64→56); report suggests a card size.
- THE BOOK (owner's link): "The Book: The Ultimate Guide to Rebuilding Civilization" (ISBN
  9780578377452); the fliphtml5 upload has a shadow-library file name → not downloaded. Owner's own
  copy → knowledge_base/the_knowledge/ (read by survival, build, farming, chemistry, electronics, chat).

## Layout (reorganised 2026-11-09)
- Root: main.py, launchers, setup/debug .bat/.sh, docs. `tools/` = runnable scripts (each chdirs to
  the project root and puts it on sys.path; `ROOT_DIR`/`ROOT` = parent.parent). `tools` is a package
  (tests import `tools.make_portable`).
- core/{ai, answers, library, you, voice, app, training}; ui/{chat, panels, dialogs} + main_window,
  workers, layout_helpers, style.qss. `core.app.paths.PROJECT_DIR` / `core.ai.ollama_local.PROJECT_DIR`
  = parent.parent.parent. Commands: `python tools/ingest.py …`, `python -m core.ai.ollama_local …`.
- Owner unzips over the old copy → `python tools/remove_old_layout.py` deletes moved files (only when
  the new one exists). bootstrap.py no longer deletes itself.

## Query flow (ui/main_window.py + core/answers/pipeline.py)
Decision layers live in `core/answers/pipeline.py` (`QueryPipeline`, no Qt). The window handles threads/UI.
`_generate_response` → trace + `pipeline.route()` → fork:
- **Training Path** when `routing_plan.use_training_path` (tab in electronics/chemistry/build/navigation,
  intent EXPLAIN or ASSESS, not strict). `TrainingWorker` (QThread) runs `DerivationEngine.run()`.
  DERIVED / NEEDS_DATA are shown; anything else falls back to the Knowledge Path with a chat note.
- **Knowledge Path** `_run_knowledge_path` → `pipeline.prepare_knowledge()`: tiered RAG → sufficiency gate →
  contradiction → decision gate (+ sufficiency override) → bounds → memory filter → map context →
  `build_system_prompt` → returns `PreparedAnswer`. Window then shows CLARIFY text or streams via `LLMWorker` → TTS.
- `_generation_id` guards late signals after Escape/⏹ (`_force_stop`).
- Timing: `tracer.record_first_token()` in `_on_token` = speak-start (headline);
  `tracer.finish()` = full completion. `_finish_trace()` returns both for the chat stamp.

## Training Path (core/training/)
- `axiom_seeds.py` — all concepts. Tier = 1 if no parents, 2 if all parents are tier 1, else 3 (a test enforces it).
  `anchor_terms` are compared with whitespace removed and lower-cased against KB text;
  `result_markers` are regexes against `normalise_formula()` output (× · → `*`, ² → `^2`).
- `graph.py` — RLock (re-entrant on purpose). Axioms locked at 1.0. Confidence capped by weakest parent,
  pushed to descendants. Quarantine = 0 for children. `success_count` only changes in `apply_delta`.
- `engine.py` — the concept's own anchor is never given to the model (it would hand over the answer);
  it's used to show "Checked against the library".
- No user verdicts (owner: "the person won't know"). `engine.run(query, tab, progress)` self-checks:
  `SELF_CHECK_GAIN` 3/3 → +0.5 (learned), 2/3 → +0.3, 1 → +0.05, 0 → −0.1; DERIVED needs ≥2 agree.
  Untrained ancestors (≤3) are derived first, each reported via `progress("Researching X")` →
  `TrainingWorker.progress` → `ChatView.show_researching`. Failures → NEEDS_TRAINING / BLOCKED /
  FOUNDATIONAL_GAP with "I haven't been trained on X yet" → library fallback note.
  `session.py` (verdicts) is kept but no UI calls it. Lemma rules unchanged.
- Anchors live in `knowledge_base/scientific_reference/`.
  If you add a concept, add matching text there and check `TestEngine.test_all_anchors_resolve`.

## UI redesign to the owner's guidelines (2026-12-02)
- `ui/theme.py` = every colour (THEMES dark/light tokens: bg surface card raised line line_strong text
  text_muted text_faint accent accent_fill on_accent confirm warning danger …), HEIGHTS (chip 28, row 32,
  action 40, search 42, foot 54; PHONE_HEIGHTS all ≥48), FONTS steps (caption 11 small 12 body 13 reading 15
  title 16 heading 20; phone +2; × text_scale 100/115/130), ICONS (chip 14, button 18, toolbar 20), RADII,
  MAP/MAP_CATEGORIES (map colours, `map_color`). `style.qss` is a template: `@token`, `@f_step`, `@h_kind`,
  `@r_name`, `@arrow_down`/`@check_mark` (themed PNGs in tempdir); comments stripped before filling.
  `theme.apply(app, config.theme, config.text_scale)` in main.py and after Settings; `state.changed` signal.
- Heights in CODE only (`theme.fix_height/fix_square`, `fit_controls(dialog)` for fields + leftover buttons);
  never min-height in QSS (QTabBar::tab min-height is the one exception).
- `ui/icons.py`: Lucide SVGs in assets/icons (ISC LICENSE there; copy more from npm lucide-static).
  `put(button, name, tone, kind, tip=)` (tip = tooltip + accessible name), `label`, `icon` (QIcon for menus,
  tabs, list items), `heading(text, icon, step)` = icon + label row; WeakKeyDictionary registry redraws on
  theme change. `SECTION_ICONS` by tab id; a custom section stores a Lucide name in `tab.icon` (old emoji →
  folder). Assessment priority icon ending "!" = danger tone.
- Config: `theme` auto|dark|light (default auto; old configs keep "dark"), `text_scale` (replaces unused
  font_size). Settings → Appearance tab. Settings tabs scroll inside; Save default.
- `layout_helpers`: `press_and_hold(widget, cb)` (phone only, 500 ms, cancels on move >12 px) for message and
  chat menus (phone has no ⋯ button); `close_row(dialog)` (Close bottom right); `confirm_danger(parent, title,
  text, action)` (named red action, Cancel default) — every delete/reset uses it, incl. "Clear this chat".
- MainWindow: `StatusLine` replaces showMessage — `_say(text, ms)`; leading ✓ ⚠ ⏹ 💡 ⚕ 🚨 🛡 ❓ become an icon,
  text elided. Phone header buttons icon-only. Window titles = the same names as buttons (Situation check,
  Skills, Map, Quick help, Personal documents, Developer panel). "tab" → "section" in what users read.
- Fixes on the way: user bubbles in a right-pushed row with fixed width (aligned item cut wrapped text);
  load_tab used no fit_width; Skills updates cards in place (scroll kept), whole row ticks; Quick help tiles
  are QToolButtons (keyboard); priority cards take Enter/Space; Search rows fit the list width
  (`_fit_rows`), snippets `plain()` (markdown/table marks out, ≤220 chars), help text 27/15/45 GB; map info
  panel under the map on phone; chat titles elided; phone sections in 2 columns.
- `tests/test_theme.py`: contrast (text 4.5, marks 3 on every surface, both themes), template tokens, no
  hex in ui strings, no emoji in ui strings (status marks excepted), every icon name exists, rendered
  button heights (subprocess, offscreen) desktop dark/light + phone. Screenshot harness:
  scratchpad/uishots/shoot.py <out> desktop|phone dark|light (also shoots a live theme switch).

## Map data bootstrap (2026-12-02, owner: "prep the bootstrap with the map settings and sources")
- `tools/bootstrap_map.py` rewritten: `MapSettings` → map/map_settings.json (card_gb, world_heights_level
  None=auto 6 for ≤16 GB else 7, local_heights_level 12, area {name,lat,lon,radius_km}, countries,
  local_osm, climate, all_places). Parts: world (Natural Earth GeoJSON pinned v5.1.2 from
  raw.githubusercontent, jsDelivr mirror → map/vector/), places (GeoNames cities15000 + country files,
  KEEP_FEATURES springs/wells/peaks/huts… → map/locations.db, same schema the MapEngine reads), heights
  (terrarium tiles z0..level → map/heights.sqlite, 16 workers, resumable), local (area tiles to level 12
  + Overpass → map/local.sqlite points/shapes, mirrors overpass-api.de / kumi), climate (figshare API
  article 6396959 → keeps present_0p083.tif + legend). `check_card` uses make_portable.card_limit_gib vs
  folder size + `estimate()`. Zips deleted after unpacking; CREDITS.txt written. `/map/` gitignored.
- `core/app/map_heights.py`: decode_terrarium (QImage, no Pillow), pack/unpack (whole m, clip -450..9000,
  row delta, zlib — lossless at 1 m; world level 7 ≈ 0.25 GB, 6 ≈ 0.12 GB measured on 80 tiles/level),
  tile_of / tiles_for_box / box_around, open_store, height_at (closest zoom).
- `assets/map/world_50m.json.gz` (0.22 MB, committed): 50m land/lakes/rivers/borders, 0.01° steps,
  delta-coded rings — `--pack-builtin`. Checked by drawing it (scratchpad/builtin_world.png).
- Sandbox reaches GitHub raw + s3.amazonaws.com (tested for real: z0–4 world + a 5 km close-up of
  Snowdon, 48 MB); GeoNames, Overpass, figshare are blocked here → tested via a local server
  (tests/test_bootstrap_map.py, 13 tests). Terrain data smooths peaks (Snowdon reads 1037–1040 m vs 1085).
- The flat map draws all of this since 2026-12-03 (see "Flat map redrawn").

## Getting around, library mind map, globe, themes (2026-12-02, owner approved the mockups: "that is sick")
- Info panel: `Sidebar.close_requested` (× in its "Your situation" heading), Ctrl+I → `_toggle_sidebar`;
  `config.info_open` (None = open once there's data) saved on every desktop toggle.
- Chats: `chats_panel._group` → Today/Yesterday/This week/Earlier heading rows (NoItemFlags, no UserRole;
  `_menu` ignores them). `ui/chat/chat_switcher.ChatSwitcher` (Ctrl+K): every chat tab's `all_chats(query)`
  (skips wikipedia/review/messages), newest first, ≤60, `_snippet` = matching line (not the title);
  Up/Down/Enter via eventFilter on the box. `MainWindow._step_chat` (Alt+Up/Down), `_open_chat_in(tab, chat)`.
- Answers save `history[-1]["sources"]` (titles + pages) in `_on_response_done`.
- Library mind map: `core/library/library_map.py` (no Qt): `book_counts` (index `books` table — written
  by `LibraryIndex.build` since today; old index → GROUP BY, 0.65 s at 25k), `build(tabs, counts,
  title_for, notes, docs, wiki_articles, cross_tab)` → Node tree (folder named after a section goes there
  first, then the first section in SECTION_ORDER reading it; CROSS_TAB → "Every section"; one-book folders
  flattened; branch index per top branch), `chapters(texts)` via librarian._HEADING_MARK + `chapter_label`
  (stops at running text / list numbers / "-" / "Label:"), `used_in(tab_manager, title)`.
  `ui/panels/library_map.py`: `MindMap` (QGraphicsView, two-sided tree, cubic lines in `theme.branch(i)`,
  `_Card` painted with `theme.qfont`), `LibraryMapPanel` (Find / zoom / fit / collapse + `_Details`).
  `ui/panels/library_panel.LibraryPanel` = QTabBar Search | Mind map over WikiSearchWidget + map; it IS
  `MainWindow._wiki_widget` (loaders `_library_tree/_library_chapters/_library_used`). Section renamed
  "Library" on 2026-12-03 (owner). 154 cards draw in ~45 ms.
- Themes: THEMES + THEME_INFO {label, base (map colours), font SANS|MONO, retro}: dark, light,
  contrast_dark, contrast_light, terminal, crt; `@font_family` in style.qss; BRANCHES per theme (≥3:1).
  `ui/crt_overlay.CrtOverlay(main window)`: scan lines + darker corners when `theme.scanlines()` (retro
  theme and `config.scanlines`). Curved glass was tried and removed (owner: "nah"). `_icon_file` returns ""
  with no QGuiApplication (a test aborted making a QPixmap).
- Globe: `ui/dialogs/globe_view.GlobeWidget` (orthographic, numpy; built-in world_50m; points behind pushed
  to the rim; solid = gradient sea + land + shine, wireframe = graticule 15°, coasts accent, rivers branch(2),
  borders dashed). MapWidget: QTabBar Flat map | Globe over a QStackedWidget; `config.globe_style`
  (Settings → Appearance). Flat map redrawn 2026-12-03 (below).
- Tests: tests/test_navigation.py (9), test_theme sizes include the mind map and switcher.

## Flat map redrawn + Library (2026-12-03, owner: "redraw please, and i think library is better")
- Section "Search" → "Library" (`DEFAULT_TABS` name; id still "wikipedia"; icon library-big; window title).
  Names come from DEFAULT_TABS on load, so saved installs pick it up.
- `core/app/map_layers.py` (numpy, no Qt): Web-Mercator world fractions (`to_world/to_lonlat/tile_box`);
  `Shapes` (rings + boxes, `within`); `trim_to_box(ring, box, pixel)` — drops points whose neighbours
  are past the SAME edge, one edge at a time (all edges at once cut diagonals across tiles — the test
  fails on that version), then merges sub-pixel points; Eurasia tiles 7–50 ms. `Layers`: builtin 50m,
  fine 10m (FINE_FROM_ZOOM 5) loaded on a thread → `on_fine_ready`; `heights(z,x,y)` (coarser tile piece
  enlarged); `local(z,x,y)` (local.sqlite shapes from z10, points from z12); `Places` (locations.db by
  population thresholds `POPULATION_FOR_ZOOM`, else NE 10m/50m towns); `hillshade` (standard formula,
  exaggerated zoomed out); `summary()` = the Map screen's foot line.
- `ui/dialogs/flat_map.py`: `render_tile` (sea → land mask with `_relief` height tint + shade, or flat
  land → ice/lakes/rivers/borders → OSM woods/water/streams/roads/tracks/points) on a QThreadPool (3),
  `_TileJob`/`_Done` signal, LRU 160 tiles, generation per theme, fallback = coarser cached tile piece.
  `FlatMap` (same API as the old MapCanvas: location_clicked, go_to(lat, lon, zoom), zoom_in/out/world,
  set_marker): drag/wheel/double-click/arrows; overlays place names (halo, no overlaps, flipped left at
  the edge), marker, scale bar, "© OpenStreetMap contributors" when close-up data shows. Old MapCanvas +
  ShapeRenderer deleted. Map colours (incl. highland/ice/wood/road/track) in theme.MAP.
- LocationInfoPanel shows the height at the tapped spot (`map_heights.height_at`), biome line hidden when
  it's the title. bootstrap adds ne_10m_populated_places_simple. APK: "gz" included (built-in world),
  `map/*` excluded by pattern (not a dir name — assets/map must stay).
- Sandbox map/ (gitignored): outlines, world heights level 6 (131 MB), Snowdonia to 12 — real renders in
  scratchpad/uishots/flat. tests/test_flat_map.py (10).

## Weather, grid, coordinates (2026-12-03, owner: "assume rtc, normal weather for time of year per zone,
## the user can report weather… sunrise and sunset"; "a grid… type in coordinates… tapping gives coordinates")
- `tools/geotiff.py`: numpy GeoTIFF reader (strips/tiles, none/LZW/Deflate, predictor 2, int/float, both
  byte orders; tiepoint + scale). WorldClim 10m: tmin/tmax float32 LZW, prec int16 Deflate, 1 row/strip.
- `core/app/climate.py`: `normals(lat, lon, map_dir)` → Normals(low/high/rain ×12, detail "10′"|"1°", zone);
  map/climate.sqlite (bootstrap `climate_store`: rows(row, zlib 36×cols int16, delta from the west), 19 MB)
  else `assets/map/climate_1deg.npz` (land mask + uint8 (t+75)×2, 0.6 MB, committed); nearest land within
  2 cells (coasts). `koppen()` = Beck 2018 rules (E first, then B); `biome_for(zone, lat)` → map_engine
  SURVIVAL_CONTEXT keys (added Cold Desert, Steppe / Dry Grassland, Mountain Tundra, Ice Cap);
  `MapEngine.get_biome` uses it (latitude bands only at sea). Bootstrap climate part = WorldClim
  (geodata.ucdavis.edu; Beck/figshare dropped), `--pack-builtin` rebuilds the 1° copy too.
- `core/app/sky.py`: sunrise equation (checked: London 03:43/20:21 UTC midsummer, Sydney equinox),
  civil twilight, polar day/night, moon age/lit/name. `local_offset_hours(lon)`: device clock if within 2 h
  of the sun zone, else round(lon/15).
- `core/app/weather.py`: `WeatherLog` memory/weather.sqlite (add/near/delete; near = 25 km, 3 days; "now" =
  12 h). `here(lat, lon, log)` → Today(lines(), for_prompt() — "not a forecast", "nobody has reported…
  ask them"). `wanted(tab_id, text)`: WEATHER_TABS survival/navigation/farming/build or weather words.
  `MapEngine.context_for_prompt(…, with_weather)`; pipeline `_my_point()` (memory.user.location_point,
  else location_estimate searched), `_weather_here()` → companion Step 4f when asked.
- `core/app/coords.py`: `parse` (token walk: [letter] deg [min [sec]] [letter]; a decimal ends a coordinate,
  so "51.9 9.0" is two), `decimal`, `dms`, `grid_step`, `grid_label`.
- UI: `ui/panels/weather_block.WeatherBlock` (icon lines); map `LocationInfoPanel` scrolls, coords + copy,
  Today here, buttons Report weather here / This is where I am (`location_set` → `_set_my_location` writes
  memory.user.location_point + location_estimate) / Survive here (adds month, frost, sun, report) / Find
  resources; `ui/dialogs/weather_report.WeatherReportDialog` (temperature only when "I measured it",
  recent reports with delete). Sidebar "Today" section (`Sidebar(memory, where=_my_point)`).
  FlatMap: `show_grid` (`config.map_grid`, toolbar grid button), `hovered` → status line coordinates;
  search box parses coordinates first.
- Library mind map *Read it* → `LibraryPanel._read(node_id, title)`: "b:domain/source" → `book_file` →
  QDesktopServices.openUrl; else Search view.
- Custom sections: `TabManager.remove_custom_tab`, NavPanel right-click / press-and-hold → Delete section
  → `MainWindow._on_remove_tab` (confirm_danger, counts chats).
- Black window flashing every few seconds (owner, Windows): our `ollama serve` had CREATE_NO_WINDOW (no
  console), so every runner it starts per model load got a NEW visible console — with the two models
  swapping on the 8 GB card that's every message. `core/app/quiet.py`: `server()` = CREATE_NEW_CONSOLE +
  SW_HIDE (children share the hidden console), `tool()` = CREATE_NO_WINDOW; hardware's nvidia-smi /
  PowerShell and voice_manager's Piper now quiet too. Test scans core/ui for unquiet subprocess calls.
  Not checked on real Windows here.

## Reader, map in the window, globe, relief (2026-12-03, owner: "a pdf viewer in the app", "like a book",
## "globe is laggy, why a whole new window", "left click doesn't work on the globe", "Ireland looks flat")
- `core/library/book_pages.py`: `open_book(path, domain, source)` → PdfPages (PyMuPDF, per-thread doc,
  render(i, width_px) → QImage, find → page-fraction boxes) | ImagePages (ingest's `_images/<source>_pNNN.jpg`,
  numeric order) | TextPages (QTextDocument A5 pages, UI thread). `last_page/remember_page` memory/reading.json.
- `ui/panels/book_reader.BookReader`: `_Painter` QThread (LifoQueue) + LRU 12; `_Spread` paints 1 or 2 pages
  (two_up: desktop, not zoomed, room; spreads [None,0], [1,2], …), shadow, fold, highlights (Multiply),
  page numbers; click halves / swipe / wheel / keys turn; find scans 25 pages per tick. Opened inside
  `LibraryPanel.open_book` (stack page, views hidden, `back=close_book`, Esc). Search "Read the book" →
  `WikiSearchWidget.read_book(file, title, domain, key, page)`; search_all results carry "key".
  `theme.PAPER` + `paper_color` (#rrggbbaa → QColor order; plain QColor("#rrggbbaa") read it as ARGB).
- Map inside the window: `MainWindow._show_map` (created once at splitter index 1, `_hide_map_panel` from
  _load_tab / wiki / review; Map header button checkable). NavPanel `show_section(None)` hides the column
  and `_fit_splitter(width)` (deferred, gives/takes from the widest visible pane, hidden panes 0) — the
  splitter kept the old 310 px slot as a blank strip. `_open_width` remembered before hiding.
- Globe: `joined_layer(name)` (rings end to end + starts mask, "grid" too), `path_from(xs, ys, move)` = one
  QPolygonF per stroke (addPolygon). NOT the QDataStream-from-bytes trick: it crashed the owner's app
  (the path byte layout isn't fixed across Qt versions; a native crash, not an exception). Lines =
  front points, new stroke at starts/after hidden; areas = rings with any front point, OddEven; points
  rounded to 1.5 px (3 px while dragging) and repeats dropped. 127 → 49 ms solid, 107 → 31 ms wireframe.
- Place names: `map_layers.NAME_FIXES` / `place_name()` (Places + MapEngine._row_to_location): owner,
  "its just derry not london derry".
  `lat_lon_at` (inverse orthographic) → `location_clicked` → MapWidget `_on_globe_clicked`; `marker`.
- Relief: `map_layers.enlarge` (bilinear; np.repeat blocks made flat terraces), `height_tint` (log1p(h/40)
  over 3000 m), hillshade exaggeration max(2, 36/(1+z)); `_relief` 3 stops land → upland → highland
  (MAP "upland" added), lit = base × (1 + k·(shade − sin 45°)).
- Message ⋯ hover button removed (showing it narrowed the bubble → text re-wrapped under the pointer).
- Owner's 44 s reply (2026-12-03 tooltip): prep 83 ms, load 53 ms, reading 1,235 tokens 20.6 s (~60 tok/s =
  CPU, not the RTX 5070), writing 452 tokens 26 s for a ~40-word reply (hidden thinking: plain qwen3:4b).

## Map data: even everywhere (owner, 2026-12-03: "semi usable for anywhere, not just quite usable for one place")
- bootstrap default = no area: world outlines, GeoNames cities1000 (was cities15000), world heights at
  `best_world_level` (8 → 7 → 6, the finest whose estimate fits the card via `check_card(quiet=True)`;
  `MapSettings.auto_level`), climate. `--area` / `--countries` optional extras. PACKED_TILE 7 = 18.2 KB,
  8 = 22 KB (measured on real tiles: 7 ≈ 0.30 GB, 8 ≈ 1.44 GB alone). Owner's machine had no map data
  at all (`--check`: everything "not yet") — that's why Ireland looked flat.

## 64 GB card, model swap, storage (owner, 2026-12-03: "changing card to 64gb", "wikipedia itself is 25gb",
## "download the better ollama model and delete the old one", "level 8 is fine", "where all the storage is going")
- Defaults: bootstrap `MapSettings.card_gb` 64, make_portable `CARD_GB` 64 (LIMIT_GIB constant removed;
  `card_limit_gib`). World heights stay max level 8 (level 9 measured 3.39 GB alone — owner: 8 is fine).
- `MapSettings.card_chosen` (set by --card): `load()` drops a saved card_gb without it — an older run had
  saved 16 (the default then), so best_world_level found nothing fitting and fell to 6 on the owner's 64 GB
  card ("only pulling to level 6"). describe() says the level and why.
- `ollama_local --remove NAME [--force]` → `remove()` = `_remove_from(MODELS_DIR, manifest)`; refuses a
  model in `_configured_models()`; not found → lists what's there + "ollama rm NAME" hint.
- make_portable `show_storage()` (biggest top-level entries + inside knowledge_base/models/map ≥50 MB),
  always printed by step_report / `--check`.

## Owner's storage (2026-12-03, `make_portable --check` on the real folder, 25.5 GB)
- ollama 6.3 (lib 6.2, all GPU makers on purpose), prometheus_setup 5.8 (enwiki dump .part 5.6 — inside
  app\; belongs beside the prometheus folder, setup_dir() finds it there), models 4.5 (old qwen3:4b/1.7b
  still there → `--remove`), knowledge_base 4.2, memory 3.9 (chroma_db 2.5, backups 1.0, model_cache 0.2,
  library_search 0.1), voices 0.7.
- Backups: `core/you/backup.py` now one zip per backup (`backup_<ts>[_label].zip`, deflate), folders still
  read and zipped at the next backup (`_compact_old_folders`), prune deletes files or folders.
  processed_sources.json (one entry per imported file — 100k+ with Simple English Wikipedia) ×30 was ~1 GB.
  `verify_primary_files` reads UTF-8 (cp1252 could call a good tabs.json broken → restore over it when run
  as `python main.py`; the exe sets PYTHONUTF8). tests/test_backup.py.

## Heights download 7× faster (owner, 2026-12-03: "wow 80k tiles takes a long time")
- `bootstrap_map.land_check(level)`: land outlines (map/vector 10m, else built-in 50m) painted on a grid
  4 cells per finest tile + every ring point marked + grown 1 cell → per-zoom "touches land"; world
  heights fetch only those (`get_heights(…, keep=)`): level 8 87,381 → 42,286 tiles (`LAND_TILES`). The map
  colours heights only inside the land mask, and `Layers.heights`/`height_at` fall back to the coarser tile.
- `_KeptConnections`: one http.client connection per thread (proxy via getproxies, CONNECT tunnel),
  anything odd → fetch(). 66 → 136 tiles/s. `map_heights.pack` zlib 9 → 6 (23 → 4.7 ms, 1 % bigger).
  End to end on the real server: 41 → 146 tiles/s. `PACKED_TILE` = land-tile averages (6/7 35 KB, 8 27.5 KB);
  level 8 ≈ 1.25 GB.
- `LAND_TILES` lives in `core/app/map_heights` (bootstrap imports it). `map_layers.summary` counts a heights
  level complete at 90 % of its LAND tiles — against 4^z a full land-only level 8 read "world to level 3".

## Closing froze (owner, 2026-12-03: "it freezes, and doesnt respond")
- `MainWindow.closeEvent`: `_closing` guard (second click), hide + processEvents first, each step timed
  (voice, p2p, ollama, chats, memory, settings, obsidian, backup, background jobs) → logs/close.log
  (overwritten each close; one failing step doesn't stop the rest). `_finish_threads` = ONE shared 2 s
  deadline (was 2 s per thread), returns what was left; no os._exit there now.
- main.py: after `app.exec()` → flush, `os._exit(code)` — skips Python's teardown (joins every
  non-daemon/executor thread, chromadb/torch atexit). Sandbox: close 2.0 s with InitWorker still loading.
  Owner's exact cause not reproduced here — logs/close.log will name the slow step if it still happens.

## Map switches, flat wireframe, wrapping (owner, 2026-12-03: "wiremesh toggle on the app page… toggleable
## borders, rivers, heighmap… tesellation on the flat map, so if you keep going down you hit the top")
- `flat_map.LAYERS` (heights rivers lakes borders ice places: key, words, icon); `config.map_layers` {key: bool},
  missing = shown; `config.globe_style` now both views (Settings → Appearance combo removed). MapWidget toolbar:
  separator + `wire_btn` (spline) + `layer_btns` (phone: own row) → `style_changed`/`layers_changed` →
  `MainWindow._remember_map`. Widgets hold `layers_shown` (NOT `show` — that hid QWidget.show()).
- `_colours(style, show)` carries wire/show + bg/accent/line_strong/faint/muted/wire_water; restyle on change.
  Wire tile: bg, `_graticule` 15°, `_contours(h, z)` (band = floor(h/step), edge where the right/below band
  differs, every 5th band accent; `CONTOURS` 1000 m z0 → 20 m z12) clipped to land, coast accent 1.2 px,
  areas outlined. Globe: lakes outlined in wire; rivers/lakes/borders follow the switches.
- Wrap: cy % 1 everywhere (zoom, drag, keys, `_lat_lon_at`), tiles ty % n; `_copies()` (kx, ky) on screen;
  places per copy (shared overlap list), marker per copy (`_near`), grid parallels per row.
  Icons added: flag, type, spline (lucide-static 1.86.0 via npm pack).

## Model runners left on the graphics card (owner's USB debug log, 2026-12-03 16:55)
- nvidia-smi: 3 ollama.exe from the PC copy (C:\…\app\ollama) still on the card while the USB copy ran;
  its prompt read at CPU speed (6.3 s / 1,100 tokens vs 0.19 s). Cause: `stop()` = terminate() = hard kill
  of `ollama serve` only on Windows; its per-model runner processes survived, each holding VRAM.
- `stop()`: Windows `taskkill /PID /T /F` (tree); POSIX terminate → 5 s → `killpg` (serve started with
  `start_new_session`). `_bind_to_us(proc)`: Windows job object, KILL_ON_JOB_CLOSE (struct 144 bytes, checked
  against x64 layout) → serve + runners die with Prometheus even on a crash. Untested on real Windows.
- `orphans(procs)`: runners (" runner" in the command line) of a Prometheus copy (`_is_ours`: "/app/ollama/" in
  the exe path — never the user's own install) whose parent isn't an ollama process; `_ollama_processes()`
  (PowerShell Get-CimInstance Win32_Process → `parse_windows_processes`; /proc elsewhere); `clear_orphans()`
  in start() before launching; `--status` prints "Left behind: N model runner(s)". Tests incl. a real
  orphan (copied python named ollama) and a stand-in serve whose child must die with stop().
- Same log: the USB run used the Microsoft Store Python on that PC — the USB has no runtime\python yet
  (make_portable's Python step; untested in the sandbox).

## Portable Python installed nothing (owner, 2026-12-04: "[OK] Portable Python ready (36 MB)")
- Run from the Store Python, the portable python's pip said "Requirement already satisfied … in …\Packages\
  PythonSoftwareFoundation.Python.3.13…\LocalCache\local-packages" for everything (Store redirection of the
  per-user site for child processes; both 3.13) → nothing installed; the probe imported PySide6 from there too.
  Exact mechanism not reproduced (a ._pth should isolate it).
- make_portable: `_own_env()` (PYTHONNOUSERSITE=1, PYTHONPATH/HOME/USERBASE/PIP_USER/TARGET/PREFIX removed) + `-s`
  on every portable-python call; `missing_packages(exe, names, inside=RUNTIME)` counts a package only if its
  dist is under the runtime; `_pip` = `--prefer-binary --ignore-installed`, only for what's missing;
  `loads_own_pyside` requires PySide6.__file__ under RUNTIME (prints sys.path otherwise). `_install_packages`:
  pip → CORE_PACKAGES together → each extra alone, failures named via WHAT_FOR, returns True if core OK.
  step_python: PySide6 dir there → missing extras listed (check) / installed (run). main.py drops
  `site.getusersitepackages()` from sys.path when sys.prefix is app/runtime. Tests: tests/test_portable.py.

## Updating itself (owner, 2026-12-04: "check for updates and it will update itself, i.e. auto close pull and
## then reopen"; "check when the app has an internet connection for the first time each day")
- Repo is PUBLIC (api: private false, default main) → no token. `core/app/updater.py` (no Qt): `top_dir()` (.git
  above app/), `repo_url()` (origin http url else REPO_URL), `online()` (HEAD github.com), backends `_Dulwich`
  (porcelain.fetch → refs, get_walker log, status untracked_files="no", reset hard, tree_lookup_path) and
  `_GitProgram` (CLI, quiet); dulwich first. `check()` → Check(ok, current, latest, changes, edited, error, how).
  `apply(sha, undo)`: edited tracked files → memory/backups/code_before_update_<ts>.zip, reset --hard,
  requirements.txt changed → `install_packages()` (portable: make_portable._install_packages; else pip -r);
  memory/update_state.json {ok, error, came_from, now, changes, backup, packages(_ok), undo_to, shown,
  checked_on, latest, waiting}. `due_today()`/`remember_check(c)` (only when GitHub was reached).
  Helper: `start(sha, pid, undo)` spawns `python -m core.app.updater --apply SHA --wait PID --restart` (detached;
  Windows DETACHED|NEW_GROUP|NO_WINDOW) → `_wait_for` (OpenProcess/WaitForSingleObject; POSIX kill 0 + zombie
  check) → apply → `relaunch()` (Prometheus.exe on Windows, else pythonw/python main.py) → logs/update.log.
- UI: `ui/panels/updates_panel.UpdatesPanel` (Settings › Updates, before About): where from, daily switch
  (`config.auto_update_check`), Check (UpdateCheck QThread), changes (≤15), edited note, Update and restart,
  Undo last update. MainWindow `_start_updates()` (end of __init__): last result said once; QTimer 20 s then
  every 15 min → `_daily_update_check` (if due & enabled & .git) → `_update_checked` → Settings PageButton dot +
  status line; dot cleared on opening Settings › updates. `_start_update` → updater.start then close().
- Only the COUNT is shown (owner, 2026-12-04: "just show the amount of updates" — commit messages like
  "minro changes" say little; a WHATS_NEW.md notes file was tried and dropped). `Check.commits` = commits behind
  (decides `available`); `changes` (commit subjects) only for `--check`; state `waiting` = commits.
- requirements.txt += dulwich; make_portable WHAT_FOR. Tests: tests/test_updater.py (6: dulwich + git program on
  real repos — changes, edited backup, ignored files kept, deleted/new files, undo; helper waits for a pid then
  reopens; new packages; no .git / offline). Real check against GitHub from the sandbox: dulwich, 1.2 s.

## Natural landmarks (owner, 2026-12-04: "how much extra space… natural landmarks", then "run it")
- Measured on GeoNames' real allCountries (env "prometheus" now allows download.geonames.org): 13,484,704 rows;
  `bootstrap_map.LANDMARK_FEATURES` (SPNG SPNS SPNT WLL WLLS WTRH FLLS OAS GYSR · PK PKS MT MTS VLC · PASS · GLCR
  GRGE CNYN CAVE SINK; hills 529k + streams 992k left out) = 787,864 → +105 MB in locations.db, kept source
  map/geonames/landmarks.txt.gz 26 MB (`LANDMARKS_ESTIMATE` 130 MB). `get_landmarks()` streams the 423 MB zip
  (or an unpacked allCountries.txt) → gz → zip deleted; `build_locations_db` reads *.txt.gz, keeps KEEP|LANDMARK.
  `MapSettings.landmarks` (default on), `--no-landmarks`/`--landmarks`, describe + `--check` count them.
  Fixed on the way: KEEP_FEATURES had "WTRF" — GeoNames' waterfall code is FLLS. Real run here: 172,195 towns +
  787,864 landmarks = 148 MB.
- `map_layers`: `LANDMARK_KINDS` water/summit/pass/other, `LANDMARK_WORDS`, `landmark_kind`, `Landmarks.visible`
  (from z9; water ≤ half, then by elevation; `+feature` so SQLite uses the lat/lon index — feature index walked
  every mountain: 139 → 1 ms). `Places.visible` = towns only (`feature LIKE 'PPL%'`) and picks the population
  index for big boxes (>50 deg², `+lat/+lon`) — zoomed out it took 230 ms a redraw → ≤17 ms everywhere.
- FlatMap layer "landmarks" (LAYERS, mountain-snow icon): `_draw_landmarks(p, taken)` after places — all symbols
  first (blue dot / triangle / amber diamond / square), then names from z11 (peaks "Name 1,038 m") avoiding names
  and OTHER symbols. MapEngine `nearby_landmarks(lat, lon, km, limit)` (nearest water always included, ≤30 km),
  `_toward` 8-point, `describe_landmark`; LocationInfoPanel "Nearby" (6 icon rows; `icon_line` rows now carry
  `.icon`); `context_for_prompt` "Nearest water on the map: …" + "High ground and passes nearby: …".

## Emergency reference, map search, why slow (owner, 2026-12-04)
- "no module named generate_reference": the button imported it from the top level; it's `tools.generate_reference`
  since the Nov-09 tidy-up. Its reportlab PDF was also broken (title cut off, column overflow, white on black,
  ¾ empty) and pip-installed reportlab at run time. Now Qt: `build_html()` (one A4 page per part, 2×2 table,
  `_title`), `CSS`, `generate_pdf(path)` = QPdfWriter A4 12 mm + QTextDocument.print_ (QGuiApplication made if
  none) → returns the path. Window saves app/Prometheus_Emergency_Reference.pdf and opens it
  (QDesktopServices). tests/test_reference.py (6 pages, every section's last line, nothing off the edge).
- Map search only read map/locations.db (GeoNames) — absent until bootstrap's places part → nothing found, and
  LIKE %q% by population picked bigger names merely containing the words. `MapEngine.search_locations`:
  "name, country" → GeoNames rows (≤500) else `_natural_earth_towns()` (map/vector 10m/50m populated places,
  `_ne_countries` code→name); rank (wanted country, exact/starts/contains via `_fold` accent-free, −population);
  `has_place_list()` → the "not found" hint names `bootstrap_map.py --only places`.
- Speed: `hardware.gpu_share(url, model)` (/api/ps size_vram/size) + `slow_note(share)`; MainWindow
  `_check_gpu_share()` after every reply (thread → `_GpuBridge`) → `_gpu_measured` says it when it drops
  below 95 % (or moves 15 points), and when it's back. tests in tests/test_map_search.py.

## Retro/night themes + Signalling (roadmap 3, owner: "love the crt and terminal, more in the same vein")
- THEMES + BRANCHES + THEME_INFO: night (base dark, "map": "night" → MAP["night"] all-red map, category colours
  red, PAPER_NIGHT reader pages), white_phosphor, blue_phosphor. (teletype removed 2026-12-11 → `theme.REPLACED` sends it to cassette.)
  `map_color` uses THEME_INFO "map" else base. `FLASH` = the whole-screen lamp colours.
- `core/app/morse.py`: CODE/BACK, encode (SOS as one run), decode ("?" unknown), unit_ms (1200/wpm), timeline,
  seconds, SIGNALS. Tools › Signalling (`SignalPanel`): lamp frame, Whole screen (`_FullScreenFlash`), SOS, beep
  (winsound.Beep on Windows), repeat, Read a signal. tests in test_tools (TestMorse).

## Tools page (roadmap 2, 2026-12-04)
- `core/app/calc.py`: own tokenizer + recursive descent (expr/term/unary/power/postfix/atom; implied ×; ²³ →
  ^; unary minus looser than ^; functions take `unary`); `CalcError` plain words; `fmt`; `Calculator` (memory,
  ans, degrees, history ≤200). Practical: water_per_day/water_days/bleach_drops/boil_minutes/food_kcal/
  clear_sky_sun_hours (Haurwitz clear-sky GHI × 0.55; Dublin Dec 0.5 / Jun 4.8) / solar / UNITS + convert.
- `ui/panels/tools_page.py`: ToolsPage(where) {calc, water, food, solar, walk, units}; `_Here` (usual temp from
  climate normals, height_at); CalculatorPanel state memory/calculator.json. MainWindow PAGES += Tools (icon
  calculator), bar TOOLS, `_open_sub` → show_tool; `PageBar.checked()`. Icons added from lucide-static 1.86.0:
  calculator ruler scale footprints battery-charging book-audio book-plus calendar-days contact flashlight
  headphones moon-star notebook-pen telescope user-round sun-medium. tests/test_tools.py (10).
- This copy moved under Settings › Updates (owner): one section "updates" = UpdatesPanel + heading + ThisCopyPanel;
  refreshed on first opening updates.

## English place names (owner, 2026-12-04: "An Dá Chích Anann … more commonly referred to as the Paps")
- bootstrap_map `get_english_names()` (in get_places, after landmarks): `_kept_ids` → alternateNamesV2.zip read
  in place (en, not colloquial/historic; preferred then shorter) → map/geonames/english_names.tsv.gz, zip
  deleted. `build_locations_db`: `english_or_local(local, en or english_alternate(...) for landmarks)` (variant
  spellings / substrings / ratio ≥0.85 keep the local; `english_alternate` = an ASCII untagged alternate with an
  ENGLISH_WORDS word when the name has none — "The Paps East"); new column `local_name` (+ index); rebuild when
  the names file is newer. OSM close-up: `name:en` first. MapEngine: `_has_local`, search name OR local_name,
  `Location.local_name`, rank/exact on both, describe "Name (local)". inventory "English place names" item.
  Real IE data: 18,943 places, 102 renamed (Errigal Mountain, Keeper Hill, The Paps East).

## Source to page (owner, 2026-12-04, roadmap item 1)
- `PreparedAnswer.source_links` (both paths): `QueryPipeline._links` (reset per prepare) filled by `_source_line` /
  `_pictures_for` / auto pictures via `_remember_link(label, domain, source, page, passage)`; `_source_links(sources)`
  → book | wiki ("Wikipedia — T") | note ("Obsidian — T") | text. Window `_answer_media` 3-tuple; history
  `source_links`; ChatView `source_clicked`, `ImagePanel(links=)` → #quietBtn per source (KIND_ICONS book-open/
  globe/notebook), `_place_sources` in load_tab/_show_earlier. `MainWindow._open_source`: book → book_file →
  LibraryPanel.open_book(page) + `BookReader.mark_passage(passage, page-1|None)` (`book_pages.passage_phrases` =
  4-word runs spread through it; page ±1, or the whole book ≤400 pages), missing file → `_show_source_passage`;
  wiki → closest_article → search._show_article; note → `obsidian.note_file` → reader. tests/test_source_to_page.py.

## Settings › This copy (owner, 2026-12-04: "where do we see the modules installed and missing?")
- `core/app/inventory.py` (no Qt): `scan(root, point, whisper_size)` → Report(items: Item(group, name, state
  ok|missing|outside|partial, detail, job: Job(label, args, online, size, restart, long), size_bytes), folders,
  total, card_gb, limit_gib). Groups: The AI (find_ollama inside?, `_configured_models` here/default_store/none →
  `--move NAME`/`--pull NAME`), Voice (setup_voice.py), Python packages (requirement_names + importlib.metadata;
  portable → make_portable --only python, else pip install; Python itself OUTSIDE only on Windows), Map
  (bootstrap_map --only world|places|heights|local --area|climate; heights complete vs LAND_TILES), Library
  (`new_books` = ingest's md5(path+mtime) key not in processed_sources.json; LibraryIndex.fresh; Simple
  `--download-wikipedia --extract-only`; full `--download-wikipedia-full --top 1000000`), Check (bench --quick).
- `ui/panels/this_copy.ThisCopyPanel(where, whisper_size)`: `_Scan` QThread; cards per group (icons.heading
  "X · n of m here"), row = mark icon + name/detail + job button (one per command; repeats say "comes with the
  one above") + caption; storage card with QProgressBars. `run(item)` → QProcess(`python_program()` (python.exe
  beside pythonw.exe), ["-u", *args], cwd PROJECT_DIR, PYTHONUNBUFFERED/UTF8, Windows CREATE_NO_WINDOW via
  setCreateProcessArgumentsModifier), merged output → log + last line + % → bar; Stop = taskkill /T (Windows) +
  kill; done → refresh, Restart (job.restart) → `restart_requested` → `MainWindow._restart_app` →
  `updater.start(restart_only=True)` (helper waits for the pid, then relaunch) + close; bench report path
  (logs/bench_*.md in output) → Open the report. Replaced Settings "Map data". Refreshed on first open.
- `make_portable --only models,ollama,voice,python,launchers`. tests/test_this_copy.py (6).
- Owner, 2026-12-04: "WinError 5 … library_search.building -> library_search.sqlite" — Windows can't replace an
  open file (the window had the index open while an import ran). `core/app/swap.py`: `swap_in(tmp, target)` (8
  tries, then `<name>.next`; returns False), `finish_pending(folders)` in main.py before anything opens files
  (memory, map, knowledge_base), `pending()`. Used by LibraryIndex.build (`in_place`; `_open` takes or reads a
  waiting .next), bootstrap_map (locations.db, local.sqlite, climate), wiki_full. tests/test_swap.py (3).
- Owner: "2 not imported yet … these continuously fail" — scanned PDFs (no text) were `continue`d silently, never
  recorded, retried and listed forever. ingest: extraction in try → `_NoText`/any error → `_record_unreadable`
  (processed entry chunks 0, paged True, `unreadable` why; one line printed; run carries on). inventory:
  `OPTIONAL` state (close-up, full Wikipedia, "Scanned books (no text to search)"), not in `missing()`, not in
  "n of m here".

## You › Status (owner, 2026-12-04)
- `ui/panels/status_page.StatusPage(memory, where, engine, config)`: alert (memory alerts) + `_Card`s (where,
  light via `daylight_words`, today (big = report or "Usually a to b °C"), water (nearby_landmarks kind water,
  30 km), priorities (`generate_priorities(user.assessment_answers)[:3]` — the assessment now saves its answers),
  battery (`core/app/battery.read()`: Windows GetSystemPowerStatus, /sys/class/power_supply, pmset), waypoints).
  Refresh on show + 60 s. You bar "status" first and the default; `_you_page("status")` kept.
  tests/test_status.py (4).

## Getting somewhere on the map (owner, 2026-12-04)
- `core/app/waypoints.py`: km_between, bearing (true, initial great-circle), toward/short_toward, `Heights` (one
  ro connection + tile cache, finest level first), `climb` (samples every 100 m, ≤200), `walking_minutes`
  (Naismith 5 km/h + 1 h/600 m), `route` (climb only ≤60 km), `describe`, `duration`. `Waypoints`
  memory/waypoints.sqlite: waypoints(id,name,lat,lon,kind,note,created), trail(lat,lon,t); add/rename/delete/all/
  near(30 m)/walked (skip <20 m)/trail/clear_trail/trail_km. Llanberis→summit: 7.4 km, 145°, 942 m up, 3 h 03.
- `sky.sun_position(when, lat, lon)` → SunNow(azimuth, elevation) (London midsummer noon 180°/61.9°).
  `ui/panels/sun_compass.py` sun_words (night → Plough/North Star or Southern Cross), SunDial, SunCompass.
- LocationInfoPanel: `where` (window's `_my_point`), `store`, "From you" row, waypoint row, Sun compass,
  Save/Rename/Delete waypoint buttons, `waypoints_changed`. MapWidget `set_where`, `refresh_overlays` (canvas
  me/waypoints/trail), `waypoint_menu`. FlatMap `_draw_trail/_draw_route` (dashed accent, label at middle,
  `_beside` = nearest world copy)/`_draw_waypoints` (flag, names from z7)/`_draw_me`. `_set_my_location` →
  `Waypoints().walked`. Map bar You += Waypoints. tests/test_waypoints.py (7).

## Guides without the AI (owner, 2026-12-04)
- `core/app/guides.py` GUIDES (cpr bleeding choking burns cold shock recovery water fire shelter): key, title,
  icon, medical, words, steps [{text, detail, timer, repeat, beat, note_time, guide}]; `match(text)`, `fmt_time`.
  Figures = knowledge_base guides (bleach 2 drops/L 30 min; boil 1 min). emergency_procedures.md CPR updated
  (compressions first, 30:2, 100–120/min; test_answer_quality wants "30 chest compressions").
- `ui/panels/guides.py`: GuideList (quickBtn tiles), GuideView (`_big()` sets font-size by STYLESHEET — the QSS
  overrides setFont pixel sizes), `_Timer`, `_Beat` (count to 30 → "2 breaths" ~5 s), note time, link, Ask (last
  step, `ai_ready`), keys. QuickAccessWidget: stack [list page with guides first, holder(GuideView)], `open_guide`.
  MainWindow `_show_quick_access(guide)`, `_ai_ready` (from `_on_ollama_checked`), `_on_error` → `guides.match`
  of the last user message → medical: note + open; else a note. tests/test_guides.py (7).

## Map search + Info button (owner, 2026-12-04: "searching on map doesn't work, for landmarks, placenames or
## coordinates", "the side bar doesn't close when pressing the sidebar button")
- Cause: a window-wide `QShortcut("Return")` (→ input_bar.submit) took Return from EVERY line edit; the map's
  returnPressed never fired in the window (worked in MapWidget alone). Removed — ExpandingTextEdit sends on
  Return itself. A test checks main_window.py has no Return shortcut.
- `search_locations(query, limit, near)`: exact (`= COLLATE NOCASE`) → prefix → contains (only if <10 so far);
  rank (country, exact/prefix/contains, 50k+ towns by size, the rest by `_km` from `near` = map centre).
  `describe_result(loc, near)` ("Spring — spring · Ireland, 84 km west", peaks/passes with height), `exact()`.
  MapWidget `_do_search`: one exact → `_go_to_result` (zoom 13 landmark / 11 town / 9 city), else `_pick_result`
  (QMenu under the box).
- Info button on Map: enabled; toggles `_map_widget.info_panel` (`config.map_info_open`, saved).

## Review: gates together, how-to routes, unknown GPU (2026-12-04)
- `QueryPipeline.decide(query, tab_id, top_score, suff, has_contradiction, intent)` = decision gate →
  sufficiency override → contradiction never DIRECT (was: good sources that disagreed → DIRECT; the gate
  only heard "conflict" from a score spread). DIRECT only if SUFFICIENT + score ≥85 + no contradiction;
  emergency never downgraded. `ContradictionDetector._check_pair` looks for the positive pattern with
  negation spans removed ("do not boil" counted as "boil" too). `trace.contradiction`.
- `librarian.steps_part` → (part, "heading"|"lines"|"mention"); `gives_steps` (≥2 numbered/bulleted items
  or ≥3 sequence words); all "mention" → `NO_STEPS_LEAD` (don't write steps). `trace.steps_from` (also
  "no book passage on the subject — …"); print_recent shows it.
- `hardware.recommend(hw, on_gpu, slow_seen)`: Ollama silent → reason starts `hardware.UNSURE` ("Ollama
  didn't say whether it uses…"), `_apply_power` Step 4 says "💡 Full power — …" every start;
  `slow_seen` (config.power_slow_seen) → low. `speed_verdict(last_stats)` (reading <500 tok/s on ≥300,
  writing <25 on ≥30). `MainWindow._gpu_measured(share, slow, how)`: 2 slow in a row (share unknown or
  <0.95) → auto: `_apply_power("low")`, else status warning; once. tests/test_gates_together.py, test_power.

## Layout "C": pages along the top (owner, 2026-12-03: "pages on the top… sub pages on the left bar… dont
## use a popup setup for settings"; picked C of 4 mockups)
- Header: logo, `PAGES` Chat Library Map Tools You Settings (`nav_panel.PageButton` #pageBtn, `dot`), stretch, day,
  Quick help, Info (`_sidebar_btn`, icon only). Gone: ☰ `_chats_btn`, Situation check/Skills/Map/Settings/
  More buttons, `_show_reset_dialog`.
- Body = QHBoxLayout [left bars (one visible) | splitter[`_pages` QStackedWidget | sidebar]]. `_bars[page]`:
  Chat = NavPanel; others `ui/page_bar.PageBar(title, icon, folded)` — title + fold (WIDE 230 / NARROW 60,
  `config.bar_folded[page]`), `add_group(heading, items, "one"|"switch"|"action")` → picked/toggled/acted,
  set_checked (silent), set_words, button(key).
- `_show_page(name, sub)` → `_show_page_frame` (buttons, bar, page; Settings `flush()` on leaving; Info panel
  only on Chat/You, `_info_on`) ; `_open_sub(page, key)`; pages made lazily in `_page_widget`. `_load_tab`:
  wikipedia → Library, review → You › review, else Chat frame. Old `_show_map/_show_settings/_show_wiki_panel/
  _show_review_panel/_show_assessment/_show_skill_tree/_show_doc_context/_show_dev_panel` now open pages.
- Library page: stack [LibraryPanel (`use_outside_switch`, `show_view(i)`), DocumentContextWidget]. Map: MapWidget
  `compact=True` (search wide + zoom; `_extras` hidden; bar presses the hidden buttons: `_map_switch`,
  `_map_action` home/weather). You: Situation check + Skills fresh each pick, ReviewPanel kept;
  `_on_review_changed` → You dot + "Review (n)". Settings: `settings_dialog.SettingsPage` (SettingsForms mixin
  shared with SettingsDialog, which the theme tests still use) — sections stack, `_watch` every field → 400 ms
  → `_save` → `changed` → `MainWindow._after_settings` (Ollama check only if the URL changed, voice only if
  changed); `refresh()` on every visit (memory may have changed; not counted as a change). Extras from the
  window: Map data, Developer (`DevPanel.embed()`), Reset (danger buttons → existing `_reset_*`), then About.
- NavPanel: no Library/Review pins, Quick help hidden on desktop, column head fold button → `fold()`, `_unfold`
  rail button. tests/test_pages.py (4); test_navigation updated. Screens checked with
  scratchpad/built/run.py + run2.py (behaviour: live theme, Ctrl+D, review dot, Info per page, map bar).

## Globe zoom (owner, 2026-12-03: "any way we can zoom more on the globe?")
- `MAX_ZOOM` 40 (was 4), wheel ×1.25. `FINE_ZOOM` 6: `_use_fine()` → ne_10m land/lakes/rivers/borders from
  map/vector (`load_fine` on a thread, `_fine_loaded` signal); built-in 50m until then / without.
- `Joined` per layer: unit vectors (no trig per frame), starts/first/ring, per-ring caps (centre, cos radius).
  `_project_layer` skips rings whose cap is out of view (screen reach → view angle), then x = p·east,
  y = p·north, cosc = p·centre. Lines also cull off-screen points; areas drop rings whose screen bbox misses,
  and rings >400 points reaching past the screen go through `map_layers.trim_to_box` (60 px margin).
  Fine data at zoom 6/20/40: 49/30/26 ms solid, 25/15/18 wireframe (was 115–190 before culling).

## Setup on a new PC (owner, 2026-12-04: "it fails on ollama even though ollama is on the usb")
- setup.bat checked `where ollama` (PATH only) → the USB's app\ollama copy was never seen. Now
  `ollama_local --find` (find_ollama: own copy → PATH → installer places) in setup.bat/sh, and
  `--get-missing` (only the configured models not in models/; was hard-coded qwen3:1.7b + LFM).
  setup.bat sets PYTHONNOUSERSITE=1 with the portable runtime. Not run on real Windows here.
- Owner: "ollama not recognised … as a command" → `app/ollama.bat` → `ollama_local --cli ARGS` (`run_cli`:
  find_ollama, our port/models, temporary serve unless `_NO_SERVER`; `pull` uses it). cmd runs ollama.bat from
  the current folder before PATH, so `find_ollama` asks which() for "ollama.exe" and refuses .bat/.cmd, and
  debug_run.bat uses `where $PATH:ollama.exe` (SYS_OLLAMA) for an installed copy. (kill_ollama.bat/.sh were
  replaced by stop_all.bat/.sh on 2026-12-09.)
- Then "runtime\python\python.exe: … No module named 'core'": the embeddable Python's ._pth replaces
  sys.path and `-m` adds no cwd. `enable_site_packages` also inserts `..\..` (APP_ON_PATH, relative to the
  ._pth = app\), returns changed; `make_portable --fix-runtime` (first thing in main) run by setup.bat,
  ollama.bat, debug_run.bat when they use the runtime. Reproduced + fixed on Linux with a real python._pth.
- Then "cant see my graphics card": serve log = Ollama 0.20.5, `inference compute … library=cpu`, "Vulkan
  support disabled. To enable, set OLLAMA_VULKAN=1"; 15.2 GB RAM with 1.3 GB free, 4B + LFM evicting each other
  on CPU, 50–60 s model loads from the USB. `start()` → `_launch()`; per PC (`_machine()` = hostname) in
  memory/ollama_gpu.json: `needs_check` (none, or cpu/unknown older than RECHECK_DAYS 7) → `_wait_for_discovery`
  (≤ DISCOVERY_WAIT 45 s reading SERVE_LOG, `found_devices` parses the lines) → card → "gpu"; cpu → stop,
  `_vulkan` = True (`_env` sets OLLAMA_VULKAN=1), relaunch → "vulkan"/"cpu"; no report → "unknown".
  A user's own OLLAMA_VULKAN skips it. `--status` prints the route + app\ollama\lib\ollama folders.
  Tests: setUpModule marks the PC "gpu" in a temp state file (real stand-in-serve tests mustn't wait).
- Then "im not hearing anything": setup_voice --check passed Piper (one-shot `vm.speak`) but never played
  anything. `step_speakers`: config.voice_enabled, Settings' voice, `_PiperProcess` (--json-input, as replies)
  → `tts.play_now(path)` (winsound sync / aplay…; returns the error) + default output device (sounddevice);
  skipped when check mode isn't a tty (This copy). Whisper "" on a character voice → note, not a failure.
  Mic list: default + each name once. Summary names what failed (was "see the [X] lines" with none).
  Checked with real Piper 2023.11.14-2 + test_voice and a stand-in aplay (both outcomes).
- Its result: "Windows couldn't play it: Failed to play sound" (default = SteelSeries Sonar - Chat; owner then
  changed/reset the default — still nothing). tts: `output_devices()` (MME names once), `_device_index(name)`,
  `play_with_sounddevice(path, device, stopped)` (resamples to the device's rate if refused), `play_now(path,
  device)`; `config.tts_output` ("" = default) → `_play` uses sounddevice for a chosen device; PlaySound raising →
  sounddevice; `_problem` → `on_problem` (window `_speech_bridge` → `_speech_problem` chat note + status, once
  per text). The player loop used to swallow it silently. Settings › Voice "Play through:" combo. setup_voice
  prints the wav format and lists speakers when playback fails. tests/test_speech_output.py (fake sounddevice).
- Debug log 22:00 (USB PC): Vulkan route works (RX 6600S + the built-in Radeon both used: Vulkan0/Vulkan1 +
  304 MB on CPU); after loading, replies 0.5–1 s to speak, ~31 tok/s; the wait is the model load from the USB
  (43–57 s, "llama runner started in 51.71 seconds") once per start. Same run crashed: "QThread: Destroyed while
  thread '' is still running", exit -1073740791 — a running QThread replaced/dropped. `ui/threads.keep_alive(job)`
  holds a running job until `finished` (before replacing _prepare_worker, _llm_worker, _training_worker,
  _init_worker; book_reader painter on open/close; doc_context IndexWorker). tests/test_threads.py reproduces the
  crash in a subprocess (drop → abort) and shows keep_alive (kept 1 → left 0).
- Then the status line "models are in app\models, but the Ollama at http://127.0.0.1:11434 isn't reading them":
  that PC also has an installed Ollama on 11434; ours (running, busy loading from the USB with ~2 GB RAM free)
  missed the 3 s /api/tags check, so is_available fell through to 11434 (no models). Now `LLMEngine.is_available`:
  our serve running (`ollama_local.own_running`) → only our URL, 10 s timeout, never another; else as before.
  `own_problem()` = "busy — …" / "stopped (exit code N): <last error line of the serve log>" / "not started";
  window: own-busy message, and the models-missing message names it + stop_all.bat. Each 10 s check calls
  start() again, which relaunches a stopped serve.

## Sandboxed code interpreter (owner's spec 2026-12-04; built 2026-12-08) — app/docs/plans/sandbox.md
- `core/sandbox.py` (no Qt): `run(code, inputs, time_limit, how, folder, keep_dir)` → `Result(ok, output, error,
  kind ok|error|timeout|memory|network|blocked, seconds, how, files)`, `says()`, `for_model()`. Child = `python -I -B
  sandbox_runner.py` (RUNNER: pre-imports heavy libs the code names; `sys.addaudithook` refuses STOP events
  (os.system/exec/spawn/fork, subprocess, socket.*, ctypes, chmod…), `open` outside cwd/Python's own dirs, writes
  except output.*, code.py/runner; exec with a builtins dict: no exec/eval/compile, `__import__` = ALLOWED list,
  NETWORK → "Network access is disabled"). POSIX preexec RLIMIT_AS 512 MB/core 0/fsize 20 MB + own session (killpg);
  Windows `_windows_job` (memory, ActiveProcessLimit 1, kill on close; untested on real Windows). `choose_how`:
  docker (image already present) → firejail → `unshare -rn` → process. 5 s / HEAVY_TIME 10 s.
  `CODE_SYSTEM` (REASONING line + ```python block, works with small models; EXECUTE_PYTHON_TOOL kept for roadmap 6),
  `parse_reply`, `FIX_NOTE`, `wants_code` (words/files, NOT bare operators), `find_input`.
- By request only: `config.sandbox_enabled` (off) + `sandbox_auto_run`; Settings → Model checkboxes;
  InputBar `#codeBtn` (</>, code-xml, checkable, shown only when enabled) `code_mode()`. MainWindow
  `_wants_sandbox` (not emergency/crisis) → `_run_code_path` (CodeWriter QThread) → `_code_written` (CodeCard
  `ui/chat/code_card.py` via `ChatView.add_card`) → Run → `run_sandboxed_code` Signal → `_on_run_sandboxed_code`
  (SandboxWorker) → `_code_ran`: error → one fix (attempt 2 auto-runs); ok → PreparedAnswer(turn_context = output)
  → `_answer_prepared`; history[-1]["code"]. Cancel / no code → `_answer_without_code` (`_skip_code`).
  tests/test_sandbox.py (9: spec failure modes, escapes incl. the __subclasses__ trick, pandas http, files).
  Whole-window run with stand-in models: scratchpad/codeflow/run.py.
- Retracing (owner, 2026-12-08: "retrace its steps easier"): `sandbox.code_note(record)` appended to an
  assistant message with history "code" in `ContextManager.messages_for` (saved history unchanged);
  `last_program(history)` → CodeWriter's `earlier` ("change that program rather than starting over").
  scratchpad/codeflow/follow.py checks both in the window.
- GPU crash on the home laptop (owner, 2026-12-08, RTX 5070): `ollama_local.has_nvidia()` (nvidia-smi on PATH /
  System32 / /proc/driver/nvidia) → never Vulkan there (a remembered "vulkan" is ignored; processor-only on an
  NVIDIA PC → "cpu" + "NVIDIA card, but Ollama didn't find CUDA"). Cause not confirmed.

## People cards (roadmap 4, 2026-12-08)
- `core/you/people.py` (no Qt): FIELDS (relation, skills*, allergies*, conditions*, medications*, blood type,
  carrying capacity; *lists), `Person` (to_text/from_text via obsidian's dump/parse_frontmatter; notes = body;
  unknown props kept; "a, b" strings → lists), `People(folder=memory/people)`: all/get (any case)/add/save(person,
  old_name) (rename moves; duplicates → ValueError)/delete/`set_field` (lists append once; "notes" adds a line —
  for roadmap 6)/`named_in`/`for_prompt(text, medical)`. `sync_vault(<vault>/Prometheus)` both ways with sha1
  digests in memory/people/.sync.json (one side changed → copy; both → newer mtime; deleted on one side and the
  other unchanged → delete). obsidian.sync Step 5 calls it.
- Pipeline `_people_context` (MEDICAL_TABS or intent emergency/diagnose → everyone's medical line; named →
  whole card) → knowledge `context` (Step 7a) and companion turn context (Step 4g).
- `ui/panels/people_page.PeoplePage` (You › People, contact icon): list + Add person (QInputDialog) + card form
  (QLineEdit/blood-type combo/notes), autosave 600 ms, Delete card (confirm_danger), `theme.fit_controls`.
  tests/test_people.py (8).

- Skills bank (owner's spec, 2026-12-11): FIELDS += certifications/languages/tools (lists), availability/clearance/
  "emergency contact" (plain; from_text reads emergency_contact too); `SKILL_FIELDS`; `Person.skill_words`; summary
  carries them. `People.skill_matches(person, query)` (query words minus `_ASK_WORDS`, each word's stem at a word
  start), `search_skills`, `team_skills` (proficiency "(…)" dropped, case-folded, "X Level 2" folded into "X" if
  someone has plain X). `wants_skills`/`skill_asked` (_WHO) → for_prompt adds who has it (or everyone's skills when
  nobody). app_tools: `who_knows`, `card_lookup` ("what is X's <field>?"), _FIELD_WORDS + note patterns (speaks / is
  certified in / can use; leading a/the dropped). tool_calls `who_knows`. PeoplePage: search box (filters, shows the
  match), field icons (award, languages, wrench, pill, phone…), "At a glance" bullets (no chips). StatusPage "team"
  card. tests/test_skills_bank.py (8).

## Journal (roadmap 5, 2026-12-08)
- `core/you/journal.py` (no Qt): memory/journal.sqlite entries(id, created, day, text, place, weather, lat, lon);
  `Journal` add (ValueError if empty)/update/delete/all(query: every word in text+place+weather, newest first)/
  newest/count/with_places; `Entry.meta()`; `group(entries, today)` Today/Yesterday/This week/Earlier;
  `wants_journal` (_ASKS: journal/diary/log/wrote/when did we/last time/did we find…/yesterday/last week);
  `for_prompt(question)` = entries `relevant` to the topic with _JOURNAL_TALK words (when/did/find/last…)
  removed, else the newest; ≤4 × 60 words.
- `config.journal_for_ai` (True; Settings → You). Pipeline `_journal_context` → knowledge context (Step 7a) and
  companion parts (after people).
- `ui/panels/journal_page.JournalPage(stt, tts, day, place, where, weather, journal)`: box + day label + place/
  weather boxes (prefilled: memory location_estimate, `MainWindow._weather_words` = latest report ≤12 h) + mic
  (press = stt.listen(auto_stop=False), release = finish_listening → `_Heard` signal → `_insert_heard`) + Save;
  timeline cards with Read aloud (tts.begin_reply/on_token/flush), Edit (inline box), Delete (confirm_danger).
  You bar "journal" (notebook-pen); Status page "Journal" card (newest). Not yet: map pins, Obsidian daily notes.
  tests/test_journal.py (4).

## The AI using the app — fixed patterns (roadmap 6, part 1, 2026-12-08)
- `core/ai/app_tools.py` (no Qt): `handle(text, AppContext)` → `ToolResult(kind, reply, undo, offer, wrote)` or
  None. ORDER: note_on_person (_ASK_TO_NOTE "take note/note/remember/write down/record/add (that)" + `_person_note`
  patterns: X's <field> is …, is allergic to, takes/is on, can carry, knows/is good at, has → notes; _FIELD_WORDS
  synonyms; unknown field → notes "field: value"; no card → offer "Make X's card and save it"), log_entry (_LOG
  "log/journal/write in my journal (that)"), save_spot (_SPOT "save/mark this spot as …"), calculate (whole
  message a sum; x → ×, "15% of 200"), convert_units (_UNIT_NAMES → calc.convert), sky_now (`sky.daylight_words`
  — moved from status_page into core/app/sky), map_lookup (_FAR how far/which way/distance/how long to walk →
  search_locations + waypoints.route/describe; nearest water; height_at). Undo restores the card file (or deletes
  a card the offer made), deletes the journal entry / waypoint.
- Window `_try_app_tool` (in `_generate_response` after routing, not crisis): reply as an assistant message
  (spoken), history `tool`, `ui/chat/action_row.ActionRow` (offer button + Undo; an offer's own undo shows Undo),
  `_app_tool_changed` refreshes People/Journal/map overlays. tests/test_app_tools.py (6, incl. messages that must
  NOT be caught); whole window: scratchpad/codeflow/tools.py.
- Still to do: Ollama tool calling for anything the patterns miss (EXECUTE_PYTHON_TOOL waits for it), messages
  after P2P.

## Planting calendar (roadmap 7, 2026-12-08)
- `core/app/planting.py` (no Qt): `daily(monthly)` (values on each 15th, straight lines, wraps), `season(normals)`
  → Season(last_frost, first_frost (day of year), frost none|all year|some, growing_days, mean, low) — frosty =
  daily low < FROST_LOW 4 °C, walked back/forward from the warmest night (both hemispheres); growing = mean ≥ 5.
  CROPS (14: low/high mean °C, hardy, days, after_frost_weeks, indoors_weeks, sow|plant); `good_days` (tender:
  window from last frost + offset, ripe before first frost); `months_for` (≥10 days); `calendar`, `this_month`.
  Checked: Dublin mid Apr / early Nov, Moscow late Apr / early Oct, Christchurch mid Sep / mid May; no indoor
  starts where there's no frost.
- `ui/panels/planting_panel.PlantingPanel(here)`: _Answer (frost line), this month (card), `_Chart` (painted:
  crops × months, accent_fill cells = outside, accent outline = indoors, this month on raised), key, how line,
  "Ask the farming books…" → `ask(section, question)` → ToolsPage.ask → `MainWindow._ask_in_section`.
  TOOLS += planting (sprout). tests/test_planting.py (8).

## Star finder (roadmap 8, 2026-12-08)
- `core/app/stars.py` (no Qt, no data files): STARS (~36 brightest, J2000 RA h/Dec/mag/how to find), ELEMENTS
  (Standish table 1, a e I L ϖ Ω + rates/century), `days`, `sidereal_degrees` (GMST IAU 1982 + lon), `horizontal`
  (az from north, alt), `heliocentric` (Kepler), `planet_radec`/`sun_radec` (geocentric, obliquity 23.43928),
  `moon_radec` (short Meeus, ~1°), `elongation`, `sun_altitude`, `darkness` (day/twilight/dark at −12°),
  `whats_up(when, lat, lon, min_alt 5, faintest 2)` → Body(name, kind, az, alt, mag, hint) brightest first
  (Mercury only >15° from the sun), `find_south_pole_or_north`. Checked: GMST J2000 280.4606, oppositions
  (Jupiter 2024-12-07 179.2°, Mars 2025-01-16 175.7°, Saturn 2024-09-08 177.8°), Venus GEE 47.2/45.4 exact,
  Polaris alt ≈ lat, Dublin midsummer noon sun 60.0°. (astropy install was refused in the sandbox.)
- `ui/panels/sky_panel.SkyPanel(here)`: time combo (now…+6 h), _Answer (darkness + find north/south), `SkyChart`
  (painted: overhead centre, N up, E LEFT; dot size by magnitude; planets/moon ringed — shape not colour; the
  LISTED 14 labelled), list. TOOLS += sky (telescope). app_tools `stars_now` ("what's in the sky", "which planets",
  "find north by the stars"). tests/test_stars.py (6).

## Battery saver (roadmap 9, 2026-12-08)
- `battery.saver_level(b, low_at, off_at, current, enabled)` → normal|low|ai_off (plugged/charging/no battery →
  normal; 5-point hysteresis up). config battery_saver/battery_low_at 30/battery_ai_off_at 10 (Settings → Model).
- Window `_battery_tick` (60 s + 5 s after start): low → `low_power_active` + `_apply_power_limits` + note;
  ai_off → also `ollama_local.stop()`, `_check_ollama` returns early, `_generate_response` answers "The AI is off…"
  AFTER app tools (they still work); normal → power mode restored, `_check_ollama()` if it was off.
  tests/test_status.py TestBatterySaver; window check scratchpad/codeflow/batt.py.

## Add books from the Library page (roadmap 10, 2026-12-08)
- `ui/panels/import_bar.py`: `books_in(paths)` (READS .pdf .txt .md .html .htm .json, folders rglob, each once),
  `shelves()` (knowledge_base dirs minus wikipedia/_/.), `copy_in(books, shelf)` (same name+size skipped, else
  " (2)"), `ImportBar` (#card on LibraryPanel above the views: shelf combo, Add to the library → QProcess
  `python -u tools/ingest.py` like ThisCopyPanel, busy/percent bar, Stop = taskkill /T + kill; `imported(n)`).
  LibraryPanel accepts drops; Library bar "Books › Add books" → `MainWindow._add_books` (QFileDialog);
  `_books_added` → `knowledge.index.close()` + `ensure_index()` (picks up a waiting .next). Checked end to end in
  a scratch app copy (scratchpad/codeflow/imp.py: dropped .md searchable right after). tests/test_import_bar.py.

## Read the library aloud (roadmap 11, 2026-12-08)
- BookReader(tts=) (LibraryPanel.tts = window's tts): checkable "Read aloud"/"Pause" (book-audio; disabled
  without a voice or for picture books). `_speak_page` (pages.text, hyphen joins, sentence-split → tts.on_token
  each, flush) → `_listen` 400 ms `_reading_tick` (2 quiet ticks after speaking, 15 if it never started) →
  `_next_page` (go_to remembers the page) …; 5 empty pages in a row stop; close_reader stops.
- Fixed on the way: `TextPages.text(i)` returned "" — now line by line from the layout (a paragraph across a
  page break is split there; every word on exactly one page). tests/test_read_aloud.py (3).
- Not yet: hands-free voice mode for the whole app.

## Group rota (roadmap 12, 2026-12-08)
- `core/you/rota.py` (no Qt): `watch(names, start, end, hours, day)` (through midnight, short last shift, order
  rotated by day), `chores(jobs, names, day)`, `Rota(memory/rota.json)` load (defaults: 22:00–06:00, 2 h, off [],
  DEFAULT_CHORES, trips)/save (.saving → replace)/set_off/came_back (keeps 50 finished)/out_now/overdue,
  `Trip.late_minutes/words`, `back_by("16:00")` (tomorrow if past).
- `ui/panels/rota_page.RotaPage(day, me, people, rota)`: Night watch / Chores today / Out and back cards; `group_names`
  = you (name or "You") + cards. You bar "rota" (calendar-days) shown only when People().count() ≥ 2
  (`MainWindow._show_rota_if_group`: on building the bar, PeoplePage.changed, app tool "person"). Status page alerts
  += late trips. style.qss: QTimeEdit styled like the spin boxes (was white, unreadable). tests/test_rota.py (5).

## Search speed, backups, chats folder, eject, notes mind map (owner, 2026-12-09)
- Library search: `obsidian._note_words(path, mtime, title, text)` caches each note's word sets (3,000 notes:
  ~0.5 s per search → 6 ms; filled while listing, `_own_notes()` warmed in InitWorker). `search_everything(q, k,
  on_group)` runs books/notes/wikipedia in a ThreadPoolExecutor, `_ms` timings (count label tooltip).
  WikiSearchWidget: one `_SearchWorker` at a time, `_waiting` = newest query, `group` signal → `_draw_results`
  partial. FTS itself was fine (200k-article stand-in: ≤110 ms; ORDER BY rank no faster). ingest
  `build_library_index(force)` skips when `index.fresh()` (`--library-index` forces).
- `core/you/backup.py`: `_files()` = targets + memory/chats/** ("chats/…" in the zip), `digest` in the manifest;
  close backup skipped if the newest routine one has the same digest, replaces today's; `_prune`: KEEP_DAYS 7
  (newest per day) + KEEP_WEEKS 4 (newest per ISO week) + KEEP_RESETS 5 ("_pre_" names). Restore writes chats/.
- `core/you/tabs.py`: CHATS_DIR memory/chats/<tab id>/<chat id>.json; tabs.json has no "chats". `_load_chat_files`
  (legacy chats in tabs.json kept, folder wins; `_written` = path → `_chat_signature`); save: `_save_chat_files`
  (changed only) → tabs.json → `_remove_old_chat_files` (only files we loaded/wrote; removed custom section →
  folder; switched-off built-ins kept; broken files never touched). TabManager deep-copies DEFAULT_TABS (they were
  shared: chats leaked between managers in one process — test order failure).
- `Stop and eject.bat` (top, CRLF) copies `app/tools/stop_all.ps1` to TEMP, cd TEMP, runs it: pid from
  app/logs/running.pid (main.py writes/removes `RUNNING_FILE`) + python main.py from here → taskkill (polite,
  20 s) → taskkill /F /T anything whose ExecutablePath starts with / CommandLine contains the folder (not itself
  or its parent), twice → Explorer windows on the drive Quit → DriveType 2 → Shell Namespace(17) Eject.
  `app/stop_all.bat` = -NoEject (replaces kill_ollama.bat/.sh). `app/stop_all.sh`: /proc exe/cwd/cmdline, skips
  zombies and itself, TERM then KILL, udisksctl unmount. PowerShell untested here (pwsh download refused);
  ASCII-only (5.1 reads BOM-less as ANSI). tests/test_stop_all.py runs the .sh for real.
- Notes mind map: `library_map.notes_tree(own_notes, vault)` → "Your notes" Node: folders `nf:<rel>`, notes
  `n:<path>` (data links/linked_from = node ids, `note_links` [[X]], [[a/X|y]], [[X#h]]), headings `h:<path>#i`
  (nested by level, H1 = title dropped, code fences skipped, data ask), >MAX_IN_FOLDER 60 → letter groups.
  `build(…, notes=Node)`. MindMap `_draw_links` (dashed text_faint, once per pair, same column bows outward, ≤400).
  _Details: Headings, Links to / Linked from buttons → `jump` → `LibraryMapPanel.show_on_map`. LibraryPanel._read
  "n:"/"h:" → open_book(md) (+ mark_passage(heading)). Icons link, hash added. tests/test_notes_map.py.

## Study a topic (owner, 2026-12-09: "learn c coding, python, physics, mathematics, electronics … university
## material … in its own words … apply those teachings later"; "dont just use wikipedia")
- `core/library/study.py` (no Qt). Sources: `Wiki(name, host, fetch)` for WIKIS wikibooks/wikipedia/wikiversity
  (MediaWiki API: list=search, prop=extracts|info|links explaintext exsectionformat=wiki; SEARCH_BONUS) and
  `Site(start, fetch_text)` (HTML → `_PageText`: skip nav/header/footer/role=navigation/hidden with a [tag, depth]
  stack, `<main>/<article>/role=main` text when ≥60 words, headings → "== h ==", <pre> kept; links from every <a>
  even in menus + URLs in the page's JSON-LD, only `inside()` = same host under `prefix` (a start without "." in its
  last segment is a folder), `_NOT_CHAPTERS` front/back matter, licences, index, glossary…; robots.txt).
  SUGGESTED_SITES by subject word (python docs tutorial, LibreTexts physics/calculus/linear algebra/chemistry, All
  About Circuits) — checked live 2026-12-09; cppreference dropped (403). LibreTexts chapter lists are JS → found via
  the sidebar/JSON-LD links. Both retry 429/503 (Retry-After, else 5/10/20 s; this container's IP got 429 at first).
- `Study(topic, complete, minutes, max_pages, level, sites, suggested, …).run()`: queue in memory/study/state.json
  (pages {key: wiki,title,url,file,links}, topics {pages, queue, skipped, seconds}); `_next` = best item of the
  source read least this run; failing source → `_failed` for the run; in-book items (same Wikibooks book / site)
  skip the on-topic check; short in-book pages (contents) still queue their links; site children +0.6 and
  −0.002·position (book order). `make_note`: `clean_math` ({\displaystyle} → plain, \frac → (a)/(b)),
  `readable_part` (lead + on-topic sections ≤1200 words), NOTE_SYSTEM with LEVELS (university/practical), parts
  IN SHORT/CONCEPTS/THEORY/FORMULAS/EXAMPLE/RULES OF THUMB/WATCH OUT; `backed_up` (coverage ≥0.5; formulas: each
  side squashed must be on the page); python examples → `check_example` (sandbox). Files
  knowledge_base/study/pages/<slug>.md (unique per source: "(host)"), `_link_notes` Related = stems, index
  <topic>.md grouped by book/source, vault copy Prometheus/Study/. `notes_for(question)` → CodeWriter prompt
  "From your study notes"; `sandbox.code_system(config.code_style)` (procedural default; Settings › Model).
  "study" in CROSS_TAB_DOMAINS; knowledge_base/study/ gitignored.
- `ui/panels/study_page.StudyPage` (Library › Study a topic, stack index 2): subjects (`split_topics`), sites box,
  "Reads …" line, N minutes each, level, Start/Stop; `StudyWorker` loops subjects; then `IngestRunner` (moved out of
  ImportBar, shared) `--source study` → `studied` → `MainWindow._studied` → `_reopen_index`. tests/test_study.py (11)
  incl. a stand-in wiki + site; whole window: scratchpad/codeflow/study_run.py. Env "prometheus" now allows the three
  wikis + the suggested sites.

## Less robotic voice, same Piper voices (owner, 2026-12-09: "less robotic … i like the piper voices,
## especially the character voices"; Kokoro tried in the sandbox, dropped)
- `core/voice/polish.py` (numpy): `speech_text` (_UNITS/_SHORT after digits, brackets → commas, emoji out),
  `end_kind`, `polish(x, rate, smooth, ends)` = trim_silence (−45 dB) → soften (rfft shelf −4 dB 5→8.5 kHz,
  rumble <70 Hz, padded) → level (voiced frames to −19 dB, peak 0.89) → fade 8 ms → pause PAUSE_AFTER
  sentence .26 / comma .12 / none .04; `polish_file` in place (False = untouched). `expression(level, inference)`
  = voice json inference × EXPRESSION steady (1,1) | livelier (1.12,1.25), capped 1.0/1.3.
- tts: `_PiperProcess._start(voice, rate, expression)` adds --noise_scale/--noise_w/--sentence_silence .26, key
  includes expression; `_synth` → speech_text(clean_for_speech) → Piper → polish_file(smooth=config.tts_smooth).
  `_should_speak`: after the first piece a sentence end needs ≥2 sentences or ≥140 chars or `not is_speaking()`.
  config `tts_expression` "steady", `tts_smooth` True; Settings › Voice rows. tests/test_voice_polish.py (8);
  test_voice pieces updated.
- Measured (scratchpad/voiceab: grid.py, ab.py; real Piper + en_GB alan / northern_english_male medium from HF
  tag v1.0.0 — main's .json has multi-codepoint phonemes Piper 2023.11 rejects; faster-whisper base.en with
  HF_HUB_DISABLE_XET=1, fed numpy): gaps 0.55–0.72 → 0.32 s, loudness spread 4.2 → 0.2 dB, >7 kHz energy
  halved; noise settings: pitch spread +3–7 %, misheard alan 3.8 → 4.9 (natural) → 6.4 % (lively) → steady default.

## Coding styles + studio vocal chain (owner, 2026-12-09/10)
- `core/code_styles.py` (no Qt): STYLES (procedural default, functional, object_oriented, data_oriented, pythonic,
  defensive, literate, any): rules + an example of the SAME job (average of readings); `instructions(key)` →
  `sandbox.code_system(style)` (CODE_SYSTEM + rules + example); `from_message(text)` (_ASKS; bare "functional"
  doesn't count); `check(code, key)` via ast — must SHOW the style (functions for procedural/functional/defensive,
  asserts for defensive, numpy/pandas for data-oriented, class for OOP, comment ratio for literate) and not break it
  (class in procedural, while/global/.append/+= in functional, range(len) in pythonic, while True/recursion in
  defensive); FIX_NOTE. study.STYLE derived from it. CodeWriter: style_used (message ask > config.code_style),
  style_asked, one rewrite when check() finds slips (keeps the version with fewer), style_problems. CodeCard
  `style=` caption "Style: X (as you asked)". Settings combo lists all. tests/test_code_styles.py (6).
- Real model check (scratchpad/style_run.py, ollama 0.40.21 CPU from conda-forge in scratchpad/ollama_pkg on
  :11500, qwen3:4b-instruct): 14/14 ended in style, 6 rewrites, 11/14 ran first time; before the "must show"
  rules, functional/defensive were the same flat script. Run failures were model slips (NameError typos,
  list[mask]) — the error-fix retry covers those.
- polish.py vocal chain (owner's checklist): `high_pass` 80 Hz (24 dB/oct) → `gate` (−50 dB, ≤15 dB down) →
  soften (−2 dB in studio) → `eq` STUDIO_EQ (300 −2.5, 3500 +2, 10800 −1) → `compress` (−26 dB, 2.5:1, 15/120 ms)
  → `de_ess` (STFT 512/128, 4.5–10 kHz vs whole slice, −8 dB, ≤8 dB cut) → `warmth` (tanh 15 %) → `normalise`
  (−16 LUFS, `loudness` = BS.1770 K-weight + gating; 1 kHz −20 dBFS reads −23) → `limit` (−1 dB, 1.5 ms look,
  50 ms release) → fade → pause. SOUNDS plain|clean|studio (room reverb built, then removed — owner: "not a fan";
  unknown → studio). config `tts_sound` "studio". Whisper ×4 runs: studio ≈ plain clarity (±2 words of 86);
  presence +4–5 dB, ess −3 dB. Piper voices are 22.05 kHz — no "air" band to boost.

## Self-test, hands-free, small things (owner, 2026-12-10: "2 would be great, hands free voice … whatever its
## name is currently set to, do the small things aswell"; "set it to learn anatomy and its learning greys anatomy")
- study self-test: each note write stores `entry["quiz"] = make_quiz(...)` (QUIZ_SYSTEM, Q/A lines from the note).
  `self_test(topic, complete, n)` asks each question ALONE (ALONE_SYSTEM, `_DONT_KNOW`) and WITH `notes_context`
  (search of the study shelf), `graded` = coverage ≥0.6 of the answer's words + every number in it; missed with
  notes → page `weak`, `with_self_test` adds "## Self-test" (kept on rereads), next run re-queues weak pages first
  (`reread`). `TestResult.words()`; topics() has test/weak. StudyPage: after each subject n=5, "Test itself"
  (TestWorker, n=8). Ollama tool calling (owner's "1") NOT built — app_tools is still fixed patterns.
- Media filter: `is_media(title, text, topic)` (title "(TV series)"/"(film)"/… or lead "is an … television
  series/film/album…"), unless the topic names a media word; applied to search snippets, queued titles and the
  read page. `Study._forget_media` removes notes already made from such pages at run start.
- `core/voice/wake.py`: `addressed(text, name)` → command | "" (name only) | None — name in the first 4 words after
  hey/ok…, or last in a question; difflib CLOSE 0.75, two heard words may join ("Prome theus"). `is_stop`,
  `echo_of` (≥70 % of heard words in what it's saying). `config.wake_listen` (Settings › Voice, label uses the
  current assistant name). MainWindow `_wake_tick` (from `_voice_tick` outside voice mode; strict while speaking)
  → `_HeardBridge.wake` → `_on_wake_heard`: within `_wake_until` (10 s after "Yes?") send; echo of `_reply_text`
  ignored; addressed while busy → stop voice (stop command ends there) then send. tests/test_wake.py.
- `core/library/copies.py`: same size → SHA-256; keep the first (A–Z) inside app/knowledge_base, else outside;
  inventory "Duplicate copies — can be deleted" (OPTIONAL, `Job.confirm` → ThisCopyPanel confirm_danger).
- Journal pins: FlatMap `journal` [(lat, lon, label)] `_draw_journal` (z≥9); MapWidget.refresh_overlays fills it;
  LocationInfoPanel "From your journal" (≤3 entries within 1 km).
- Obsidian: `journal_notes()` → Prometheus/Journal/YYYY-MM-DD.md; a day note changed in the vault since we wrote it
  is skipped and its old text kept in state["written"] (`kept`) so it stays skipped and isn't removed.

## Mind map: drag cards + Trash (owner, 2026-12-10: "easy to drag things and a dedicated trash section")
- `ui/panels/library_map`: `_Card` press → move > DRAG_START 6 px → `MindMap.drag_started/drag_to/drag_ended` (the
  card + its shown descendants move; `_lines` (item, parent, child) re-pathed by `_curve`, note links redrawn).
  Layout = `card.base` (layout place, from the parent's base) + cumulative `offsets[node id]` (ancestors + own) →
  memory/library_map_layout.json; toolbar "move" = `reset_layout`. Drop handling deferred (QTimer 0) — the map is
  rebuilt, which deletes the dragged card. screenPos is a QPoint in PySide6.
- Trash: `trashZone` QPushButton child of the view, bottom-right (`_place_trash` on resize), `hot` property while
  over it (raised + danger border/icon); click → `_Details.show_trash` (Restore undo-2, Empty → confirm_danger).
  `core/library/trash.py`: `Trash.put(node, vault)` — books/f: folders listed (hidden), n:/nf: notes moved to
  <vault>/.trash; `can_trash` reasons; `restore` (`_free` → "(2)"); `empty` deletes book files + _images pages +
  only what it moved; emptied books stay in `gone` (hidden) until `ingest --tidy` (`_tidy_index` +
  build_library_index), then `tidied(counts)`. `hidden_books()` (mtime-cached) / `drop_hidden` used by rag
  (_vector_search, _keyword_search, search_library, on_page, chunks_in_domain), figures.find_pictures, and
  `MainWindow._library_tree` counts. Window `_trash_changed` → `obsidian.relist_notes()`; books deleted →
  IngestRunner(["--tidy"]) → `_reopen_index`. tests/test_library_trash.py (10, incl. a real mouse drag).

## Study: a folder per subject (owner, 2026-12-10: "study separated into sections by topic … a temporary bat")
- `study.topic_dir(shelf, topic)` = study/<slug(topic)>/; `index_name` "<Topic> (index).md" (a page can share the
  subject's name). New notes go in the running subject's folder; a page another subject read stays where it is
  (`home_topics` = first subject listing it). `_study_notes` rglob, skips "(index)". `_vault_copy` mirrors the
  shelf layout into <vault>/Prometheus/Study/. `subject_of_notes()` {source_key: subject} → `library_map.build(…,
  study_subjects)` → `f:study/<subject>` branches (index first). StudyPage "Open the notes" → the subject folder.
- `study.organise(shelf, state, vault, say)`: pages/*.md → subject folders (state paths follow), <Topic>.md →
  index, empty pages/ removed, vault Study/pages copies deleted only if byte-identical. The one-time
  "Move study notes.bat" + tools/organise_study.py were removed after the owner ran it (2026-12-10); organise()
  now runs by itself at each Study.run start. Checked on a scratch library: re-indexed under the new paths.
- Purge (owner: "if the model learned incorrect information"): `study.forget(topic|None, shelf, state, vault)` →
  {deleted, kept}: notes only that subject lists are deleted (+ `_vault_twin`), shared ones keep the subjects still
  listing them and move (organise), index + record + empty folders go, `_drop_links` strips [[dead]] from indexes/
  Related. `forget_missing()` (Study.run start; window `_trash_changed` when books were deleted) drops records of
  notes deleted elsewhere. StudyPage: bin per row + "Forget everything studied" (≥2 subjects), confirm_danger,
  refused while a run/test/index is busy → `forgotten(n)` → window `_trash_changed(True)` (ingest --tidy).

## The AI using the app's tools itself + high-risk check (owner, 2026-12-10: "finish item 1, 2 … for high risk")
- `core/ai/tool_calls.py`: READ/WRITE/PYTHON specs (Ollama function tools), `GUIDE` (in the system prompt when
  tools are offered: never state times/distances/surroundings without a tool, each part of a question its tool,
  save only when asked, don't name the tool), `run(name, args, ctx, allow_write, allow_python)` → `Outcome(text,
  write: ToolResult|None, label, name, args)` reusing app_tools (`_set_on_card`, log_entry, save_spot, map_lookup…);
  distance/water results carry `_daylight` (a small model said "before dark" unchecked). `tools_note(record)` in
  `ContextManager.messages_for` like code_note.
- `LLMEngine.stream(…, tools, run_tools, max_rounds 3)`: rounds loop; tool_calls collected from chunks →
  assistant+tool messages → ask again; last round has no tools; 400 "…tool…" → `_no_tools` model, retry without.
  With tools offered, a reply starting `_ANNOUNCE` ("I'll / Let me…") is held until its first sentence ends and more
  follows; dropped if a call comes. Stats summed over rounds.
- `ui/workers.ToolRunner(context, allow_write, allow_python)`: `run_from_thread` → each call on the UI thread via a
  BlockingQueuedConnection signal (run_python on the worker), `used(outcome)`, `outcomes`. Window `_tools_for`
  (config.ai_tools, not emergency/crisis/low power/thrashing/sandbox answer) → LLMWorker(tools, runner);
  `_tool_used` → show_researching(label) + trace.tools; `_tools_finished` → history "tools", "Used: …" note,
  ActionRow per write. Settings › Model checkbox. Real model (qwen3:4b-instruct, CPU): +~1,450 prompt tokens,
  prefix-cached after the first. tests/test_tool_calls.py (8); window: scratchpad/toolwin/run.py.
- `core/answers/verify.py`: `high_risk(tab, intent, question)` (RISK_TABS/INTENTS/WORDS), `claims` (number, safety
  word, or a number word + unit), `numbers` (Fraction; ½ 1/2 0.5 "half"; 2,000 one number), `supported` (numbers ⊆
  one passage + coverage ≥0.5), `confirm` (one librarian call, "n YES/NO"), `check` → Check(unsupported,
  no_sources, confirmed_by_model).note(). `PreparedAnswer.passages` (knowledge path on_subject texts). Window:
  `_answer_check` set in _answer_prepared → `_check_answer` after done (thread; librarian or speaker, none on low
  power) → `_CheckBridge` → `_answer_checked` → history "unchecked" + `ui/chat/check_note.CheckNote` (#checkNote
  warning bar), re-shown by ChatView `_place_sources`; trace.unchecked. tests/test_verify.py (7).

## Voices, identity, study subjects, Coding section (owner, 2026-12-10)
- `core/voice/personas.py` PERSONAS (cave johnson, chamber, clove, data, glados, jarvis, pda, prime → "Optimus Prime",
  scorch → Titanfall 2 Titan, tejo; owner's voice notes) + STEP_BACK; `built_in(voice)`. Config.use_voice falls back
  to it when no stored profile; load() once (`personas_applied` absent) moves stored profiles of those voices to
  `voice_profiles_before`. Settings: built-in shown on swap, "Use this voice's own personality". Persona now in
  every section (`_tab_system` "How you come across … facts exact") and leads the companion (`{style}` slot:
  "Talk in character: …" else the plain style).
- Characters separate from voices (owner): Settings `_character` combo (own / each PERSONAS key / custom) →
  `_pick_character` fills name+persona (stored per voice as before), `_show_character` via `personas.character(text)`;
  a voice with no profile and no character starts as itself (plain). STEP_BACK forbids invented readings/odds/places;
  PDA rewritten (owner: "rewrite the pda personality"): no sensors, levels in words, explicit never-list
  (reading, percentage, distance, time limit, amount), "Insufficient data.", never recites these rules. A/B with
  qwen3:4b-instruct (scratchpad/pda/ab.py, 6 questions × 2 seeds): made-up figures 8/12 → 1/12; a shorter
  version without the explicit list did worse (5/12).
- THEO described the owner's town/work as its own: about_line now "About the person you're talking to — them, not
  you…"; COMPANION identity = AI companion, remembers chats, reads library/notes, only says about itself what's
  written. Real model: OLD 3/3 claimed them, NEW 0/3. Stock endings: prompt rule + `llm_bounds.drop_stock_ending`
  in `_on_response_done` (shown + saved). Prompt-size test caps raised (1850 / 2250).
- polish `year_words`/`years` (context: in/since/born…, decades, ranges, months, AD/BC; amounts left).
  tts `refresh_devices()` (sd._terminate/_initialize) + retry in play_with_sounddevice; Settings › Voice refresh +
  Test (SettingsPage.tts = window tts).
- study: `field_of` (FIELDS regex, brackets decide: "Python (genus)" Biology), `topic_dir` = shelf/<field>/<slug>;
  organise generalised (index found anywhere, vault twins of moved files removed if identical, `_remove_empty`),
  run at Study.run start with `consolidate` (`same_subject` = equal word sets minus `_FILLER`, plural s; `merge`).
  `meanings(topic, wiki)` (one try, no wait; disambiguation page → entries minus `_SKIP_MEANINGS` sections/
  `_NOT_STUDY` abouts; real article → only with a clashing `_ASK_SECTIONS` computing meaning of another field) →
  StudyPage `MeaningWorker` + `ChooseMeaning`; `existing_subject` carries on. Known pages: `_page_names` (title/url/
  key, `_norm_title`) checked before fetching and after (redirects) → listed, `Progress.known`. `write_index`
  module-level. Mind map: field → subject → notes. tests/test_study.py TestMeanings/TestSubjects.
- "study" was in TAB_DOMAINS but in no DOMAIN_PARTITIONS tier → never searched on knowledge tabs. Now tier2
  everywhere, tier1 (last) in electronics/chemistry, tier1 first in coding; SOURCE_TIERS study 74 ("Study notes").
  Coding section: Tab id "coding" (code-xml), TAB_DOMAINS/partition (study, coding, programming, software), prompt
  + `code_styles.get(config.code_style).line()`. Study forget → `ingest --source study` (moved shared notes).

## About you from a file, scanned books (owner, 2026-12-10)
- `core/you/about_file.py`: `proposals(text, complete)` (frontmatter props via _KEYS → fields; "Key: value" lines;
  rest → ABOUT_SYSTEM through `notice.parse` (grounded), list values split) → [Proposal(field, value, how)],
  `apply(memory, chosen)` (lists add once), `find_in_vault` (_ABOUT_NAMES, not Prometheus/ or dot dirs). Settings ›
  You: "Fill in from a file…" + vault buttons → `FileReader` QThread (librarian, or speaker if one model) →
  `ChooseFacts` ticks → apply → `_refresh_user_fields`. SettingsPage.llm set by the window. tests/test_about_file.py.
- `core/library/ocr.py` (rapidocr_onnxruntime, in requirements + WHAT_FOR): `read_pdf(path, progress, dpi 200)` (a
  page's own text if ≥20 words, else its picture read; `_in_reading_order`), `available()`. ingest: `_NoText` on a
  PDF → `_read_scanned` → chunk_pages (+ page images if eligible), processed "ocr": True, paged; else recorded
  (message says to install). `--ocr` → `retry_scanned()` drops "no text" entries first. Inventory "Scanned books" →
  Job "Read them" (`ingest --ocr`) when available. Measured 1.4 s/page here. tests/test_ocr.py (skips without it).

## Gaps, bench, apps, thinking guide (owner, 2026-12-10: "do 1, and 2", "a template … prompt as many ai's",
## "run apps prometheus creates … in a sidebar on the right", "big error here" (snake script), tts needs a restart)
- `core/library/gaps.py`: `Gaps(memory/gaps.json)` add(question, section, why nothing|no steps|missing|unchecked,
  topic) → `topic_for` (lead words off, ≤7 words) + same subject (study.same_subject / equal subject words) counts
  up; due() = open, not tried today; finished(topic, answered, notes) (MAX_TRIES 3 days → "not online");
  `fill(complete, extract, …)` = Study(topic, 3 min, 4 pages) → `notes_of` → `answered_by` (relevant + librarian
  extract over the new notes = the question re-asked); stopped() → not a try. PreparedAnswer `gap`/`gap_topic`
  (knowledge: subject words + no on_subject → nothing; steps_block all "mention" → no steps; companion: missing).
  Window: `_answer_gap` → `_record_gap` in _on_response_done; `_answer_checked` unchecked → gap; `_gap_tick` (update
  timer 15 min + 5 min after start: config.fill_gaps, ai ready, idle 3 min, battery normal, not low power) →
  `ui/panels/gap_filler.GapFiller` (GapWorker: updater.online(wikipedia) → fill; IngestRunner --source study) →
  `_gaps_filled`; `_on_send` stops it. Library bar "Study a topic (n gaps)"; StudyPage gaps card (Fill now,
  switch, ×). Real run (live Wikipedia, qwen3:4b-instruct CPU): "make charcoal from wood" answered by its new notes.
- Bench: `tools/bench_cases.py` CASES 102 questions (21 quick; DONT_KNOW cases); `check(…, confirm)` runs
  verify.check on high-risk replies ("not in its sources"); `save_results` logs/bench_*.json; `last_results` /
  `compare` / `comparison_lines` (same questions: passed now/then, pass now, fail now, speed, setup changes);
  `--section`. Inventory Check: quick + all (OPTIONAL) with the last json's pass count.
- `core/ai/reply_format.py`: `fence_code` (runs of ≥2 code lines outside ``` → ```python; "# comment" only inside a
  run), `demote_headings` (# → **bold** outside code), `for_display` (ChatView bubble `_raw` + `_shown`; get_text =
  raw), `ends_in_code`/`last_code_lines` → `continue_note` code branch, `writes_code` → PreparedAnswer intent "code"
  (llm CODE_TOKENS 1600 / 900 low, temperature 0.2).
- TTS: `TTSEngine.refresh()` (enabled, voice, Piper found since) + `_ensure_running`; `_after_settings` calls it.
  Settings' voice switch only changed config before — the engine read it once at start.
- `core/apps.py`: APP_SYSTEM toolkit (start(app)/on_event(app, name, values); label/input/number/button/list/
  table/text/screen, set/get/message, app.tick, app.data) + rules (state on app attributes, data plain, draw at
  end of start, tick for moving games). `check_code` (AST: APP_ALLOWED imports, FORBIDDEN_CALLS, dunders, app._x,
  PROTECTED_WORDS strings, open() plain names, start required, nothing at top level). `test_run` (runner "test":
  start, empty screen = error, every button, keys, 30 ticks, selects; 12 s). `review` (REVIEW_SYSTEM, librarian =
  other model, SAFE/UNSAFE). `make()` up to 3 tries with the reason fed back. Store memory/custom_tools/<slug>/
  (tool.py, meta.json {title, how, created, installed, asked}, data.json); KEEP_UNINSTALLED 20. `AppProcess`
  (sandbox.command + limits + job; JSON lines both ways; watchdog EVENT_TIMEOUT 6 s; runner/code.py removed after).
  sandbox: `runner_source(allowed, tail, write_any)` (RUNNER head + CODE_TAIL or APP_TAIL), tool.py/meta.json
  protected. `ui/panels/app_panel.AppPanel` (widgets from {"ui"}, {"set"} updates, _Screen keys, Restart/Code/
  Install as tool/close; crash → its own error bar) + `AppWriter` QThread. Window: splitter [pages | app_panel |
  sidebar], shown on Chat only; `_wants_app` before the sandbox; `_run_app_path` → `_app_made` (history "app"
  {slug, title}; "make it faster" → change via `_last_app` + `about_last`). Tools bar `set_group("mine", "Your
  tools")`, `PageBar.only`, ToolsPage "app:<slug>". Real model (qwen3:4b-instruct, CPU): snake first try, 241 s,
  reviewed safe — but no tick and tuples in app.data → the rules above + empty-screen test were added after.
- Thinking guide: `docs/thinking_guide/TEMPLATE.md` (prompt for any AI; fixed 12 headings, In short + 4-8 rules
  ≤25 words), answers/claude.md, `tools/merge_guides.py` (read_answer fuzzy headings, similar = mean of Jaccard and
  overlap/min on 5-letter meaning words, SAME 0.34, groups one rule per answer, keep ≥ half of answers (all when ≤2),
  central wording, ≤8) → knowledge_base/reasoning/how_to_think.md (counts in <!-- -->). `core/answers/methods.py`
  SHAPES → heading; `method_note` (In short + 4 rules) → knowledge path decision_addendum via `pipeline._with_method`
  (not medical; trace.method) and companion Step 4h. Never emergency/crisis.
  Owner's 5 answers (docs/thinking_guide/AI_GUIDANCE.txt → `--from` → answers/{gemini,grok,chatgpt,deepseek,claude}.md;
  my first draft moved to drafts/ so Claude isn't counted twice). `read_answer` takes plain headings / unnumbered rules
  / "HeadingIn short:" glued; `split_answers` (Name\n{…}); `_SAME_WORD` synonym groups; keep ≥ need, fill to MIN_RULES
  4 by (agreed, centrality), DUPLICATE 0.3 → 48 rules.
  A/B (scratchpad/guide_ab/ab.py, qwen3:4b-instruct, 8 Qs × 2 seeds): checks 19 → 21 (22 real) of 24; water
  "13 days"/rice "100 days" → 4.4/25; words 39 → 74.
- First real bench runs (navigation ×3, qwen3:4b-instruct): "how can I tell if a storm is coming" counted as a
  picture request ("how can I tell") and the reply echoed "PICTURE: your library has no picture…". `PICTURE_REQUEST`
  "tell" now only "tell … apart / the difference / which|what|if <plant, mushroom…>"; picture notes are plain
  sentences (no "PICTURE:" label); bench NEVER += "picture:". Third run: 7/7, compare "+1, pass now: storm".
- Apps from real-model tries: test mode fails on no widgets, an empty screen, `app.set` of an id never made
  (`_unknown`), and (`moving` = `_MOVING` in the ask) no app.tick — via a {"summary"} line; rules: state on app,
  plain data, ASCII screens, no global, table + picked row for records.
- Harder real tries (2026-12-11, minesweeper + medical supplies tracker): minesweeper passed v1 checks but had a
  hidden cursor, mines overwritten by counts, sets in app.data, unreachable R; supplies never refreshed its table,
  removed row 0 whatever was picked, stored date objects, and hit `_strptime` refused by the sandbox (datetime.strptime
  imports it via the code's __import__ — RUNNER ALLOWED now adds internal helpers; static check still refuses them
  by name). Test mode now: arrow keys must change a screen (no tick), every letter/digit key pressed, `_typed`
  inputs (dates "2027-01-15", numbers "3"), `_press` (data changed → a table/list must change; else screen/message),
  `_keeps` after each press (names the key: "app.data['revealed'] is a set"), remove-picked check (2 rows via
  add-like buttons, pick row 1, remove-like button must keep row 0). `_KeyName`: a key's event name == "key" and
  == the key ("space"). make() tries 4. `with_lines` quotes the app's failing lines in the fix request (a coder
  model got "line 65" 4× and repeated the bug); FIX_NOTE "change only the lines that are wrong". Add-like button
  + table: pressing it with filled boxes must add a row (a coder tracker's Add opened a box read on an event that
  never fires). `config.app_model` ("" = speaker; Settings › Model › Writes apps; `_configured_models` pulls it);
  AppWriter checker never = writer. Results (CPU, 4 tries): neither qwen3:4b-instruct nor qwen2.5-coder:7b got
  minesweeper or the supplies tracker through all checks; coder passed supplies once under the older checks (it
  was unusable — the new checks refuse it).
- Owner: "minesweeper is a very basic game" + "do the stage method" + "focus … controls are focused on that till
  focus is lost" + "if it cant work on the right bar it definitely wont work … in the tools sections".
  `app.board(id, w, h)` (runner `_cursors`; arrows move it and don't reach on_event; click {key "click", x, y} moves
  it; other keys get values x/y; flush sends {"cursor": {id: [x, y]}}; panel `_Screen(board=True)` extraSelections
  accent_fill cell + mousePress → clicked) + `app.neighbours(x, y)` + `app.cursor()`. Test: board → arrow check
  passes; some key must change the board. Prompt: Lights-out example; board only when the player picks cells, arrows
  doing something else (2048, steering) → app.screen. Staged: `plan` (PLAN_SYSTEM ≤6 lines core first), asks >
  BIG_ASK 22 words, `_build` per step (core `tries` 4, each feature `feature_tries` 2, STAGE_NOTE/ADD_NOTE), failed
  feature → `Made.missing` (last working code kept), moving check at the last stage; `_app_made` says "Not done yet".
  Panel: buttons NoFocus, panel ClickFocus + keyPressEvent → the app, click → screen focus; `_mark_failed` (error or
  ended) disables Install. `hardware.Inputs` (keyboard/mouse/touch/gamepad, `parse_linux_inputs`, Windows
  GetSystemMetrics/GetKeyboardType/XInput) in `Hardware.inputs` + summary; `apps.controls_line` (touch-only →
  buttons) via `app_system(inputs)`.
- Then: `TOOLKIT` names can't be assigned (a 4B model kept its grid as app.board); runner "test-loose" for stages
  (crash/safety/saving only), strict + "Finishing it" fix rounds on the finished app; SKELETONS board/screen/form
  (`skeleton_for(asked)`, SKELETON_NOTE) for the core and one-go builds — minesweeper then built with every stage
  passing first try (24 min CPU) but wrong logic → board-shape check (`_shape`: exactly H rows of W) and
  `logic_review` (LOGIC_SYSTEM + toolkit facts, BUG lines → fix rounds, kept only if tests pass; `logic_rounds` 2).
  Real reviewer found the mine-count / status bugs in 48 s, missed the neighbour count. Last minesweeper run with the
  review stopped before finishing (owner: "send it, it'll be faster on my machine").

## Owner's tries, 2026-12-11 (snake with no apples, a complaint answered from the library, minesweeper
## opened finished, last board row cut off, closed app bar couldn't be reopened, waypoints)
- apps.make: every new app → `plan()` (PLAN_SYSTEM now says "include what anyone would expect… a snake game:
  food…"; a reply with ``` / "def " = no plan); short asks one go + "It must do ALL of these:" list, `made.plan`;
  a change → `made.plan = [asked]` (logic review reads the fix against the complaint). `made.attempts` counts
  ", try " steps.
- `wants_change`: ≤25 words + _CHANGE, or ≤40 words + `_COMPLAINT` (there's no / doesn't / can't / missing /
  should …) naming the app (`_names_last`: a title word or _APP_NOUNS) or "it" in ≤12 words.
- Test mode (strict, right after start): `_done_words` (you win / game over / well done … in what's shown) →
  error; a board (no tick) where space/enter/click at the centre, (0,0), the far corner changes nothing → "the
  board starts finished" (`_acted` then skips the later "no key changes anything" check).
- `_Screen._fit()` measures with the style sheet's font (ensurePolished, QFontMetricsF, contents margins +
  document margins), again on FontChange/StyleChange. Install as tool on its own row.
- `ui/chat/app_row.AppRow` "Open <title>" under app replies (ChatView `_place_sources` + `add_app_row`,
  `app_clicked`) → `MainWindow._open_app_slug`.
- Waypoints: `Waypoints.move/edit/get`; FlatMap `waypoints` 4-tuples (id), `_waypoint_at` (flag ±px),
  `waypoint_clicked` / `waypoint_moved` (drag only the `picked_waypoint`; an unpicked flag pans), picked ring;
  LocationInfoPanel `waypoint_picked` (from `_show_waypoint`), `show_waypoint(id)`, `EditWaypointDialog` (name +
  note), note in the waypoint row. tests/test_waypoints.py TestPickEditDelete, test_apps TestFromTheOwnersTries.

- Themes (owner, same day: "more ui themes think 80s scifi", "crt … very orange, tone it down"; synthwave then lost its violet — "not a fan of the purple" — now near-black #09090d, pink + orange + cyan): THEMES/BRANCHES/
  THEME_INFO += synthwave, neon_city, mainframe, ships_console (dark, MONO, retro scan lines), cassette (light,
  MONO). CRT now paler amber (text #f0cb8a, fill #e9bd72) on a near-neutral tube. Screens: scratchpad/themes/
  shoot.py (MainWindow from a scratch app copy, theme.apply per name).
- Owner: "remove teletype … scanlines work for all, and be on by default": `scanlines()` = state.scanlines (no
  "retro" flag any more), config default True, Settings checkbox always enabled ("Scan lines (like an old
  screen)"); CrtOverlay LINE/CORNER_ALPHA_LIGHT 26/60 on light bases. `resolve` maps REPLACED; Settings combo too.

## One frame for every page (owner, 2026-12-11: "each page seems to have different style rules for order of
## things, and functions, can we get more congruency between tabs"; "the right bar can be different")
- `ui/page_frame.py`: rules in its docstring; MARGINS (32,24,32,24), SPACING 12, READ_WIDTH 760; `PageHeader(title,
  icon, intro)` (heading + intro line; right side: `side` status label → `search()` → `action(…, primary)` main
  last), `set_title/set_icon/set_intro/set_side`; `body_layout(widget, margins)`; `page(title, icon, intro, scroll,
  width)`. icons.heading rows now carry `icon_label`.
- Used by: tools_page `_page` (+ INTROS per tool, calculator header across both columns), SettingsPage.add_section
  (INTROS per section + "Changes are kept…"; Reset's note became its intro), Status (clock = header.side), Journal
  (search in header), People (search + Add person in header), Rota, Review, Study, Situation check / Skills (count
  = side), Personal documents (Remove selected + Add files in header, Remove all at the bottom, help moved up),
  LibraryPanel (HEADS per view, hidden while a book is open), MapWidget compact (header above the toolbar).
  Toolbars/search under the header use the same 32 px sides. Map's left-bar view group lost its "View" heading.
  Right-hand panels deliberately differ per page. Coding section moved right under Companion (DEFAULT_TABS order).
  tests/test_page_frame.py (3). Before/after sheets: scratchpad/pages/sheet_*.png / after_*.png.

- Wireframe icons (owner, 2026-12-11: "different designs for the icons … other than light and dark high and low
  contrast have a wireframe design"): `theme.icon_style()` plain (PLAIN_ICONS dark/light/contrast_*) | wire (light
  base) | wire_glow; `icons.wireframe(svg, width)` (stroke 1.25, square caps, miter joins, rx/ry dropped, circles →
  8/12-sided polygons); `pixmap` key includes the style, wire_glow draws GLOW_WIDTH 3.4 at 0.22 under the thin line.
  tests/test_theme.py TestWireframeIcons (3). Sheet: scratchpad/icons/icons_sheet.png.

- App icon per theme (owner: "i also meant the app icon itself", then "make the hand solid of the main colour and
  the flame an outline"): `ui/app_icon.py` — `parts(edge)` masks from assets/icon.png by colour (flame amber, hand
  cream; creases are holes), flame edge, frame; `wire_image` (hand solid accent_fill, flame outline text, frame
  line_strong, glow on wire_glow); `pixmap(size)` edge = LINE_PX·source/px so small sizes keep visible lines;
  `icon()` 16–256. Window: header `_logo` + app/window icon redrawn on theme.state.changed. The .exe resource
  icon is unchanged.

## Phone and Hub — the laptop side (owner's spec 2026-12-11 "Headless Prometheus (Hub & Spoke)"; then "both
## open, answers on both, walkie-talkie as an extra page on the chat tab"; "focus on just the laptop side")
- `core/hub/` (no Qt): `brain.Brain` (route → app_tools → Training Path → prepare_knowledge → llm.stream, as
  tools/bench.py; `headless()` builds its own parts; `_chat`: the open chat in place, any other chat a copy put back
  with `_put_back` — the laptop's screen never moves; `call`/`idle`/`watch` hooks set by the window; one answer at a
  time, waits ≤300 s for the window), `server` (FastAPI: /ping, /status, /chat NDJSON stream start/note/token/done/
  error, /message, /messages?after; Bearer token via hmac.compare_digest → 401 "Auth failed. Check the token in
  Settings."; `HubState` seen/check_gone PHONE_GONE_AFTER 20 s; `HubServer` uvicorn on a thread, ImportError → plain
  error), `store` (Walkie memory/walkie.json, HubLog memory/hub_logs.json, ≤2000 each, .saving → replace), `client`
  (stdlib, no proxy, HubError offline/auth/ai_off — for the APK later + tests), `net.local_addresses` (UDP connect, no
  packets), `headless` (`main.py --headless [--host --port --no-ai --token]`, console lines → walkie, saves config only
  when it made the token).
- Config hub_on/hub_port 8080/hub_token/hub_ai; remote_host/port/token (unused until the APK). requirements +
  WHAT_FOR fastapi, uvicorn.
- Window: `ui/hub_link.HubHost` (_OnUiThread BlockingQueuedConnection `call`, `_Watch` signals asked/tokened/noted/
  finished); `_apply_hub` (on settings change), `_hub_busy` blocks `_on_send`, header `_hub_badge` (radio icon lit
  when connected, words neutral), `_hub_asked` live in the open chat else status line, `_hub_answered` refreshes the
  chats list. Chat page = `_chat_stack` [chat pane, `ui/chat/walkie_view.WalkieView`]; NavPanel `_walkie` rail item
  pinned at the bottom (`show_walkie`, `set_walkie_dot`, `walkie_requested`). Settings › Phone and Hub
  (`_build_hub_tab`, `hub_status` set by `_tell_settings_hub`). tests/test_hub.py (10: real server on a spare port,
  stand-in speaker through the real pipeline); whole window: scratchpad/hubwin/run.py; headless run as a subprocess.
- Walkie-talkie as a terminal (owner: "dont say walkie talkie at the top", "like a terminal … [user_name]>",
  "a spinning / - \\ | when someone is typing", then their spinner code — "do the loop one or even an option"):
  WalkieView = QPlainTextEdit log of `line_for` lines + day lines, no header; `[name]>` prompt + borderless box in
  #composer; `typing` signal ≤1/s → HubHost.i_am_typing (state.hub_typing_at/hub_name → /messages "typing");
  POST /typing → state.on_typing → HubHost.typing → `they_are_typing` (TYPING_FOR 4 s; stops when their message
  arrives). `core/hub/spinners.py` (one-row ports: loop default, classic, bounce, scan, wave, slide; STEP_MS 83),
  config `walkie_spinner`, Settings › Phone and Hub combo. Walkie items carry "name"; client.send(text, name),
  client.typing(name). Window `_walkie_name()` = first name lower-cased, else "hub". GIFs: scratchpad/hubwin.
- Typewriter (owner: "as if its typing it out infront of you"): `show_messages(items, animate)` — theirs with
  animate (window: only while the page is on screen) → `_pending` (prefix, body), `_type_tick` every CHAR_MS 28,
  `_step` letters so ≤ TYPE_MAX_MS 2500; anything else calls `finish_typing()` first (order kept).

## Conventions (owner's standing preferences)
- Colour never on text — use left bars, borders, small bar widgets. No pills/badges.
- Selected / checked / chosen = `@raised` fill + amber icon (owner's option 4 of 4, 2026-12-03), never
  a coloured left bar. `icons.put` gives checkable buttons an amber QIcon On state (`_on_tone`);
  situation-check chosen answers re-put with "accent". Bars stay for notes/alerts. A test scans
  style.qss for accent/danger borders on :selected/:checked/chosen.
- Dark dialog backdrops; plain, short wording in the UI.
- Readable step-by-step comments ("Step 1: …").
- Keep README current with every change.
- PHONE PAUSED (owner, 2026-12-03: "forget the phone side, this app will not be suitable for phone any time
  soon"): design and test desktop only; don't build phone branches or phone mockups. Existing PHONE_LAYOUT code
  stays as it is (not removed). The notes below are kept for when it comes back.
- The phone is its own small app now (owner, 2026-12-11 "Hub & Spoke"): `app/phone/` (QML) talks to the
  Hub over WiFi — the desktop app is NOT packaged for Android any more. The old `PHONE_LAYOUT` code stays
  untouched. Build: `app/packaging/android/` (see "The phone app" below) — never `pyside6-android-deploy`.
- Deliver as a commit plus a zip of changed files; the owner pushes.

## Owner's local layout (Windows, listed 2026-11-05)
```
<parent>/
├── prometheus/            the repo (main.py, core/, ui/, knowledge_base/, voices/Data, voices/Vasco, memory/, map/ empty)
└── prometheus_setup/      NEXT TO the repo, not inside: wiki dumps, a duplicate knowledge_base/ copy,
                           piper-master (Piper SOURCE, not a program), piper-voice-models-main
```
- Use `core/app/paths.setup_dir()` for prometheus_setup: the first NON-EMPTY of app/, beside app/, beside
  the prometheus folder (owner, 2026-12-10: the Wikipedia dump now sits in prometheus_setup beside the
  prometheus folder); `find_setup_file(name)` (finished file first, then a .part) — ingest's
  download_wikipedia uses it, so a moved dump is never downloaded again. Never assume one.
- TTS: `VoiceManager.find_piper()` searches PROMETHEUS_PIPER → PATH → project/piper → setup_dir().
  Playback: `winsound` on Windows (polled so stop works), aplay/paplay/afplay elsewhere;
  `stop()` bumps a generation counter and terminates only our own player process.

## UI (redesigned 2026-11-09)
- `ui/theme.py` + the `ui/style.qss` template are the single source of look (see "UI redesign to the
  owner's guidelines" above): navy dark theme from the icon plus a light one, neutral text, amber only in
  bars/borders/fills.
  `QLabel { background: transparent }`. Small square buttons need `padding: 0`.
- Layout: header (☰ `_chats_btn` → `_toggle_chats`, logo, name, day; Situation check, Skills, Map,
  Info, Settings, More ▾) / splitter: `NavPanel` | `_chat_pane` (ChatView + InputBar) | Sidebar.
  NavPanel = layout "B" (owner, 2026-12-03, after 4 mockups): `#navRail` (56 px desktop icon-only
  QToolButtons `_RailItem` #railItem, tooltip = name; phone 88 px, names under icons, 56 high) —
  railQuick on top, chat sections (not NOT_CHATS) + railAdd, Library/Review pinned at the bottom
  (`set_label("review", "Review (4)")` → `dot`); `column` = section icon + name + `blurb(tab)`
  (SECTION_BLURBS / custom "focused on: …") + ChatsPanel (New chat + search toggle `_find_btn`).
  `show_section` hides the column for NOT_CHATS (desktop nav shrinks to the rail). Phone: picking a
  chat section keeps the menu open on its chats (`_on_tab_selected`). Custom sections: menu Change
  icon… (`ui/chat/icon_picker` IconGrid/ChangeIconDialog, 50 Lucide CHOICES; NewTabDialog uses the
  grid too) → `TabManager.set_custom_icon`, Rename… → `rename_custom_tab`, Delete section. Wiki/Review widgets are
  inserted at splitter index 1 and hide `_chat_pane`. `self.tab_bar` IS the NavPanel (same API as the
  old TabBar: set_active/set_label/refresh/_buttons; ui/tab_bar.py deleted).
- Phone: ☰ swaps the whole screen to the menu; picking a section/chat closes it. Day label hidden.
- Chat: centred column (max 820), user = `#bubble_user` rounded fill right-aligned, `fit_width()` so
  short messages aren't clipped; assistant = plain text. Composer `#composer` (rounded box, mic + send).
- Companion tab is first and the default. No first-launch popup: empty tabs show `ui/chat/welcome.py`
  (intro + suggestions); only Survival offers the situation check, until `user.assessment_done`.
- Sidebar starts hidden until memory has something (`_has_situation_data`).
- Ollama: `OllamaCheckWorker` (QThread) — never check on the UI thread; retries every 10 s;
  `is_available()` falls back from localhost to 127.0.0.1.

## Two models (2026-11-09) — core/ai/librarian.py
- `config.speaker_model` (qwen3:1.7b; `model_for_tab` → it, every tab) talks; `config.librarian_model`
  (LFM2.5) only extracts; `two_models` toggle. `_thinking_off(model)` sends `think: false` only to
  qwen3/deepseek-r1/qwq/magistral (Ollama rejects it for others); `strip_thinking` + stream filter.
- Knowledge tabs: `Librarian.brief` (speaker, ≤60 tokens: SEARCH/QUESTION lines, gets the last
  exchange) → search with brief.search + old search_q → `extract(question, passages)` (librarian,
  passages cut to 380 words total, ≤8 "- fact [n]" lines or NOT FOUND) → `facts_block` replaces
  knowledge_context. Emergency: no brief, no extraction (raw passages). Crisis: CRISIS_PROMPT only.
- Companion: no brief; wiki (250 words)/own notes/companion shelf → passages → extract → facts_block.
  `Facts.failed` (no answer at all) → fall back to raw passages, never "nothing found".
- `prepare_knowledge(..., progress)` runs in `ui/workers.PrepareWorker` (QThread); results guarded
  by `_generation_id`; `_answer_prepared` continues on the UI thread. Trace: brief_ms, librarian_ms.

## Answer quality fixes (2026-11-09, owner: "consistent low confidence", Build "redundant things")
- ingest names chunks' `source` after the FILE stem (owner's PDFs: "practicalcarpen01radfgoog"), so
  `SOURCE_TIERS.get(source, 55)` scored every book 55 = LOW → CAUTIOUS/SAFE_MODE. `score_chunk(…, domain)`
  now falls back to the FOLDER grade (survival 85, medical 90, build 82 … in SOURCE_TIERS).
- `build_bounds`: FAILURE_INSTRUCTIONS + "ask one clarifying question" only for medical/chemistry or
  when sources are missing/conflicting or mode is SAFE_MODE/CLARIFY.
- `KnowledgeBase._diverse`: passages sharing >50% word pairs with a better one are left out of the
  prompt (`_last_used_chunks`, also what the librarian reads). Obsidian `title_hit` floor 80 → 92.
- Owner (2026-11-09): "response time exceptionally fast", "better to talk with".

## Prompt layout for Ollama's cache (2026-11-09)
- `PreparedAnswer.system_prompt` = what rarely changes (companion persona + name + about_line +
  earlier_topics; knowledge tabs: `_tab_system` only). `turn_context` = per-question (facts/rules/
  guidance/tone) → `pipeline.with_turn_context(messages, ctx)` prefixes it onto the NEWEST user message
  only ("[For this reply — not part of their message] … [Their message]"); saved history stays raw.
  `full_prompt` property = both (tests use it). Measured: chat tab ~24% less to read per message;
  knowledge tabs ~1% (the per-question passages dominate — low-power trims those).
- `ContextManager.messages_for(tab)` never blocks (newest MAX_MESSAGES if no summary yet);
  summaries run on a thread (`_background_summarize` → `_SummaryBridge` → `apply_summary`, applied only
  if the chat still starts with the summarised messages). It used to summarise on the UI thread.

## Low power (2026-11-09) — core/app/hardware.py
- `detect()` (RAM via OS calls, cores, arch, GPU via nvidia-smi / Win32_VideoController / lspci) +
  `ollama_on_gpu(base_url)` (/api/ps size_vram, after warm-up) → `recommend()` → full|low + reason.
  Low if RAM < 7 GB, models on CPU, or (unknown and no GPU and ARM or <6 cores).
- `config.power_mode` auto|full|low (saved), `power_last` (last auto choice → note only on change);
  runtime attrs (NOT fields, never saved): `low_power_active`, `power_reason`, `hardware_summary`
  (`__post_init__`; until checked, auto assumes power_last). Anything copying Config must filter to
  `__dataclass_fields__` (Settings' Ollama probe did `Config(**__dict__)` and broke).
- Effects when low: no `Librarian.brief`; librarian passages 220 words, ≤5 facts; 2 passages × 90 words;
  history 10 messages (`messages_for`); num_predict ≤ 220; (model-noticed facts off).
- Window: warm-up thread → `_PowerBridge.decided` → `_apply_power` (+ chat note, status) →
  `_apply_power_limits`. Settings → Model → Performance combo + "This computer: …" line.

## Book titles (2026-11-09) — core/library/titles.py
- knowledge_base/titles.json {source key (file stem, spaces→_, lower): title}; built by
  `tools/ingest.py --titles` and after every ingest; never overwrites (owner may edit). PDF metadata
  title (subtitle after ;/: dropped), md first heading, else cleaned file name unless it looks like a
  code. `confidence._source_label` checks `titles.title_for(source)` first (cached by mtime).

## Figure pages + log text (2026-11-09) — core/library/figures.py
- Owner: "a hard time to provide usable images" — ingest renders EVERY PDF page. `scan_pdf` marks
  figure pages (caption regex / words < 45% of the book's median but ≥25 / placed image 5–85% of the
  page / >40 drawings) → `<domain>/_images/figures.json`; ingest records it, `--figures` back-fills.
  `rag._resolve_image`: unscanned book → old behaviour; else only figure pages (±1 if text mentions
  a figure). `wants_picture(query)` → `_score_and_format` sorts image-carrying passages first.
- `wiki_lookup.find_articles`: n≥2 grams starting with `_EVERYDAY_START` (your/my/the…) need a
  capitalised later word, quotes, a lead-in or a media hint ("your name" → anime "Your Name" in the log).
- Trace: `brief_text`, `librarian_text` (`pipeline._facts_note`), `response_text` (600 chars),
  `images` → printed by `tracer.print_recent` (debug_run log).

## Log 2026-11-09 15:24 fixes + Search tab
- Speaker copied BRIEF_SYSTEM back ("SEARCH: 3-8 keywords…") → `_copied` → use the message; search ≤8 words.
- Librarian said NOT FOUND to nearly everything (even the soap guide's lye steps, the MTG article).
  `librarian.relevant(message, passage)` (≥half the subject words, `_GENERIC` ignored, 5-letter
  stems + difflib for typos); NOT FOUND + relevant passages → `loose_block` (speaker reads them),
  none → `facts_block` "nothing" note (reworded: the old one was quoted back verbatim).
  EXTRACT_SYSTEM now asks for partial answers. Companion path does the same.
- `PreparedAnswer.images/sources` = cited passages (`Facts.cited()`) or the relevant ones — never
  every searched passage (a first-aid manual cover came up for "halo"). `figures.scan_pdf` skips pages
  1–2 unless captioned. Trace: `librarian_stats` (from `llm.last_complete_stats`), NOT FOUND shows raw.
- `_subject_text`: "who are you / your name / yourself" start fresh (it carried an old subject).
  Companion prompt says who it is when asked.
- Search tab (id still "wikipedia", name "Search", 🔍): `core/library/search_all.search_everything` →
  {book: `KnowledgeBase.search_library` (Chroma `$nin` wikipedia, else keyword) filtered by `relevant`,
  one per page, `source`/`image` (any page image)/`path` (`book_file`); note: obsidian; wikipedia:
  `wiki_lookup.search` (plural → singular titles)}. Panel groups with headers; book reader shows passage
  + page + "Open the book" (desktop); "Ask about this" → `ask_in(domain, subject)` →
  `MainWindow._ask_about_passage` picks the tab reading that folder (or prefix family).
- `_keyword_search` matches words without punctuation + 5-letter stems.

## Model-noticed facts (2026-11-09) — core/you/notice.py
- After `_on_response_done` → `_notice_facts(text)` on a thread (not low power, two_models,
  `config.notice_facts`): `worth_asking` (first-person, ≥4 words, not just a question) → librarian with
  NOTICE_SYSTEM (fixed "field: value" lines or NONE, 80 tokens) → `parse` keeps only values whose words
  all appear in the message (person: Name + relation both in it) → `claims.stage` with confidence 0.55,
  `origin="model"` (claims tables gained an `origin` column via ALTER) → `_NoticedBridge` → Review count.
  Review card kind line adds "· noticed by the model". Settings → You checkbox.

## Chat tab, speed, crisis (2026-11-05, owner uses LFM2.5-1.2B-Instruct)
- Companion = `pipeline._prepare_companion`: COMPANION_PERSONALITY (friend, length follows mood,
  "mhm" ok, no therapy talk) + name + optional 2×90-word background only for COMPANION_TOPICS.
  Never route the companion through the full knowledge prompt (it was ~2,600 tokens → ~3 s).
- Knowledge prompts: ≤ `rag_results` passages, each `trim_passage`d to 130 words.
- Every Ollama request sends `keep_alive` and a fixed `num_ctx` (changing num_ctx reloads the model).
  `warm_up()` runs once Ollama is ready. `llm.last_stats` → trace (load / prompt tokens / eval ms).
- Crisis: `intent_router.is_crisis` (suicide/self-harm wording) → `RoutingPlan.is_crisis` →
  `CRISIS_PROMPT`, any tab. Bare "help" is NOT an emergency (only "please help", "help!" …).
- main.py MUST use `Config.load()` (it used `Config()` — nothing in Settings survived a restart).
- Per-voice profiles: `config.voice_profiles {voice: {name, persona}}`; `use_voice()` makes one active
  (copies into assistant_name/persona, which everything reads); `store_profile()`. Settings →
  Assistant: Voice combo on top, name + personality swap with it. Old single persona migrates in load().
- Assistant name/persona: `config.assistant_name/assistant_persona`; `pipeline._tab_system` swaps
  "You are Prometheus"; header + companion tab label follow it.
- P2P/Messages hidden: `core/features.P2P_ENABLED = False` (no tab, no sockets).
  The owner's P2P design (identity, pairing ceremony, daily keys, persistence, recovery, hardwire, the README
  privacy sentence that must ship WITH it) is in `app/docs/plans/p2p.md` — read it before touching P2P.
- What's next (owner, 2026-12-04, planning stage): `app/docs/plans/roadmap.md` — source to page, Tools page
  (calculator first), night theme + Morse, people cards (+ md files), journal (speech to text), the AI using the
  app's functions (read tools, then write with Undo, messages after P2P), planting calendar, star finder.
- Answers carry their own `images`/`sources` (PreparedAnswer) — never read `knowledge.get_last_*`
  after the fact (the companion path doesn't search, so those can be stale).

## From the owner's debug logs (2026-11-05)
- Windows: requests to `localhost` cost ~2 s each (IPv6 tried first, Ollama is IPv4-only).
  `llm.fast_local_url()` / `LLMEngine.base_url` setter always use 127.0.0.1. Ollama's own time to
  first token was ~0.3 s on the owner's GPU — everything else was this.
- Settings probes Ollama on a QThread (never block the dialog).
- One shared embedder (`core/embedder.get_embedder`); offline (HF_HUB_OFFLINE) once cached.
- ingest re-does image-eligible PDFs whose processed entry lacks `"paged": True` (pictures + page_num).
- Follow-ups (`pipeline.is_follow_up`) search with the previous question + FOLLOW_UP_NOTE.
- `python -m core.answers.tracer` also prints the last Training Path attempts (problems + raw output start).

## Wikipedia
- Owner hadn't extracted it (old parser found 0 articles anyway). `--extract-only` extracts without
  the hours-long indexing; `core/library/wiki_lookup` reads the extracted files directly.
- `find_articles(text)`: n-grams (1–6 words) → file stems, media-hint suffixes (_film, _tv_series…),
  disambiguation → variant, single words only if Capitalised / quoted / after LEAD_IN ("seen", "about",
  "what is"…), never generic MEDIA_HINTS words. ~0.1 ms with 100k titles (listing: ~0.5 s once, cached).
- Used by `pipeline._wikipedia_background`: chat tab always; knowledge tabs only non-strict and not medical.
- Full-text: `core/library/wiki_index` (SQLite FTS5, porter, title weight 10, last word prefix,
  AND then OR fallback) → `knowledge_base/wikipedia_search.sqlite`. Built after every extraction and by
  `tools/ingest.py --wiki-index`. 50k articles: 3 s build, ~25–65 ms per search.
- NEVER load Wikipedia into memory at startup: `rag.SKIP_IN_MEMORY` skips the folder in the raw-file
  scan and filters it from chunks_fallback.json; ingest never writes it there. (Owner had no JSON →
  raw scan read every extracted article on the UI thread → window never appeared.) InitWorker pre-lists titles.
- Search tab (was Wikipedia) = tab 2 (`id="wikipedia"`, not a chat): `ui/panels/wiki_search.py`, search on a QThread,
  title ranking + vector matches when indexed; "Ask about this" → chat tab "Tell me about <title>".

## Full English Wikipedia (2026-11-09) — core/library/wiki_full.py
- `tools/ingest.py --download-wikipedia-full [--top N] [--workers N]` / `--wikipedia-full DUMP`:
  enwiki multistream dump + index (download_wikipedia generalised: dump_name/sums_name; checksum
  matched on the part after the date). Jobs = 50 bz2 streams each; multiprocessing (spawn on Windows).
- Pass 1 `_scan`: link targets → blake2b 64-bit → two 2^26 uint32 count-min tables (512 MB), workers
  pre-aggregate with np.unique; redirect counts added to targets; top N by score (disambig excluded).
  Saved as `<db>.chosen.npy`. Pass 2 `_extract`: chosen pages → `core/wikitext.clean_wikitext(cut_tail,
  max_words=5000)`; each finished piece in `done_jobs` (resume). Then aliases (titles + redirects to
  kept pages), FTS5 `articles` external-content over `pages` (same columns wiki_index.search reads),
  `.building` → final. Measured ~17 MB/s/core of wikitext here → est. 2–3 h for ~100 GB on 6–8 cores.
- `wiki_lookup`: `FULL_DB` exists → `_titles()` returns `_DbTitles` (SQLite-backed mapping, thread-safe
  lock, aliases→target); `_DbArticle` mimics Path (.stem/.open/.read_text, str = "wikidb:<key>",
  `read_article` resolves it). `search()` uses `keys_starting` + FTS on the DB.
- `core/wikitext.title_key` = file-stem rules lower-cased; shared by builder + lookup.
- APK excludes knowledge_base/*.sqlite etc. Sandbox can't reach dumps.wikimedia.org; tested on
  generated multistream dumps (tests/test_wiki_full.py).

## Chat behaviour (2026-11-06)
- Librarian default `config.DEFAULT_MODEL` = hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:latest; speaker
  `DEFAULT_SPEAKER` = qwen3:1.7b (setup.bat/.sh pull both). The owner's real log after the localhost fix: speak-start 100–500 ms.
- Tone: `core/tone.detect_tone(text, previous)` → annoyed/low/excited/curious/neutral → one
  "Right now: …" line LAST in the companion prompt + intent `chat_<tone>` → INTENT_TEMPERATURE.
  The model can't read tone itself (owner: "too friendly, like an actor").
- Missing things: `wiki_lookup.asked_about` (specific named thing) + no article →
  "NOT IN YOUR LIBRARY: … say 'I don't have X in my database'". Errs toward not firing.
  "do/what you know about|of X" counts if X is Capitalised, quoted or has a digit ("bt 7274").
  `pipeline._subject_text`: a follow-up that names nothing (≤8 words, "more/their/lore"…) uses the
  newest of the last 4 user messages that did — article or missing note, marked "if they're still
  on the same subject"; "anyway/how was your/hi…" starts fresh. Wiki note ends "that is ALL…".
- Messages: Up/Down recall in `ExpandingTextEdit`; bubbles carry `.msg` (tab-history dict, by
  identity) → ⋯/right-click actions copy/edit/retry/delete handled in `MainWindow._on_message_action`.
  Edit + send deletes from that message on, then sends. Esc cancels an edit when idle.

## Chats (2026-11-06)
- `Tab.history/summary` = the CURRENT chat (rest of the app unchanged); `chat_id/chat_title/chat_created`
  describe it; `Tab.chats` = saved chat records {id,title,created,updated,history,summary}.
  `new_chat()` archives (only if non-empty) and empties; `open_chat/delete_chat/rename_chat/all_chats(query)`.
- `ui/chat/chats_panel.py` = left column of the splitter (chats | chat_view | sidebar). Hidden on the
  Wikipedia tab; phone swaps it with chat_view. Refresh after send/response/switch/reset.
  Button checked state uses `not isHidden()` (isVisibleTo is wrong before the window is shown).
- `clear_tab(id)` empties the open chat; `every_chat=True` also drops saved chats.

## Profile + claims (2026-11-09)
- `core/profile.extract(text)` → `claims.Claim(field, value, note, utterance, confidence)` (regex only,
  errs toward nothing). `profile.learn()` = `claims.stage(extract(text), memory)` — NEVER writes memory.
- `core/you/claims.py` (memory/claims.sqlite): pending → `accept(id, memory, edited_value)` (writes
  memory.user + `verified` row with verified_by_user=1 and the utterance) / `reject(id)` (`rejected`,
  never re-staged). Already-in-profile, pending, verified or rejected values aren't staged again.
- Review tab: `Tab(id="review")` (last in DEFAULT_TABS, not a chat) → `ui/review_panel.ReviewPanel`
  cards; `MainWindow._on_review_changed` sets "Review (n)" via `TabBar.set_label`.
- Companion prompt: `about_line` (memory only = verified) + `earlier_topics(tab)` (last 3 chat TITLES).
  Settings → You and Obsidian Me edits write memory directly (they are the verification).

## Obsidian (2026-11-06) — core/library/obsidian.py, no Qt
- `config.obsidian_vault/obsidian_use_notes`; `obsidian.set_vault()` at startup + after Settings.
- `sync(memory, tab_manager)` (close + Settings → Obsidian → Update now): read back Me.md → write
  <vault>/Prometheus/{Me, <Tab>, Chats/*, Topics/*}.md, only changed files; links are full paths
  `[[Prometheus/…|label]]`. Removes notes it wrote earlier only if still byte-identical.
  State (last Me text/props, written files) in memory/obsidian_state.json.
- Me.md read-back: scalars → file wins; lists → 3-way merge vs last written props (removed in
  Obsidian = removed, learned in app meanwhile = kept). Own tiny YAML subset (no PyYAML).
- Own notes (outside Prometheus/ and dot-folders), cached, re-listed ≤ every 30 s:
  `search_notes` → rag `_tiered_search` as tier 1 (not strict, not medical); `title_hit` → score ≥80.
  `notes_named_in` → companion "From their own notes" (and suppresses the not-in-library rule).

## Model folder (2026-11-06) — core/ai/ollama_local.py, stdlib only
- Models live in `prometheus/models` (gitignored, excluded from the APK). When it has a manifest,
  `OllamaCheckWorker` calls `ollama_local.start()` → own `ollama serve` with OLLAMA_MODELS=models,
  OLLAMA_HOST=127.0.0.1:11435; `LLMEngine._candidate_urls` tries it first; closeEvent stops only ours.
- `--move`: copies manifest + blobs (SHA-256 checked, `.partial` then rename, manifest last), then
  removes the old copy like `ollama rm` (blobs other manifests use are kept; if a blob is locked the
  manifest stays so a re-run finishes). `--pull`, `--has`, `--list`. setup.bat/sh: move, else pull.
- Local HTTP checks use a no-proxy opener (a system proxy swallowed 127.0.0.1 requests).

## Voice (2026-11-06)
- `tools/setup_voice.py`: pip faster-whisper + sounddevice (checked separately) → Whisper model into
  models/whisper/<size> (`faster_whisper.utils.download_model`) → Piper release zip/tar into
  prometheus/piper/ (gitignored, APK-excluded) → voices/ (copies from setup_dir if empty) →
  round trip (Piper speaks TEST_SENTENCE, Whisper transcribes) → microphones. `--check` = no downloads.
- `STTEngine.initialize`: local model dir first, any failure → `available=False` + `error`.
  Mic button: `InputBar.set_voice_available()` after InitWorker (it used to stay disabled forever).
- `TTSEngine`: one persistent Piper (`_PiperProcess`, `--json-input`, absolute model path, prints
  the wav path per line), synth thread + player thread (next sentence made while one plays),
  warm-up at start. Cuts at sentence ends; first piece may end at a comma (>25 chars); >220 chars
  cut anywhere. `clean_for_speech` strips markdown. Measured: gaps 1.6 s → 0, first sound 0.45 → 0.24 s.
- Mic button (`InputBar.set_mic_mode`): idle 🎤 → click starts voice conversation; listening (red)
  → click ends it; speaking (light button, painted black square) → click = `tts.hush(reply_still_coming)`
  (mutes rest of that reply; `begin_reply()`/`stop()` unmute). Send button: click sends, hold 350 ms
  = push-to-talk (`talk_started`/`talk_finished` → `stt.listen(auto_stop=False)`/`finish_listening`).
- `MainWindow._voice_tick` (120 ms): sets the mic look; in voice mode keeps `stt.listen(auto_stop=True)`
  open even while speaking/generating, `stt.set_strict(busy)`; `heard_speech()` while busy →
  `_force_stop(keep_voice_mode=True)` + `tts.stop()` (barge-in). Results come back via `_HeardBridge`
  (Qt signal from Whisper's thread) → `_on_send`. Esc ends voice mode.
- `core/stt.SpeechDetector`: 0.3 s noise calibration, loud = >3× noise (strict: 5×, 2× floor, 0.4 s),
  done after 0.9 s quiet; `start_block` (0.3 s lead-in) trims echo/room before speech; only ~1 s kept
  while waiting. `transcribe_samples` feeds numpy straight to Whisper (vad_filter) on a thread.
- Sandbox: GitHub reachable (Piper + rhasspy/piper etc/test_voice.onnx), Hugging Face blocked.

## Portable folder (2026-11-09) — tools/make_portable.py
- Steps: models (`ollama_local.move_model(dst=MODELS_DIR)` for speaker + librarian) → Ollama install
  copied to prometheus/ollama (Windows: whole Programs\Ollama dir; Linux: bin + ../lib/ollama) →
  Piper dir (with espeak-ng-data) + Whisper snapshot from HF caches → Windows: python.org embeddable
  build (same version, else 3.12.10) in runtime/python, `enable_site_packages` edits ._pth, get-pip,
  `pip install -r requirements.txt`; other OS: `pip download` into wheels/ → launchers. `--check`.
- `ollama_local.find_ollama` prefers prometheus/ollama. Prometheus.bat/prometheus.sh committed;
  setup.bat + debug_run.bat prefer runtime\python. runtime/ and ollama/ gitignored + APK-excluded.
- python.org and bootstrap.pypa.io are blocked in the sandbox: the Python step is untested here.
- Owner's limit: must fit a 16 GB SD/USB → `LIMIT_GIB = 14` checked in step_report (GiB, as Windows
  shows). Owner's sizes (2026-11-09): ollama 6.3, models 2.16, knowledge_base 1.93, voices 0.69 GB.
- GPU libs: kept ALL by default (owner: the next PC may have a different card); `--gpu nvidia|amd|
  intel|none|auto` → `trim_ollama` removes cuda*/rocm*/hip* dirs of other makers, keeps vulkan + CPU.
  `show_gpu_libs()` lists sizes. Python step resumes when runtime exists without PySide6
  (`_has_packages`); launchers use runtime only if `Lib\site-packages\PySide6` (setup.bat: `pip`) exists.

## Icon
- `assets/icon.png` (owner's design: open hand, flame above, navy square). main.py setWindowIcon +
  Windows AppUserModelID; header logo 26px; build_exe makes .ico/.icns (Pillow, gitignored);
  build_apk sets icon.filename + presplash.filename.

## Repo hygiene
- `.gitattributes` keeps `setup.bat` CRLF and `setup.sh` LF; `setup.sh` is committed executable.

## Knowledge base
- In git: only hand-written `knowledge_base/<domain>/*.md` (not README.md, not wikipedia/).
  Downloaded books stay local. Owner's local library (listed 2026-11-05): ~60 PDFs/TXTs across
  22 domains, plus the six hand-written guides (companion, emergency_medicine, food_preservation,
  navigation, soap_making, water_purification).
- `tools/ingest.py` skips identical-content files (SHA-256) so one book can't count as two sources,
  removes deleted files' chunks, replaces edited files' chunks in both stores, and always writes
  `memory/chunks_fallback.json` (even with ChromaDB). Tested with chromadb 1.5 + a fake embedder.
  Exception: with ChromaDB, `wikipedia` chunks are kept out of the JSON (it's loaded into RAM).
- Wikipedia: `python tools/ingest.py --download-wikipedia` (Simple English pages-articles.xml.bz2,
  resume + SHA-1 check). Parser strips any export-schema namespace (the old fixed
  "Export-0.10" string matched nothing → 0 articles) and keeps `<ns>0</ns>` pages only.

## Known gaps
- Voice (Piper, Faster-Whisper) is desktop-only; Android shows no voice.
- Whisper transcription untested here (model download blocked); tools/setup_voice.py's round trip checks it on the owner's PC.
- APK build not yet run end to end (needs WSL, the wheels and the NDK on the owner's computer).

## Owner, 2026-12-11: Settings flashed windows, map froze on USB, PDA looped
- Settings: `PageHeader` showed its intro QLabel (`setVisible(True)`) before it had a parent → each one opened as a
  window for a moment (10 on Settings). Now added to the layout first. Test watches Show events of windows. Window
  sweep (scratchpad/flash/run2.py: every page + sub page, Show events of top-level widgets) found no others.
  Settings › Model's sandbox tooltip called `sandbox.what_it_runs_in()` (docker image inspect, ≤8 s) on the UI
  thread → `_Probe` thread; result cached in sandbox `_how_words`.
- Map on USB: `map_layers.summary()` counted tiles per level (GROUP BY on heights.sqlite ≈ 5,000 scattered reads)
  on the UI thread. `heights_levels(map_dir, quick)` caches {sig size:mtime, world, deepest} in
  map/heights_levels.json; MapWidget uses `summary(quick=True)` ("Heights: checking…") + a thread → `_summary_ready`.
  Places/landmarks were queried on every paint → `map_layers.Lookups` (one background thread, results by box snapped
  to ¼ of its size + zoom, newest first, last result shown meanwhile, `on_ready` → `_done.ready(("names",))` → update).
- Loop guard: `llm._short_loop` (sentences/lines, any length ≤12 words): a repeated PAIR of sentences, or a chain of
  6+ (same first two words, same length, each holding the previous one's last word) → cut at its start. The PDA's
  "If no outcome, no future. / If no future, no continuation…" passed the ≥30-char/≥12-word checks.
- `app_tools.say_this` (first in ORDER): say / repeat (after me) / read out + quoted text → reply = the quoted lines
  exactly (kind "say"), every section and character, Hub too; unquoted "say …" goes to the model.
- Voice said "What do you think?" though the chat dropped it (cut only at done; TTS speaks sentences as they come):
  `llm_bounds.stock_ending_at`; `TTSEngine._without_stock_ending` holds a stock last sentence back in the buffer
  (said if more follows), flush leaves it out. Hub `Brain._answer` drops it too.

## Owner, 2026-12-11: voice setup button, personalities, slower voices, character notes
- Settings › Voice: "Set up voice input" → `IngestRunner.start(["--input"], script="tools/setup_voice.py")`
  (runner takes `script`; PYTHONNOUSERSITE for the portable runtime); `setup_voice.input_only` (packages, Whisper
  model, mics). Done (ok or not) → `SettingsPage.voice_input_ready` → `MainWindow._load_voice_input` (thread:
  stt.initialize) → `_voice_input_loaded` (mic on, no restart). No Piper → "Set up spoken replies" (whole script)
  → `tts.refresh()`, note updated. Mic clicked while not set up → Settings › Voice. Checked for real here
  (pip + HF download + load; PortAudio from apt).
- polish: `_fast_len` (2·3·5 lengths) for the spectral filters + loudness, de-ess overlap-add without np.add.at
  → studio 8 s piece 376 → 58 ms (output within 6e-5). Not the main slowdown, but it was on every piece.
- Personalities: COMPANION_PERSONALITY `{manner}` = PLAIN_MANNER (no "!", keep it short) only without a character,
  CHARACTER_MANNER with one; tone line → `tone.IN_CHARACTER` (the mood, no manner; neutral = none) with a character;
  `QueryPipeline.character_reminder(intent, tone)` = "Stay in character as X: <cue>." LAST in the turn context
  (companion + knowledge), not emergency/crisis/low tone. `personas.cue` (PERSONAS[k]["cue"], else the first
  sentence). Owner's character notes → persona texts (new example lines; PDA keeps "no sensors"); `EARLIER` sha1s +
  `updated()` move saved profiles off older wordings (Config.use_voice). `personas.DELIVERY` (rate, expression
  multipliers, sentence/comma pauses, before_warning) → `TTSEngine._delivery` → Piper length/noise/sentence_silence +
  polish pauses/lead; `config.tts_character_delivery` (Settings › Voice). Piper reads CAPITALS as words (checked).
- Real-model A/B (scratchpad/persona_ab/ab.py, qwen3:4b-instruct, 3 questions): Cave 0→3, Jarvis 1→3, GLaDOS 1→3,
  PDA 3→3, Data 1→1 (its check counted a quoted "how's it going?"). GLaDOS copied its example line 3/3 → example
  removed, "no sensors"; STEP_BACK says never repeat the example line (old STEP_BACKs in EARLIER_STEP_BACK).
- Owner: "IT and LAB get spelled and it doesn't shout": polish `caps_as_words` (capitals → lower case unless in
  SPELLED or vowel-less; sentence start keeps its capital) with `_SPELL_HERE` context rules (IT + crowd/department/
  support…, "in IT", "the US" → "I T" / "U S"); `shout_level(text)` (caps share + "!") → polish `loud` = +SHOUT_DB 5
  × level on the LUFS target and `shout()` resample 5 % higher/quicker. Checked with Piper + Whisper.

## Owner, 2026-12-11 (later): characters reverted, capitals, "what?"
- Screenshot: Cave Johnson in capitals start to finish, "NOW, WHAT DO YOU THINK?", "what?" → an invented "SHEEP OF
  FURY"; Jarvis copying its new example line + "100% efficiency". Owner: "its just bullshit, id say revert it back",
  "dont let jarvis ignore his advice". REVERTED to b222194~1: PERSONAS + STEP_BACK, COMPANION_PERSONALITY (no
  {manner}), tone.TONES only, no character_reminder/cue use. Kept: DELIVERY (sound), voice setup buttons, polish speed,
  capitals-as-words/shout, say "…". `EARLIER`/`EARLIER_STEP_BACK` now hold that day's wordings → today's (morning)
  ones. Jarvis: no "safety briefing they'll ignore", no "figures and percentages", "no sensors on them".
- `reply_format.tame_caps(text, min_words)` (mostly-caps reply → sentence case, ≤3-word "!" shouts and SPELLED kept)
  in `_on_response_done`, Hub Brain, and per TTS piece (min_words 1) before `shout_level`. `_STOCK_ENDING` prefix
  now/well/okay/right/then. `pipeline.wants_clarify` + `clarify_note(last reply)` (knowledge Step 7f, companion 4e).
- Owner, then: "But the personalities did mostly work" → the rework is BACK (f62d94a's PERSONAS/STEP_BACK/manner split/
  IN_CHARACTER/character_reminder), with: no "The tone, for example" lines in any persona (copied verbatim), Cave
  "normal sentence case, CAPITALS on two or three big words", Jarvis no "status reports, systems checks", "no
  sensors", STEP_BACK without the example sentence, `personas.NO_MAKING_UP` appended to `character_reminder` (the
  line next to the message). Real model (scratchpad/persona_ab/convo.py, seeds 7 + 11): invented figures 6 → 0, all
  three in character; "what?" repeats. EARLIER = every wording from p_old/b222194/4251bbd/f62d94a/7f77927 (16) +
  EARLIER_STEP_BACK (2); 50 saved wordings checked to move.

## The phone app (owner's APK guide, 2026-12-11; built 2026-12-14) — app/docs/android_build.md
- `app/phone/`: `main.py` (Material style before the app, Qt message handler, rootObjects check, bridge set as a
  property AFTER load), `bridge.py` `PhoneBridge(folder)` (QtCore only: settings.json/chats.json in ANDROID_PRIVATE /
  PROMETHEUS_PHONE_DATA / ~/.prometheus_phone; `check()` poll every 3 s on a thread → `_polled` (status + walkie
  messages after id; `_again` re-checks when settings change mid-poll); `ask` → client.chat on a thread, tokens via
  `_token`, chat_id per section carried; offline → `app_tools.calculate` sums, else "Hub offline. Working locally";
  walkie `send` → `_outbox` (saved) → `_flush_outbox` on a thread, waits while offline, flushes on the next good
  poll; own lines de-duplicated; typewriter CHAR_MS 28 / TYPE_MAX_MS 2500; spinner from core/hub/spinners;
  `_remember_icon` → ANDROID_PRIVATE/launcher_icon.txt = theme key (themes.json "icon") or "default"),
  `qml/App.qml` (status dot + words, Chat/Walkie/Settings; `PageTab` labels in the text colour, accent only as the
  bar), `themes.json` (`tools/build_apk.py --themes` from ui/theme), `buildozer.spec` (committed with
  /set/by/setup_buildozer_spec.sh placeholders; .gitignore `!phone/buildozer.spec`).
- `app/packaging/android/` = MIMIC's kit (DagdaDonn/DND5EAPP packaging/android) renamed: ROOT = app/, SPEC =
  phone/buildozer.spec, STAGE /tmp/prometheus-phone-staging, dist dists/prometheus, PROMETHEUS_THEME_ICONS,
  `prometheusLauncherIcon`; staging step = `tools/build_apk.py --stage`; the deployment/ migration and
  icon_data steps removed; `first_time_setup.bat` (WSL install + first_time_setup.sh; CRLF) replaces MIMIC's
  setup_new_computer.bat. Hook `_install_adaptive_icon` reads beside itself. Recipes unchanged (6.11.2).
- `tools/build_apk.py` (rewritten): `--stage DIR` (STAGE_FILES: phone/ + core/hub/client, spinners, core/app/calc,
  core/ai/app_tools + package __init__s; MAIN_PY wrapper; stdlib only), `--themes`, `--icons` (icon.png 192,
  adaptive fg/bg 432 with the art at ART 0.82 — the arm runs out of the mask; theme_icons/<key>/ for every
  non-PLAIN_ICONS theme via app_icon.wire_image with the frame hidden), `--check`.
- Checked here: the build's pre-flight against real p4a v2024.01.21's PythonActivity.java (cloned from GitHub);
  manifest aliases on its AndroidManifest template (11 = default + 10, one enabled, idempotent); the spec writer
  on our spec; the staged copy running alone (`python -I main.py`, 14 files, 144 KB); bridge against a real
  HubServer (tests/test_phone.py, 7). NOT checked: Gradle/Java compile, the APK on a phone.

## Pairing by QR code + over the internet (owner, 2026-12-14: "add qr code to laptop, and ability to scan qr
## codes on phone side"; "can we make it work over the internet")
- `core/hub/qr.py` (stdlib only, runs on the phone): `encode(text, level)` (byte mode, best mask by penalty),
  `decode_matrix(grid)` (format bits ≤3 off, unmask, de-interleave, `rs_correct` = Berlekamp-Massey + Chien +
  Gaussian elimination for magnitudes, numeric/alnum/byte/ECI), `decode_gray(pixels, w, h, stride, thorough)`:
  `_local_threshold` (block means, 5×5 neighbourhood, `bytes.translate` with DARK tables) → `_finders` (regex
  runs 1:1:3:1:1, cross-check column + row, merged spots) → `_triples` (right angle, top-left by cross product) →
  `_module_size` along the finder lines (rotation) → dim ≡ 1 mod 4, ±4 → `_alignment` (row candidates checked as
  a 5×5 pattern at scales 1/0.8/1.25) → `homography` (4 points, 8×8 solve) → `_sample`. thorough adds Otsu and
  light-on-dark. `to_text` (half blocks, headless console). BLOCKS table generated from segno (versions 1–40).
  Checked: 300 segno codes incl. numeric/alnum, all 40 alignment tables; synthetic camera shots 88/100 (misses =
  tiny + heavily blurred), ~40 ms here. segno is NOT a requirement (a test skips without it).
- `core/hub/net.py`: `TAILSCALE_PROBE` 100.100.100.100 in local_addresses (WiFi first), `kind(ip)` wifi|internet
  (100.64/10)|other, `hub_link`/`parse_hub_link` `prometheus://hub?a=a1,a2&p=&t=&n=`. Recommended route for the
  internet = Tailscale (plain HTTP + token must not cross the internet; no port forwarding). Server: WRONG_TOKENS
  10/min per address → 429 (client maps to "auth").
- Laptop: `ui/qr_view.QrView` (black on white whatever the theme); Settings › Phone and Hub shows it beside the
  addresses (WiFi / "Over the internet (Tailscale)" or how to get one) once there's a token; headless prints it.
- Phone: bridge `useLink` (addresses saved; `linked` closes the scanner), `pasteLink` (clipboard), `scanFile`
  (photo, thorough), `watchSink(QVideoSink)` → `_on_frame` (FRAME_GAP 0.3 s, one at a time, toImage → grey ≤800
  wide → thread) — grabToImage of VideoOutput came back blank, so not used. `cameraAllowed/askCamera`
  (QCameraPermission). Poll: offline on the current host → each other address (OTHER_TIMEOUT 2.5 s), the one
  that answers becomes host; status "· over the internet". QML: `Scanner.qml` (QtMultimedia) and
  `PhotoPicker.qml` (QtQuick.Dialogs) through Loaders, so a build without them still opens; overlay hides the tab
  bar. Build: CAMERA permission, hook keeps libQt6Multimedia*/libav*, setup script OPTIONAL_JARS
  Qt6AndroidMultimedia.jar, STAGE_FILES + net.py/qr.py. NOT checked: the camera on a real phone, the build with
  multimedia. tests/test_qr_pairing.py (14; the camera page fed frames through its real video sink).
- Owner, 2026-12-15: "doesnt work if the phone is hosting the mobile hotspot"; "phone had issues with camera and
  reading qr from photo … paste a link what link?". `net.own_networks()` (ioctl SIOCGIFADDR/NETMASK per interface,
  else local_addresses /24) + bridge `_search_candidates` (QNetworkInterface first) → `net.look_on` (private, not
  `NOT_LOOKED_ON` rmnet/ccmni/tun/tailscale…, ≤ the /24 around us, MAX_NETWORKS 3, nearest first) → `find_hub`
  (64 threads knock 0.4 s, then /ping app == prometheus + /status takes the token; saved hub_name preferred).
  Poll Step 4: offline after every saved address → search (SEARCH_EVERY 30 s doubling to SEARCH_MAX 300 — the
  back-off sits before the error return; a test caught it after); found → host + front of addresses. Settings
  *Find the Hub on this network* (`findHub`, works with only a token). Windows: `net.public_networks()`
  (Get-NetConnectionProfile JSON → `parse_profiles`), `make_private(alias)` (elevated Set-NetConnectionProfile via
  -EncodedCommand, -Wait); Settings › Phone and Hub #checkNote bar + *Make it Private* (`_PublicCheck`/
  `_MakePrivate` QThreads); window `_warn_if_public` on Hub start. Untested on real Windows/Android.
  Scanning: `_open_picture` (QImageReader autoTransform, else QFile for content://), photos at PHOTO_WIDTHS
  1000/2000/3200 (a small code in a 12 MP photo needs 2000), `log()` "[Prometheus] scan:" lines for every step
  (cameras found, camera on/error from Scanner.qml via `bridge.note`, first frame, frame size/format, each read).
  "Paste its link" → *Paste the Hub link* + a line saying what it is; laptop QR 280 px + *Copy the Hub link*.
  The owner's camera/photo failure itself is NOT diagnosed yet — waiting for their logcat. tests/test_find_hub.py (7).
- Owner, then: "still nothing phone side, just stuck on looking for the Hub … connected to the phones hotspot".
  Stuck: `_looking` only fired with candidates, but with NONE (Android hosting the hotspot: QNetworkInterface /
  ioctl see nothing usable) nothing ever replaced the words. Now a due search is always "searched" (message
  "No Hub found … Make it Private"), and the Hub ANNOUNCES itself: `net.Announcer` (HubServer.start when host
  isn't loopback; UDP every ANNOUNCE_EVERY 2 s to each wifi address's /24 broadcast from that address + to
  255.255.255.255, port ANNOUNCE_PORT 47811, {"app","name","port"}, no token), phone `net.Listener` (bridge.start;
  `heard()` ≤ HEARD_FOR 15 s) → poll Step 4 tries heard hubs first (every poll, saved name first; port taken from
  it), then knocking. `log("look: …")` lines (networks seen, addresses, found how). tests/test_find_hub.py (9).
  Untested on a real phone/hotspot.

## Distributing it (owner, 2026-12-15: "best way to distribute … an exe that can download everything?";
## "ill zip a knowledge base beside it"; "Build those two")
- `tools/make_release.py [--library] [--wikipedia] [--vectors] [--no-runtime] [--out]`: app zip
  Prometheus-<YYYY.MM.DD-sha7>.zip = `git ls-files` (LEAVE_OUT CLAUDE.md, app/packaging/android/) + app/runtime
  (portable Python, if there) under "Prometheus/", + app/release.json {version, commit, made} + "Start here.txt";
  SHA256SUMS.txt. Never memory/models/map/voices/logs/books (only tracked files).
- `core/app/packs.py`: pack = zip with prometheus_pack.json first {kind library|wikipedia, made, files, books,
  bytes, has_index, has_vectors, from}; `make` (library: knowledge_base minus wikipedia/ + wiki sqlites +
  memory/chunks_fallback.json, processed_sources.json, library_search.sqlite, chroma_db with --vectors; pictures/
  PDFs/sqlite stored), `find(root)` (app, its parent, grandparent), `bring_in`: no library of its own (no non-.md
  processed entries) → everything, `_rekey` (importer key = md5(relpath + mtime); zips keep 2-s times), the
  index's meta signature set to the landed chunks file (`_index_for`), memory files via swap.swap_in; else only
  missing books + `tools/ingest.py`. Names outside root never written. memory/packs.json = brought in.
  `python -m core.app.packs --find/--import/--make`. inventory: a pack beside → "Library" row, Job "Bring it in".
- `core/app/fetch.py`: resumable download (.part + Range, TRIES 6, percent lines). `ollama_local --download`
  (`download_ollama`: ARCHIVES per OS/arch from github.com/ollama/ollama/releases/latest/download/ — Windows zip
  ollama.exe + lib/ollama (cuda_v12/13, vulkan) 1.77 GB, Linux .tar.zst 1.68 GB (tar --zstd or zstandard),
  macOS tgz 0.19 GB with ollama at the top → find_ollama also checks ollama/ollama; unpack to ollama.new, swap).
  inventory: missing Ollama → Job Download.
- `ui/panels/setup_page.SetupPage`: `_Look` thread (inventory.scan + disk_usage) → `_Row` per missing item with a
  job (deduped by args; LEFT_OUT duplicates/scanned/word index; group Check left out; deleting jobs never; NOT_TICKED
  top-million Wikipedia / close-up), GROUP_ORDER packages → library → AI → voice → map, "Ticked: up to X GB. Free…"
  (`size_gb`), Set up → `_Online` → IngestRunner per row (script = args[0]); offline → online rows skipped; Stop;
  done → Restart Prometheus / Close. config `setup_seen` (a config file without it = an existing copy → True).
  MainWindow `_maybe_setup` (QTimer after start: not seen → `_show_setup`; else a waiting pack → status line),
  `_show_setup` (page in `_pages`, no page button), `_setup_closed`/`_setup_restart`; Settings › Updates *Open
  setup*. tests/test_release.py (11). Screenshot: scratchpad/setupshot/setup.png (a brand-new copy: 13 rows).
- Not done: updates for a copy without .git (from release zips), copy-to-another-drive, code signing.

## Phone app screens reworked (owner, 2026-12-15: "improve the mobile app, ui wise and just do a whole check")
- App.qml: components Card / Note (bar, words plain) / Heading / Hint / Primary (our own accent_fill background +
  on_accent text — Material's highlighted fill doesn't draw in every renderer: light themes showed blank main
  buttons) / PageTab (dot) / Composer (TextArea ≤120 high, Enter sends, Shift+Enter new line, placeholder as a
  child of the box). `light` = bg luminance >150 → Material.Light (menus/dialogs). Header: dot + hub name + status,
  tap = check(), BusyIndicator. Chat: offline Note, empty state (examples only when connected), Markdown answers,
  "Thinking…", press-and-hold copy → toast. Walkie: card log, unread dot. Settings: The Hub / Type it in instead
  (folded once a token exists) / You (name on editingFinished, theme) / Away from home. Back button (Android only).
- bridge: `liveText`/`liveSection` + LIVE_MS 80 throttle (`_on_token` no longer re-emits chatChanged per word —
  the list was re-read per token: jumped to the top, stuttered); stopped answers keep what came. `walkieUnread` +
  `setWalkieOpen`, `setName`, `copy` + `toast`. Listener error logged.
- Build hook `_patch_manifest_keyboard` (adjustResize; checked on p4a's real template rendered with jinja2).
- tests/test_phone.py TestPhoneScreens (4: every theme × page loads with no QML warning, live text, walkie dot/
  copy/name, keyboard patch). Screens: scratchpad/phoneui/shots.py → sheet.png. Not checked on a real phone.

## Release .bat + setup updates Prometheus itself (owner, 2026-12-15: "a .bat to make a release zip"; "on setup
## will auto update prometheus to latest version")
- `app/make_release.bat` (CRLF, ASCII): portable Python first (+ --fix-runtime) else python/py -3/python3; `choice`
  library (→ vectors), Wikipedia (only if there is one); warns when there's no portable Python; runs
  tools/make_release.py, opens dist\release. make_release `_git` → `_repo()` dulwich fallback for ls-files/HEAD
  (GitHub Desktop leaves no git on PATH). Untested on real Windows cmd (no wine here); tests check CRLF/ASCII and
  that its flags exist in the builder.
- `updater.adopt(top, url)`: no .git → dulwich Repo.init in the Prometheus folder, fetch, refs/heads/main = the
  release.json commit (else latest), HEAD symbolic, origin url + refspec in config, index built from that tree
  with the files' own stat (`index_entry_from_stat`, nothing written to disk — safe while running); failure →
  .git removed. Then check() → state waiting/latest (+ adopted). `--adopt` CLI. apply: no edited-files backup on
  an adopted copy's first update; `_bat_line_ends` after every reset (dulwich may write .bat as LF).
  Setup: first row "Prometheus itself — the latest version" (group Prometheus, Job --adopt, online) built in
  setup_page (not inventory — This copy would always list it). `_setup_restart`: .git + state waiting/latest →
  `_start_update(latest)` (helper waits, applies, reopens), else plain restart. tests/test_release.py
  TestSetupUpdatesItself (3, real local repos) + TestReleaseWithoutGit (2).
