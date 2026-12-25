#!/usr/bin/env python3
"""Era and AI-status labels must follow an item's date unless the operator
chose them: a post from 2024 must not enter the reference pool as
pre-ChatGPT human prose."""

from __future__ import annotations

import datetime as dt
import importlib

import pytest

from setec.core.era_labels import (
    parse_item_date, resolve_ai_status, resolve_era,
)

ACQUIRERS = (
    "acquire_blog", "acquire_blogger_takeout", "acquire_corpus_template",
    "acquire_courtlistener", "acquire_govinfo_chrg", "acquire_magazine",
    "acquire_openalex_core", "acquire_pdf_urls",
)


@pytest.mark.parametrize("date, era, status", [
    (dt.date(2022, 10, 31), "pre_chatgpt", "pre_ai_human"),
    (dt.date(2022, 11, 1), "pre_ai_widespread", "unknown"),
    (dt.date(2025, 3, 1), "post_ai_widespread", "unknown"),
    (None, "undated", "unknown"),
])
def test_labels_follow_the_date(date, era, status):
    assert resolve_era(date, None) == era
    assert resolve_ai_status(era) == status


@pytest.mark.parametrize("text, era", [
    ("2021", "pre_chatgpt"),
    (2022, "undated"),
    ("2023", "pre_ai_widespread"),
    ("2024", "undated"),
    ("2025", "post_ai_widespread"),
    ("2022-01", "pre_chatgpt"),
    ("2022-11", "pre_ai_widespread"),
    ("2022-01-01", "pre_chatgpt"),
])
def test_a_bare_year_must_fit_one_era(text, era):
    """A work dated 2022 may have appeared after ChatGPT did."""
    date = parse_item_date(text)
    assert resolve_era(date, None) == era
    assert resolve_era(date, "pre_chatgpt") == "pre_chatgpt"


def test_operator_choices_win():
    assert resolve_era(dt.date(2025, 3, 1), "pre_chatgpt") == "pre_chatgpt"
    assert resolve_ai_status("post_ai_widespread", "ai_assisted") == "ai_assisted"


@pytest.mark.parametrize("name", ACQUIRERS)
def test_no_acquirer_defaults_to_a_fixed_era(name):
    parser = importlib.import_module(name).build_arg_parser()
    assert parser.get_default("era") is None
