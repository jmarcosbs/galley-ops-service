"""Normalize presentation differences only; preserve item IDs and quantities."""

import json


def _normalize(value):
    if isinstance(value, dict):
        return {
            k: (
                v.strip().casefold()
                if k in {"note", "general_note"} and isinstance(v, str)
                else _normalize(v)
            )
            for k, v in value.items()
        }
    if isinstance(value, list):
        return sorted(
            (_normalize(v) for v in value), key=lambda v: json.dumps(v, sort_keys=True)
        )
    return value


def matches_expected(actual: dict, expected: dict) -> bool:
    return all(_normalize(actual.get(k)) == _normalize(v) for k, v in expected.items())
