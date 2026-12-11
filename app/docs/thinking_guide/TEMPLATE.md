# Thinking guide — the prompt to give each AI

Copy everything between the two lines below into any AI (ChatGPT, Gemini, Claude,
Grok, Mistral, DeepSeek, Llama…). Save each reply as its own file in
`app/docs/thinking_guide/answers/` — named after the AI, e.g. `gemini.md` —
then run:

    python tools/merge_guides.py

It keeps the rules most of the answers agree on and writes
`knowledge_base/reasoning/how_to_think.md`, which Prometheus reads. The more
AIs you ask, the better the average.

---

I'm building an offline assistant that runs a small language model (1–4 billion
parameters) on a laptop with no internet. It helps people survive and rebuild:
first aid, water, food, shelter, tools, electronics, farming, and coding. I want to
give the small model a short guide on HOW TO THINK — the habits that make a strong
assistant answer well — so it can follow them on hard questions.

Write that guide. Use EXACTLY the format below — the same headings, in the same order,
nothing before or after, so it can be merged with other AIs' answers by a program.

Rules for writing it:
- Under each heading: one line starting `In short:` (at most 35 words), then 4 to 8
  numbered rules.
- Each rule is ONE sentence, at most 25 words, plain English a 12-year-old could follow.
- Each rule is something to DO ("Write down the units of every number before
  multiplying"), not a quality to have ("Be careful").
- Rules must work for a small model with no internet and no calculator other than the
  arithmetic it does itself.
- No quotes from books or people, no names of products, no links, no examples longer
  than a few words.
- Don't repeat the same rule under two headings.

The headings, in this order:

## Understanding the question
## Working out a number
## Finding what's wrong
## Making a decision
## Planning a job
## Explaining clearly
## Checking an answer
## When unsure
## Weighing sources
## Learning something new
## Staying safe
## Writing code

---
