"""Resolve the table area from explicit transcript markers, never model guesses."""

import re
import unicodedata

_NUMBER_WORD = r"(?:um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove|dez|onze|doze|treze|catorze|quatorze|quinze|dezesseis|dezessete|dezoito|dezenove|vinte|trinta|quarenta|cinquenta|sessenta|setenta|oitenta|noventa|cem|cento)"
_NUMBER = rf"(?:[0-9]+|{_NUMBER_WORD}(?:\s+e\s+{_NUMBER_WORD})*)"
_EXTERNAL = re.compile(
    rf"\b(?:r\s*(?=[0-9]){_NUMBER}|(?:r|erre)\s+{_NUMBER})\b"
    r"|\bmesa\s+(?:externa|de\s+fora)\b"
    rf"|\bmesa\s+{_NUMBER}\s+(?:externa|de\s+fora)\b"
)
_INTERNAL = re.compile(
    rf"\bmesa\s+interna\b|\bmesa\s+{_NUMBER}\s+interna\b"
)
_NEGATION = re.compile(
    r"\b(?:nao|sem)\s+(?:(?:e|eh|a|na|da|mesa|area|ser|uma)\s+)*$"
)


def resolve_table_area(text: str) -> bool | None:
    """Return outside/internal; None means conflicting or negated area evidence."""
    normalized = "".join(
        char for char in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(char)
    )
    external = list(_EXTERNAL.finditer(normalized))
    internal = list(_INTERNAL.finditer(normalized))
    if external and internal:
        return None
    # Negation near a table-area marker needs clarification, not a guessed area.
    for marker in external + internal:
        prefix = normalized[max(0, marker.start() - 24):marker.start()]
        clause = re.split(r"[,.!?;]", prefix)[-1]
        if _NEGATION.search(clause):
            return None
    if not external and re.search(r"\b(?:externa|erre)\b|\bde\s+fora\b", normalized):
        return None
    return bool(external)
