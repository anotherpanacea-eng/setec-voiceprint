"""Shared era and AI-status labels for corpus acquirers.

An acquirer that stamps every item ``pre_chatgpt`` / ``pre_ai_human``
regardless of its date puts possibly AI-assisted writing into the human
reference pool with no warning. These helpers derive both labels from the
item's own date unless the operator chose them.
"""

from __future__ import annotations

import datetime as _dt

from setec.core.acquisition_core import era_from_date

ERA_CHOICES = (
    "pre_chatgpt", "pre_ai_widespread", "post_ai_widespread", "undated",
)

ERA_HELP = (
    "Era label for every acquired item. Omit it to derive the era from each "
    "item's date (undated items are labeled 'undated')."
)


def resolve_era(date: _dt.date | None, era: str | None) -> str:
    """Return the operator's era if one was given, else the date's era."""
    return era if era is not None else era_from_date(date)


def resolve_ai_status(era: str, ai_status: str | None = None) -> str:
    """Return the operator's status if given, else one the era supports.

    Only ``pre_chatgpt`` supports ``pre_ai_human``, which the claim license
    defines as human prose from before November 2022. Later and undated
    items are ``unknown``: nobody has established who or what wrote them.
    """
    if ai_status is not None:
        return ai_status
    return "pre_ai_human" if era == "pre_chatgpt" else "unknown"
