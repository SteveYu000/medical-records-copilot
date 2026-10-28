# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""Quote-aware source boundaries and conservative punctuation repairs."""

import re

QUOTE_PAIRS = {"“": "”", "‘": "’", "「": "」", "『": "』", '"': '"', "'": "'", "`": "`"}
COLON_COMMAS = re.compile(r"([：:])(?:[ \t\u3000]*[，,])+[ \t\u3000]*")
QUOTE_LINE_BREAK = re.compile(r"[ \t\u3000]*(?:\r?\n[ \t\u3000]*)+$")


def balanced_quote_spans(text: str) -> list[tuple[int, int]]:
    """Only matched quotation pairs protect a span; a missing quote cannot swallow later sentences."""
    stack: list[tuple[str, int]] = []
    spans = []
    escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        # Apostrophes inside English words are not quotation delimiters.
        if (char == "'" and 0 < index < len(text) - 1
                and all(c.isascii() and c.isalnum() for c in (text[index - 1], text[index + 1]))):
            continue
        if stack and char == stack[-1][0]:
            _, start = stack.pop()
            spans.append((start, index + 1))
        elif char in QUOTE_PAIRS:
            stack.append((QUOTE_PAIRS[char], index))
    return sorted(spans)


def sentence_spans(text: str):
    """Keep punctuation inside balanced quotations in its containing source sentence."""
    quoted_ends = dict(balanced_quote_spans(text))
    start = index = 0
    while index < len(text):
        if index in quoted_ends:
            index = quoted_ends[index]
            continue
        if text[index] in "。！？；\n":
            end = index if text[index] == "\n" else index + 1
            yield start, end
            start = index + 1
        index += 1
    if start < len(text):
        yield start, len(text)


def redundant_colon_commas(text: str):
    """Do not rewrite punctuation explicitly quoted as patient speech or literal text."""
    quotes = balanced_quote_spans(text)
    return [match for match in COLON_COMMAS.finditer(text)
            if not any(start <= match.start() < end for start, end in quotes)]


def clean_punctuation(text: str) -> str:
    # A closing quote pasted onto its own line belongs to the preceding quotation.
    breaks = []
    for start, end in balanced_quote_spans(text):
        match = QUOTE_LINE_BREAK.search(text, start + 1, end - 1)
        if match:
            breaks.append((match.start(), end - 1))
    for start, end in sorted(breaks, reverse=True):
        text = text[:start] + text[end:]
    for match in reversed(redundant_colon_commas(text)):
        text = text[:match.start()] + match.group(1) + text[match.end():]
    return text
