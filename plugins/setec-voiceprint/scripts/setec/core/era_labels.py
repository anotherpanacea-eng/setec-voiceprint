"""Shared era and AI-status labels for corpus acquirers.

An acquirer that stamps every item ``pre_chatgpt`` / ``pre_ai_human``
regardless of its date puts possibly AI-assisted writing into the human
reference pool with no warning. These helpers derive both labels from the
item's own date unless the operator chose them.
"""

from __future__ import annotations

import datetime as _dt

from setec.core.acquisition_core import era_from_date, parse_iso_date

ERA_CHOICES = (
    "pre_chatgpt", "pre_ai_widespread", "post_ai_widespread", "undated",
)

ERA_HELP = (
    "Era label for every acquired item. Omit it to derive the era from each "
    "item's date (an item with no date, or only a year that spans two eras, "
    "is labeled 'undated')."
)


class YearOnlyDate(_dt.date):
    """January 1 standing in for a date known only to the year."""


def parse_item_date(text: str | int | None) -> _dt.date | None:
    """``parse_iso_date``, but a bare year stays marked as only a year."""
    date = parse_iso_date(text)
    if date is not None and str(text).strip() == f"{date.year:04d}":
        return YearOnlyDate(date.year, date.month, date.day)
    return date


def resolve_era(date: _dt.date | None, era: str | None) -> str:
    """Return the operator's era if one was given, else the date's era.

    A year that spans two eras (2022, 2024) supports neither, so an item
    dated only to that year is ``undated``. A year and month is enough:
    every era starts on the first of a month."""
    if era is not None:
        return era
    if isinstance(date, YearOnlyDate):
        first = era_from_date(date)
        last = era_from_date(_dt.date(date.year, 12, 31))
        return first if first == last else era_from_date(None)
    return era_from_date(date)


def resolve_ai_status(era: str, ai_status: str | None = None) -> str:
    """Return the operator's status if given, else one the era supports.

    Only ``pre_chatgpt`` supports ``pre_ai_human``, which the claim license
    defines as human prose from before November 2022. Later and undated
    items are ``unknown``: nobody has established who or what wrote them.
    """
    if ai_status is not None:
        return ai_status
    return "pre_ai_human" if era == "pre_chatgpt" else "unknown"
