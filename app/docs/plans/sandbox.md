<!--
The owner's design for the sandboxed code interpreter (2026-12-04), kept as written, then what was
built on 2026-12-08 and where it differs. The code is core/sandbox.py; README "Code: working it out
with a program" says how to use it.
-->

# Sandboxed code interpreter

## What was built (2026-12-08)
- **By request only** (owner: "the agentic system must be by request otherwise response times will drag
  on"): off until Settings → Model → "Allow Prometheus to write and test code (sandboxed)"; then only when
  the </> button is on, or the message plainly asks ("calculate", "simulate", "write a script",
  "cross-reference", a .csv/.json file). Maths symbols alone don't trigger it ("2-3 people").
- Ask before running: the card shows the reasoning and the code; Run code / Cancel. "Run its code without
  asking" shows the code for 1.5 s, then runs. Cancel → the normal answer.
- One auto-correction after an error; a second failure → "I couldn't work that out with code — …".
- Tier 1 as specified (own process, memory/sandbox/ wiped before and after, 5 s, 512 MB, no network on
  Linux via unshare), plus an audit hook that the code can't remove: it also stops the libraries the code
  calls (pandas reading /etc/passwd or a URL is refused) and the classic `__subclasses__` way back to
  `os.system`. Windows: a job object (512 MB, one process). Tier 2: Docker (image already present —
  offline it can't be pulled) or firejail.
- Files: one file named in the message is copied in as input.csv/input.json; output.* is kept in
  memory/sandbox_results/<time>/.

## Different from the spec, and why
- The code is asked for in plain text (a REASONING line and a ```python block), not through the
  `execute_python` tool call: small models write that reliably; tool calling arrives with roadmap item 6
  (the definition is kept as `EXECUTE_PYTHON_TOOL`).
- numpy/pandas/sympy runs get 10 s, not 5: loading pandas alone takes most of a second on a desktop, more
  on a Pi.
- Not tied to "Think it through" yet; no prompt rule against code in normal chat (the normal prompts
  don't mention the sandbox, so the model has nothing to reach for).
- Not yet: SQL over wikipedia_full.sqlite (too big to copy in), the Training Path's third method, the
  soil/frost cross-reference (there are no soil maps yet).

## The owner's design, as written

SPEC: Prometheus Sandboxed Code Interpreter
Status: Proposed / Design Phase
Target: Raspberry Pi (Linux) & Desktop (Windows/macOS)
Goal: Allow Prometheus to write and execute Python code for data analysis, math, and logic without risking the host OS, the app state, or the user's privacy.
1. The Core Principle
Prometheus is not a sysadmin; Prometheus is an analyst.
The model cannot interact with the host OS directly via shell. It can only pass a string of Python code to a dedicated, restricted worker process. The worker executes the code, returns the `stdout` (or the error trace), and immediately dies.
2. Architecture & Isolation (The Sandbox)
The sandbox must be impenetrable. We use a two-tier isolation strategy:

* Tier 1: The Subprocess (Always on):
   * The code runs in a separate `python` process, not the main PySide6 GUI thread.
   * No Network: The subprocess environment explicitly disables network access (using `unshare -n` on Linux, or blocking `socket`/`requests` in the restricted environment).
   * Time Limit: Hard kill after 5 seconds (prevents infinite loops).
   * Memory Limit: Capped at 512MB (prevents OOM crashes on the Pi).
   * Working Directory: `memory/sandbox/` (wiped before and after every run).
* Tier 2: Docker/Firejail (Optional, for maximum security):
   * If running on a Pi where Docker is installed, execute inside an Alpine Python container with `--network none`, `--memory="512m"`, and `--pids-limit 64`.
   * If Docker isn't present, fall back to Tier 1.

3. The Model Prompt (How Prometheus knows to use it)
We do not give Prometheus `import os` or `import sys` in the system prompt. We give it a predefined, safe standard library environment.
The Prompt Injection (Tool Definition):
json

```
{
  "name": "execute_python",
  "description": "Execute Python code to perform calculations, parse local data (CSV/JSON), or test logic. Do not attempt to read files outside the sandbox.",
  "parameters": {
    "type": "object",
    "properties": {
      "code": {
        "type": "string",
        "description": "The Python code to run."
      },
      "reasoning": {
        "type": "string",
        "description": "A brief explanation of what this code does, shown to the user before execution."
      }
    }
  }
}
```

4. The Execution Flow (User Experience)

1. Trigger: The user asks a computational question (e.g., "Based on my soil map and the weather normals, when is the best day to plant potatoes?"). The `intent_router.py` flags this as a `CODE_TASK`.
2. Generation: Prometheus writes the Python code and outputs the JSON tool call.
3. Pre-Flight Check: The UI intercepts the tool call. It displays a collapsible card in the chat:
🛠️ Prometheus wants to run code:
Reasoning: Calculating frost dates based on local weather patterns.
python

```
import json
import datetime
# ... code here ...
```

[ Run Code ] [ Cancel ]
(Note: If the user has "Auto-Run Sandbox" checked in Settings, this step is skipped, but the code is still displayed for 1.5 seconds before execution).
4. Execution: The `SandboxWorker` (a `QThread`) runs the code.
5. Result: The `stdout` is captured.
   * Success: Prometheus receives the output and answers the user. ("The optimal date is October 12th.")
   * Error: Prometheus receives the traceback and is allowed one auto-correction. ("I got a KeyError, let me try fixing that.") If it fails twice, it tells the user it couldn't compute it.

5. The Sandbox Python Environment
Prometheus can import the following safely:

* `math`, `statistics`, `datetime`, `json`, `csv`, `re`
* `pandas`, `numpy` (if installed in the environment, heavily useful for `soil_maps`)
* `sympy` (for algebraic derivation in the Training Path)

Prometheus cannot import:

* `os`, `sys`, `subprocess`, `socket`, `shutil`, `pathlib`
* Enforcement: The sandbox script injects a custom `__import__` hook that raises an `ImportError` if any blocked module is requested.

6. File I/O (The "Read-Only" Sandbox)
Prometheus cannot arbitrarily read the user's hard drive.
If the task requires a file (e.g., "Prometheus, analyze the personal_docs/medical_records.csv"), the host app copies that specific file into `memory/sandbox/input.csv` before execution.
Prometheus's code can only open `input.csv`. When the code finishes, the host app copies `output.csv` back to the user (if generated) and wipes the sandbox folder.
7. Failure Modes & Visibility

* Infinite Loop: Killed at 5 seconds. UI says: "The code took too long and was stopped."
* Out of Memory: Killed by the OS. UI says: "The code used too much memory and was stopped."
* Network Attempt: The `socket` import fails. Prometheus is told: "Network access is disabled in the sandbox."
* Destructive Intent: Even if the model tries to write `os.system("rm -rf /")`, the `os` import fails instantly, and the subprocess has no write access outside its temp folder.

8. What this Unlocks for Prometheus

1. Geospatial Math: Cross-referencing `soil_maps` with `weather_patterns` to give precise agricultural advice.
2. Radio/Solar Calculations: "Prometheus, calculate the optimal wire gauge for a 12V solar array running 15 meters to a 50W pump."
3. Data Parsing: Instantly parsing the massive CSVs from GeoNames or Wikipedia without blowing up the LLM context window.
4. Training Path Verification: If Prometheus needs to derive a physics formula, it can write a script to test its own math against the `scientific_reference` constants to verify it hasn't hallucinated.

Next Step:
Add `core/sandbox.py` to the `core/` directory. It will house the `SandboxWorker(QThread)`. Hook it into `main_window.py` via a new signal `run_sandboxed_code(str)`. Add a checkbox in Settings -> Model: "Allow Prometheus to write and test code (Sandboxed)".

## Follow-on notes (owner)

Here's how the use cases expand across the exact tabs you've already built:

1. The Farm Tab becomes a Precision Agriculture tool.
Instead of just saying "potatoes need well-drained soil," Prometheus can take the user's specific location, look at the soil_maps CSV and the weather_patterns data, write a script to cross-reference them, and say: "Based on your coordinates and the 10-year frost average, plant in the north field 14 days from now. The south field is too waterlogged based on the terrain height from the map."

2. The Electronics Tab becomes a Circuit Simulator.
Instead of just reciting Ohm's Law, it writes a script to simulate the voltage drop across a 15-meter run of wire for the user's specific solar setup. "If you use 12-gauge wire, you'll lose 8% of your power. Move the battery closer, or use 10-gauge."

3. The Navigate Tab becomes a Dead-Reckoning Engine.
If the user knows their starting coordinates, their compass bearing, their walking speed, and the time elapsed, Prometheus writes a script to calculate their exact current position, factoring in the terrain height from the map to adjust for elevation gain.

4. The Medical Tab becomes a Triage Calculator.
If the user inputs weight, age, and symptoms, Prometheus can use math to calculate precise pediatric dosages from the where_no_doctor PDFs (something a 4B model will almost always get wrong if it tries to do it in its head).

5. The Library Tab becomes a Data Miner.
If the user has 50,000 Wikipedia articles on wikipedia_full.sqlite, Prometheus doesn't need to read them all. It writes a SQL query, runs it in the sandbox, and finds the exact article that mentions "water purification" and "ceramic filter" in the same paragraph.

The real shift:
Right now, Prometheus is a retrieval system. It finds text and summarizes it.
With the sandbox, it becomes an agentic system. It finds text, writes a program to process it, runs the program, checks the result, and then talks to you.

---

The Router Acts as the Bouncer (Code Fast-Path)
Your `intent_router.py` already classifies messages into 10 intents. You add an 11th: `CODE_TASK`.
But you don't ask the LLM to figure this out. You use a regex/keyword fast-path in Python before the model even wakes up.

* Does the message contain math operators (`+`, `-`, `*`, `/`, `^`)?
* Does it contain words like "calculate," "simulate," "cross-reference," "parse," "script," or "algorithm"?
* Does it reference a file (`.csv`, `.json`)?

If the fast-path hits, then you route it to the Sandbox. If it doesn't, the model goes straight to the normal RAG path. Zero extra latency for normal chat.
2. The Explicit "Code Mode" Toggle
In the UI, next to the microphone and send buttons, you add a small `[ </> ]` icon.
When the user taps it, it turns amber. The input box placeholder changes to: "Write a script or ask Prometheus to solve a calculation…"
When that mode is active, the model knows it is expected to output a tool call. It skips the conversational fluff and goes straight to the code.
It's a deliberate, physical act by the user—exactly like the "Review" tab requiring a physical tap to confirm a memory.
3. The "Think It Through" Model Setting
You already have this in Settings → Model. Currently, it makes the speaker reason before answering.
You can tie the Sandbox to this. If "Think it through" is off, the model just answers. If it is on, the model is allowed to say: "Hold on, let me calculate that." and output a script.
This gives the user control over the trade-off between speed and depth.
4. The Prompt Discipline (The "Do Not Write Code" Rule)
For the standard chat, the system prompt must include a hard boundary:
"You are a helpful assistant. Do NOT write Python code or use the sandbox unless the user explicitly asks you to calculate something or use a tool. If they ask a normal question, answer it in plain text."
A 4B model is easily distracted. If it knows the sandbox exists, it will try to use it for everything ("How do I make soap?" -> writes a script to print the steps). The prompt has to actively forbid it.
5. The "Ask Before Running" Gate
Even if the model does decide to write code (because it thinks it's helping), your UI intercepts it.
The user sees the card:
🛠️ Prometheus wants to run code:
[ Run Code ] [ Cancel ]
If the user just wanted to know "what's 15% of 200," seeing a code block pop up with a Run button feels like overkill. They'll click Cancel, and the model will learn (via the next turn) to just answer directly.
The Result: A Dual-Mode App

* Default Mode (Fast): Conversational, retrieval-based, immediate. Answers "How do I purify water?" in 0.5 seconds.
* Agentic Mode (Deliberate): Triggered by the `</>` button, or by a computational keyword, or by "Think it through." Answers "Cross-reference my soil map with the weather patterns" in 3 seconds, because it took the time to write and run the script.
