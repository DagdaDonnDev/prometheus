"""
Wikipedia markup → plain text. Shared by the Simple English extractor
(tools/ingest.py) and the full English builder (core/library/wiki_full.py).

Templates are removed innermost-first with a regex loop (C speed) instead of
walking the text a character at a time — that matters for a million articles.
"""

import html
import re

# Sections that are lists of links and sources, not article text
_TAIL = re.compile(
    r"^==+\s*(References|External links|See also|Further reading|Notes|Footnotes|"
    r"Bibliography|Sources|Citations|Notes and references|Works cited)\s*==+\s*$",
    re.I | re.M)
_INNER_TEMPLATE = re.compile(r"\{\{[^{}]*\}\}")
_INNER_TABLE = re.compile(r"\{\|[^{}]*?\|\}", re.S)
_INNER_LINK = re.compile(r"\[\[([^\[\]]*)\]\]")
_NOT_TEXT = re.compile(r"^\s*(file|image|category|media)\s*:", re.I)

# Templates whose words are part of the sentence (the rest are boxes, notes,
# citations — dropped). Checked on the real dump: without these, "1809–1865"
# came out as "1809April", "100 °C" vanished.
_DASHES = re.compile(r"\{\{\s*(?:snd|spnd|sndash|spaced ndash|spaced en dash|ndash|mdash|"
                     r"dash|en dash|em dash)\s*\}\}", re.I)
_SPACE = re.compile(r"\{\{\s*(?:nbsp|thinsp|sp)\s*\}\}", re.I)
_CONVERT = re.compile(r"\{\{\s*(?:convert|cvt)\s*\|\s*([-\d.,/]+)\s*\|\s*"
                      r"(?:(?:-|–|to|and|or|by|x|\+|±)\s*\|\s*([-\d.,/]+)\s*\|\s*)?([^|{}]+)[^{}]*\}\}", re.I)
_KEEP_LAST = re.compile(r"\{\{\s*(?:lang|transl|transliteration)\s*\|[^{}]*?\|\s*([^|{}=]+?)\s*\}\}", re.I)
_KEEP_FIRST = re.compile(r"\{\{\s*(?:nowrap|nobr|small|smaller|big|nobold|noitalic|sic|smallcaps|"
                         r"abbr|linktext|text|em|var|mvar|math|sub|sup|ill|interlanguage link)"
                         r"\s*\|\s*([^|{}=]+?)\s*(?:\|[^{}]*)?\}\}", re.I)
_OTHER_LANGUAGE = re.compile(r"^[a-z]{2,3}(?:-[a-z]{2,8})?:[^|]*$")      # [[fr:Anarchisme]]
_EMPTY_PARENS = re.compile(r"\(\s*(?:[;,:]\s*)*\)")


def _link_text(m) -> str:
    """[[Target|shown words]] → shown words; files, images, categories → nothing."""
    inner = m.group(1)
    if _NOT_TEXT.match(inner) or _OTHER_LANGUAGE.match(inner):
        return ""
    return inner.rsplit("|", 1)[-1] if "|" in inner else inner


def clean_wikitext(text: str, cut_tail: bool = False, max_words: int = 0) -> str:
    """
    Step 1: references, comments, picture galleries (before tags go, or
            citation text and file names leak in)
    Step 2: the templates that are words (dashes, spaces, {{convert|100|C}} →
            "100 C", {{lang|el|…}}, {{nowrap|…}}); then every other template
            {{…}} and table {|…|}, innermost first, nested any depth
    Step 3: links innermost first → their text; files, images, categories,
            other-language links → nothing; external links
    Step 4: leftover HTML tags and table lines; &nbsp; and other entities;
            "( ; )" left where a pronunciation was; ":" indents
    Step 5: headings and bold/italic markup (keep the words)
    Step 6: whitespace; optionally cut the reference sections and long tails
    """
    if cut_tail:
        m = _TAIL.search(text)
        if m:
            text = text[:m.start()]

    # Step 1
    text = re.sub(r"<ref[^>]*/>", "", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    # Picture galleries, image maps, charts: file names and captions, no prose
    text = re.sub(r"<(gallery|imagemap|timeline|graph|mapframe|score)\b[^>]*>.*?</\1\s*>", "",
                  text, flags=re.S | re.I)

    # Step 2 (the few templates that are words first: dashes, spaces, units, names)
    text = _DASHES.sub(" – ", text)
    text = _SPACE.sub(" ", text)
    text = _CONVERT.sub(lambda m: f"{m.group(1)}–{m.group(2)} {m.group(3).strip()}" if m.group(2)
                        else f"{m.group(1)} {m.group(3).strip()}", text)
    for _ in range(3):
        text = _KEEP_LAST.sub(r"\1", text)
        text = _KEEP_FIRST.sub(r"\1", text)
    for _ in range(12):
        new = _INNER_TEMPLATE.sub("", text)
        if new == text:
            break
        text = new
    text = text.replace("{{", "").replace("}}", "")
    for _ in range(6):
        new = _INNER_TABLE.sub("", text)
        if new == text:
            break
        text = new

    # Step 3 — innermost links first, so a picture whose caption has links in
    # it ([[File:x.jpg|thumb|A map of [[Greenland]]…]]) goes whole; it left
    # "…of Greenland.]]" behind before
    for _ in range(6):
        new = _INNER_LINK.sub(_link_text, text)
        if new == text:
            break
        text = new
    text = re.sub(r"\[https?://\S+\s+([^\]]+)\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\]", "", text)

    # Step 4
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"^\s*[|!].*$", "", text, flags=re.M)
    text = re.sub(r"^\s*\{\|.*$", "", text, flags=re.M)
    text = re.sub(r"^\s*\|\}.*$", "", text, flags=re.M)
    text = html.unescape(html.unescape(text)).replace("\xa0", " ")   # &amp;nbsp; → &nbsp; → space
    text = _EMPTY_PARENS.sub("", text)                    # "Anarchism ( ; ) is" (pronunciations gone)
    text = re.sub(r"^\s*:+\s*", "", text, flags=re.M)     # indented lines keep their words
    text = re.sub(r" +([,.;:])", r"\1", text)

    # Step 5
    text = re.sub(r"={2,}([^=]+)={2,}", r"\1", text)
    text = re.sub(r"'{2,}", "", text)

    # Step 6
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text).strip()
    if max_words:
        words = text.split(" ")
        if len(words) > max_words:
            text = " ".join(words[:max_words]) + " …"
    return text


def title_key(title: str) -> str:
    """
    The lookup key for a title — the same as the extracted file names, lower
    case ("Inception (film)" → "inception_film", "BT-7274" → "bt-7274").
    """
    t = title.replace("_", " ")
    t = re.sub(r"[^\w\s-]", "", t)
    return re.sub(r"\s+", "_", t.strip())[:100].lower()
