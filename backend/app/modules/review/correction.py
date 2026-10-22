# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

from typing import Protocol


class CorrectionProvider(Protocol):
    def suggest(self, text: str) -> list[dict]: ...


class GlossaryCorrection:
    """Small deterministic demonstration glossary. Suggestions never replace ASR text."""
    terms = {"血氧饱和渡": "血氧饱和度", "阿莫细林": "阿莫西林"}

    def suggest(self, text):
        suggestions = []
        for original, replacement in self.terms.items():
            offset = 0
            while (start := text.find(original, offset)) >= 0:
                suggestions.append({"original": original, "replacement": replacement, "start": start,
                                    "end": start + len(original), "basis": "测试术语词典 v1，需医生核对"})
                offset = start + len(original)
        return suggestions
