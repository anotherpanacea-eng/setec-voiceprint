#!/usr/bin/env python3
"""acquire_mirrulations.py — regulatory comments via the Mirrulations S3 mirror.

Acquires substantive regulatory comments into the ``regulatory_comment``
population baseline. Mirrulations is the public AWS Open Data mirror of
regulations.gov; it has pre-extracted the text of comment PDF attachments to
``.txt`` in its S3 bucket. Filtering to the extracted-text ``.txt`` drops the
one-line web-form comments (no attachment, so no extracted text), but an
attachment is not always an organizational letter. Two content filters run
on the extracted text before preprocessing:

  ``email-wrapper``             a forwarded web-form email at the top: an
                                Outlook-style From:/Sent: header block (with
                                or without addresses), or From: and To:
                                lines that both carry an address —
                                typically a private individual's name and
                                address.
  ``likely-prior-publication``  an attached prior publication (white paper,
                                journal article) rather than a comment: two
                                or more publication signals (copyright, DOI,
                                ISBN/ISSN, Abstract / References headings in
                                any case, "white paper" label, journal
                                volume) and no comment-letter marker (docket,
                                proposed rule, salutation, "To Whom It May
                                Concern") in the opening. Some attachments
                                give themselves away whatever words they use:
                                a printed web page, a press release, a journal
                                article's review dates, a newsletter, a fact
                                sheet, a slide deck, or a memorandum filed to
                                another docket.

A fax cover sheet (a page count "including cover" and a fax machine's page
stamp) counts as an ``email-wrapper``.

Both skip by default and are counted under ``skipped_filtered`` with those
reason codes; ``--flagged-content keep`` keeps them and lists the flags in
the sidecar's ``content_flags`` instead. The pdfminer text is hard-wrapped,
so it is reflowed into blank-line paragraphs before preprocessing
(``acquisition_core.reflow_hard_wraps``); the sidecar records
``paragraph_qc`` counts and ``cleaning``: the over-cleaning guard's
policy, the words before and after the reflow and the words it removed
(dropped number lines and rejoined hyphenations, counted as furniture). If
the reflow removes more than ``acquisition_core.MAX_CLEANING_LOSS`` (40%)
of the words, leaves none, or leaves no substantive paragraph of the
comment, the comment is skipped as ``over-cleaned``, named on stderr with
its loss, and the run exits 1. An object whose key is already the
``source_url`` of a sidecar in the output directory with a ``cleaning``
record under the current policy, and with text that still matches the
sidecar's hash, is skipped as ``duplicate-source`` before it is read. A
missing manifest entry for it is written back first only if the stored
comment passes this run's checks: in standard mode a verified receipt for
the key, the date_written this run would derive (none in off mode), the
era, any content flags an earlier ``keep`` run recorded, and
``--min-words``. Otherwise it is skipped as ``restore-refused``. A copy
written before the guard is read and checked again. An object read again
replaces the old copy's manifest row for this output directory; the old
copy's files stay where they are.

Acquisition is: list the extracted-text keys for operator-chosen dockets ->
read each ``.txt`` -> pipeline. No PDF parsing, no API key (anonymous public
bucket: ``aws s3 ls --no-sign-request s3://mirrulations/``).

Quality / impurity: exact-hash dedup (built into the pipeline) removes
identical form letters. Near-duplicate (>80%-similar) campaign variants are
NOT removed in v1 — an LSH near-dup pass is a flagged follow-up; the run
summary's duplicate count understates campaign text accordingly. Regulatory
comments are the highest AI-contamination genre post-2022, so pick pre-2020
dockets (the temporal cut rides on docket selection + ``--era``).

Bucket layout (verified 2026-06-11 against the live bucket): the top level is
``raw-data/`` and ``derived-data/``. ``raw-data/`` holds per-comment JSON
metadata and binary attachments; the pre-extracted text lives under ``derived-data/`` at
``derived-data/<AGENCY>/<DOCKET>/mirrulations/extracted_txt/
comments_extracted_text/<engine>/<comment>_extracted.txt``. So ``--prefix``
must be rooted at ``derived-data/`` -- a bare-agency or ``raw-data/`` prefix
lists no extracted text and acquires nothing. The default
``--text-key-pattern`` matches these keys; still verify hit counts with
``--dry-run`` before a bulk pull (see references/acquire-corpus-pattern.md).
The opt-in --metadata-mode standard verifies the comment JSON/attachment
join and records source dates in the private sidecar; off is the default.
In standard mode the manifest ``date_written`` is the agency **received**
date (``receiveDate``), falling back to the **posted** date when received
is missing or invalid; ``--date-written-from posted`` uses the posted date
only and ``none`` keeps it absent. The calendar day is taken in the
timestamp's own UTC offset. The sidecar's ``date_written_basis`` names the
field used. This is the latest date by which the comment existed, not a
proven composition date (the receipt keeps ``authored_date_proven: false``).
A date in a later era than ``--era`` (a 2023 receipt on an old docket under
the default ``pre_chatgpt``) would contradict the manifest's era, so that
comment is skipped as ``era-date-conflict``. Off mode has no metadata and
leaves ``date_written`` absent; it refuses ``--date-written-from``. See
references/mirrulations-metadata-provenance.md.

Privacy: output goes under ``ai-prose-baselines-private/impostors/<register>/
<persona>/`` and the privacy guard refuses paths outside any directory named
``ai-prose-baselines-private``.

Usage:

    python3 scripts/acquire_mirrulations.py \\
        --prefix derived-data/EPA/EPA-HQ-OAR-2013-0602 \\
        --persona mirrulations \\
        --impostor-for argscope_regulatory_comment \\
        --register regulatory_comment \\
        --consent-status public_record \\
        --era pre_chatgpt \\
        --min-words 1000 --max-items 500

See ``internal/SPEC_acquire_mirrulations.md`` for design context.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional


from setec.core import acquisition_core as ac  # noqa: E402

TASK_SURFACE = "voice_coherence_acquisition"
TOOL_NAME = "acquire_mirrulations"
# 1.3: reflowed text (content hashes differ from 1.2 for the same object),
# content filters, and standard-mode date_written.
# 1.4: page-seam reflow, control characters and unmapped glyphs stripped,
# cover-sheet and email-client wrappers and more attached publications skipped.
# 1.5: fax cover sheets, printed web pages, press releases, newsletters, fact
# sheets, slide decks, journal review dates and other dockets' memos skipped.
SCRAPER_VERSION = "1.5"

METADATA_MAX_BYTES = 2 * 1024 * 1024
_METADATA_REASONS = frozenset({
    "metadata-unsupported-key", "metadata-missing", "metadata-transport",
    "metadata-too-large", "metadata-invalid-json", "metadata-invalid-schema",
    "metadata-identity-mismatch", "metadata-attachment-mismatch",
    "metadata-attachment-ambiguous", "metadata-custody-mismatch",
})

DEFAULT_BUCKET = "mirrulations"
DEFAULT_REGION = "us-east-1"
# Extracted comment-attachment text keys. Tolerant default; the operator
# verifies / tunes against the live bucket with --dry-run.
DEFAULT_TEXT_KEY_PATTERN = r"extracted.*\.txt$"
DEFAULT_AUTHOR = "Regulatory Commenter"
# The manifest's AI-era bands in time order (acquisition_core.era_from_date).
# "undated" makes no era claim, so no date can contradict it.
_ERA_ORDER = ("pre_chatgpt", "pre_ai_widespread", "post_ai_widespread")


# ---- Object store (the S3 analogue of Fetcher/FixtureFetcher) -----


class MetadataSkip(Exception):
    """A fixed, prose-free reason to skip one standard-mode item."""

    def __init__(self, reason: str) -> None:
        if reason not in _METADATA_REASONS:
            raise ValueError("invalid metadata skip reason")
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class MetadataRead:
    status: str  # ok, missing, transport, too_large
    data: bytes | None = None


@dataclass
class MetadataReceipt:
    stage: str  # fetched, processed
    locator: str
    bucket: str
    mode: str
    decoded_body_sha256: str
    raw_text_sha256: str
    raw_text_bytes: int
    source_metadata: dict[str, Any]
    source_metadata_sha256: str = ""
    piece_source_url: str | None = None
    piece_content_hash: str | None = None


def _read_metadata_body(body: Any) -> MetadataRead:
    """Read through short chunks and detect one byte beyond the 2 MiB limit."""
    chunks: list[bytes] = []
    total = 0
    try:
        while total <= METADATA_MAX_BYTES:
            chunk = body.read(METADATA_MAX_BYTES + 1 - total)
            if not isinstance(chunk, bytes):
                return MetadataRead("transport")
            if not chunk:
                break
            total += len(chunk)
            if total > METADATA_MAX_BYTES:
                return MetadataRead("too_large")
            chunks.append(chunk)
        return MetadataRead("ok", b"".join(chunks))
    except Exception:
        return MetadataRead("transport")
    finally:
        try:
            body.close()
        except Exception:
            pass


class ObjectStore:
    """Abstract key/value object store. Tests use ``FixtureObjectStore``;
    production uses the boto3-backed store from ``make_s3_store``."""

    def list_keys(self, prefix: str) -> Iterator[str]:  # pragma: no cover
        raise NotImplementedError

    def get_bytes(self, key: str) -> bytes | None:  # pragma: no cover
        raise NotImplementedError

    def get_metadata(self, key: str) -> MetadataRead:  # pragma: no cover
        raise NotImplementedError


class FixtureObjectStore(ObjectStore):
    """In-memory store backed by a ``{key: bytes}`` dict (no network)."""

    def __init__(
        self, objects: dict[str, bytes],
        metadata_outcomes: dict[str, MetadataRead] | None = None,
    ) -> None:
        self.objects = dict(objects)
        self.metadata_outcomes = dict(metadata_outcomes or {})
        self.listed_prefixes: list[str] = []
        self.got_keys: list[str] = []
        self.metadata_got_keys: list[str] = []

    def list_keys(self, prefix: str) -> Iterator[str]:
        self.listed_prefixes.append(prefix)
        for key in sorted(self.objects):
            if key.startswith(prefix):
                yield key

    def get_bytes(self, key: str) -> bytes | None:
        self.got_keys.append(key)
        return self.objects.get(key)

    def get_metadata(self, key: str) -> MetadataRead:
        self.metadata_got_keys.append(key)
        if key in self.metadata_outcomes:
            return self.metadata_outcomes[key]
        data = self.objects.get(key)
        if data is None:
            return MetadataRead("missing")
        if len(data) > METADATA_MAX_BYTES:
            return MetadataRead("too_large")
        return MetadataRead("ok", data)


def make_s3_store(
    bucket: str = DEFAULT_BUCKET, region: str = DEFAULT_REGION,
) -> ObjectStore:
    """Construct an anonymous (unsigned) boto3-backed S3 store.

    Imported lazily so scripts/tests that don't hit S3 run without boto3.
    Anonymous access matches the public Mirrulations Open Data bucket.
    """
    try:
        import boto3  # type: ignore
        from botocore import UNSIGNED  # type: ignore
        from botocore.config import Config  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "boto3 is not installed. Install acquisition dependencies with: "
            "pip install -r requirements-acquisition.txt"
        ) from e

    client = boto3.client(
        "s3", region_name=region, config=Config(signature_version=UNSIGNED),
    )
    metadata_client = None

    class S3ObjectStore(ObjectStore):
        def list_keys(self, prefix: str) -> Iterator[str]:
            paginator = client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
                for obj in page.get("Contents", []) or []:
                    yield obj["Key"]

        def get_bytes(self, key: str) -> bytes | None:
            try:
                resp = client.get_object(Bucket=bucket, Key=key)
                return resp["Body"].read()
            except Exception as exc:
                sys.stderr.write(f"  s3 get error {key}: {exc}\n")
                return None

        def get_metadata(self, key: str) -> MetadataRead:
            nonlocal metadata_client
            try:
                if metadata_client is None:
                    metadata_client = boto3.client(
                        "s3", region_name=region,
                        config=Config(
                            signature_version=UNSIGNED,
                            connect_timeout=10,
                            read_timeout=25,
                            retries={"total_max_attempts": 2},
                        ),
                    )
                resp = metadata_client.get_object(Bucket=bucket, Key=key)
            except Exception as exc:
                response = getattr(exc, "response", None)
                error = response.get("Error") if isinstance(response, dict) else None
                if isinstance(error, dict) and error.get("Code") in {
                    "NoSuchKey", "404",
                }:
                    return MetadataRead("missing")
                return MetadataRead("transport")
            if not isinstance(resp, dict):
                return MetadataRead("transport")
            body = resp.get("Body")
            if body is None:
                return MetadataRead("transport")
            content_length = resp.get("ContentLength")
            if isinstance(content_length, int) and content_length > METADATA_MAX_BYTES:
                try:
                    return MetadataRead("too_large")
                finally:
                    try:
                        body.close()
                    except Exception:
                        pass
            return _read_metadata_body(body)

    return S3ObjectStore()


@dataclass
class ItemMeta:
    """One extracted-comment-text object discovered in the bucket."""
    locator: str          # S3 key
    title: str = ""
    metadata_receipt: MetadataReceipt | None = field(
        default=None, repr=False, compare=False,
    )
    # Content-filter flags kept under --flagged-content keep (sidecar only).
    content_flags: list[str] = field(default_factory=list, compare=False)
    # The sidecar's ``cleaning`` record (acquisition_core.cleaning_record).
    cleaning: dict[str, Any] | None = field(default=None, compare=False)


@dataclass
class ProcessOptions:
    persona: str
    author: str
    impostor_for: list[str]
    register: str
    register_match: str
    topic_match: str
    consent_status: str
    era: str
    bucket: str
    metadata_mode: str
    prefixes: list[str]
    text_key_re: re.Pattern[str]
    output_dir: Path
    manifest_path: Path
    max_items: int
    min_words: int
    dry_run: bool
    allow_non_prose: bool
    strip_rules: str | None
    strip_aggressive: bool
    acquired_via: str
    language_status: str = "unknown"
    date_written_from: str = "received"   # received | posted | none
    flagged_content: str = "skip"         # skip | keep


# ---- Bounded metadata join ----------------------------------------

_AGENCY_RE = re.compile(r"[A-Z][A-Z0-9]*")
_DOCKET_TAIL_RE = re.compile(r"[A-Z0-9]+(?:-[A-Z0-9]+)*")
_ENGINE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_TEXT_NAME_RE = re.compile(
    r"(?P<comment>[^/]+)_attachment_(?P<number>[1-9][0-9]*)_extracted\.txt"
)
_TIMESTAMP_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.[0-9]+)?)?"
    r"(?:Z|[+-][0-9]{2}(?::?[0-9]{2}(?::?[0-9]{2}(?:\.[0-9]+)?)?)?)"
)


def _standard_metadata_key(text_key: str) -> tuple[str, str, str, int, str]:
    if not isinstance(text_key, str):
        raise MetadataSkip("metadata-unsupported-key")
    parts = text_key.split("/")
    if len(parts) != 8 or parts[:1] != ["derived-data"] or parts[3:6] != [
        "mirrulations", "extracted_txt", "comments_extracted_text",
    ]:
        raise MetadataSkip("metadata-unsupported-key")
    agency, docket, engine, name = parts[1], parts[2], parts[6], parts[7]
    if not (
        _AGENCY_RE.fullmatch(agency)
        and docket.startswith(agency + "-")
        and _DOCKET_TAIL_RE.fullmatch(docket[len(agency) + 1:])
        and _ENGINE_RE.fullmatch(engine)
    ):
        raise MetadataSkip("metadata-unsupported-key")
    match = _TEXT_NAME_RE.fullmatch(name)
    if match is None:
        raise MetadataSkip("metadata-unsupported-key")
    comment = match.group("comment")
    suffix = comment[len(docket) + 1:] if comment.startswith(docket + "-") else ""
    if not re.fullmatch(r"[0-9]+", suffix):
        raise MetadataSkip("metadata-unsupported-key")
    if len(match.group("number")) > 18:
        raise MetadataSkip("metadata-unsupported-key")
    number = int(match.group("number"))
    metadata_key = (
        f"raw-data/{agency}/{docket}/text-{docket}/comments/{comment}.json"
    )
    return metadata_key, docket, comment, number, (
        f"https://downloads.regulations.gov/{comment}/attachment_{number}.pdf"
    )


def _reported_timestamp(value: Any) -> dict[str, str | None]:
    if value is None:
        return {"status": "missing", "value": None}
    if not isinstance(value, str) or _TIMESTAMP_RE.fullmatch(value) is None:
        return {"status": "invalid", "value": None}
    try:
        parsed = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return {"status": "invalid", "value": None}
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return {"status": "invalid", "value": None}
    return {"status": "valid", "value": value}


def _source_metadata(
    text_key: str, text_bytes: bytes, options: ProcessOptions,
    store: ObjectStore,
) -> dict[str, Any]:
    metadata_key, docket, comment, number, expected_url = (
        _standard_metadata_key(text_key)
    )
    try:
        result = store.get_metadata(metadata_key)
    except Exception:
        raise MetadataSkip("metadata-transport") from None
    if not isinstance(result, MetadataRead):
        raise MetadataSkip("metadata-transport")
    if result.status != "ok":
        reason = {
            "missing": "metadata-missing",
            "too_large": "metadata-too-large",
            "transport": "metadata-transport",
        }.get(result.status, "metadata-transport")
        raise MetadataSkip(reason)
    data = result.data
    if not isinstance(data, bytes):
        raise MetadataSkip("metadata-transport")
    if len(data) > METADATA_MAX_BYTES:
        raise MetadataSkip("metadata-too-large")
    try:
        payload = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise MetadataSkip("metadata-invalid-json") from None
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise MetadataSkip("metadata-invalid-schema")
    obj = payload["data"]
    attrs = obj.get("attributes")
    if not isinstance(attrs, dict) or not all(
        isinstance(obj.get(field), str) for field in ("id", "type")
    ):
        raise MetadataSkip("metadata-invalid-schema")
    if (
        obj["id"] != comment or obj["type"] != "comments"
        or attrs.get("docketId") != docket
    ):
        raise MetadataSkip("metadata-identity-mismatch")

    relationships = obj.get("relationships", {})
    if not isinstance(relationships, dict):
        raise MetadataSkip("metadata-invalid-schema")
    attachment_rel = relationships.get("attachments", {})
    if not isinstance(attachment_rel, dict):
        raise MetadataSkip("metadata-invalid-schema")
    related = attachment_rel.get("data", [])
    included = payload.get("included", [])
    if not isinstance(related, list) or not isinstance(included, list):
        raise MetadataSkip("metadata-invalid-schema")
    related_ids: set[str] = set()
    for relation in related:
        if not isinstance(relation, dict):
            raise MetadataSkip("metadata-invalid-schema")
        if relation.get("type") != "attachments":
            continue
        ident = relation.get("id")
        if not isinstance(ident, str) or not ident:
            raise MetadataSkip("metadata-invalid-schema")
        if ident in related_ids:
            raise MetadataSkip("metadata-attachment-ambiguous")
        related_ids.add(ident)
    seen_included: set[str] = set()
    matches: list[tuple[str, dict[str, Any]]] = []
    for attachment in included:
        if not isinstance(attachment, dict):
            raise MetadataSkip("metadata-invalid-schema")
        if attachment.get("type") != "attachments":
            continue
        ident = attachment.get("id")
        if not isinstance(ident, str):
            raise MetadataSkip("metadata-invalid-schema")
        if ident not in related_ids:
            continue
        if ident in seen_included:
            raise MetadataSkip("metadata-attachment-ambiguous")
        seen_included.add(ident)
        attachment_attrs = attachment.get("attributes")
        if not isinstance(attachment_attrs, dict):
            raise MetadataSkip("metadata-invalid-schema")
        formats = attachment_attrs.get("fileFormats", [])
        if not isinstance(formats, list):
            raise MetadataSkip("metadata-invalid-schema")
        for entry in formats:
            if not isinstance(entry, dict):
                raise MetadataSkip("metadata-invalid-schema")
            if entry.get("format") == "pdf" and entry.get("fileUrl") == expected_url:
                matches.append((ident, attachment_attrs))
    if not matches:
        raise MetadataSkip("metadata-attachment-mismatch")
    if len(matches) != 1:
        raise MetadataSkip("metadata-attachment-ambiguous")
    attachment_id, attachment_attrs = matches[0]
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", attachment_id) is None:
        raise MetadataSkip("metadata-invalid-schema")
    dates = {
        "received": _reported_timestamp(attrs.get("receiveDate")),
        "posted": _reported_timestamp(attrs.get("postedDate")),
        "postmark": _reported_timestamp(attrs.get("postmarkDate")),
        "comment_modified": _reported_timestamp(attrs.get("modifyDate")),
        "attachment_modified": _reported_timestamp(
            attachment_attrs.get("modifyDate")
        ),
    }
    return {
        "schema": "setec.mirrulations_source_metadata.v1",
        "status": "binding_verified",
        "bucket": options.bucket,
        "text_object_key": text_key,
        "text_object_sha256": hashlib.sha256(text_bytes).hexdigest(),
        "text_object_bytes": len(text_bytes),
        "metadata_object_key": metadata_key,
        "metadata_object_sha256": hashlib.sha256(data).hexdigest(),
        "metadata_object_bytes": len(data),
        "comment_id": comment,
        "docket_id": docket,
        "attachment_number": number,
        "attachment_relationship_id": attachment_id,
        "attachment_pdf_file_url": expected_url,
        "retrieved_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "reported_dates": dates,
        "authored_date_proven": False,
        "historical_text_bytes_proven": False,
    }


def date_written_from_metadata(
    source_metadata: dict[str, Any], preference: str,
) -> tuple[_dt.date | None, str | None]:
    """Return ``(date_written, basis)`` from a verified receipt.

    ``received`` uses the agency receipt date and falls back to the posted
    date; ``posted`` uses the posted date only; ``none`` returns no date.
    The day is the calendar date in the timestamp's own UTC offset.
    """
    order = {
        "received": ("received", "posted"),
        "posted": ("posted",),
        "none": (),
    }[preference]
    reported = source_metadata.get("reported_dates")
    if not isinstance(reported, dict):
        return None, None
    for basis in order:
        entry = reported.get(basis)
        if isinstance(entry, dict) and entry.get("status") == "valid":
            value = entry.get("value")
            try:
                return _dt.datetime.fromisoformat(
                    value.replace("Z", "+00:00")
                ).date(), basis
            except (AttributeError, ValueError):
                continue
    return None, None


# ---- Content filters ----------------------------------------------

_EMAIL_ADDRESS_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_EMAIL_HEADER_WINDOW = 40  # non-blank lines inspected at the top
_EMAIL_HEADER_RE = re.compile(
    r"^\s*(From|Sent|To|Cc|Subject|Date|Attachments)\s*:", re.IGNORECASE,
)
_CLOCK_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:[AaPp]\.?[Mm]\.?)?(?=\W|$)")
_PUBLICATION_SIGNALS = {
    "copyright": re.compile(
        r"(?:©|\(c\)|\bcopyright\b)\s*(?:\d{4}|by\b)|\ball rights reserved\b",
        re.IGNORECASE,
    ),
    "doi": re.compile(r"\bdoi(?:\.org/|:?\s*)10\.\d{4,}/", re.IGNORECASE),
    "isbn_issn": re.compile(r"\bIS[BS]N(?:-1[03])?:?\s*[0-9][0-9X-]{6,}", re.IGNORECASE),
    "abstract_heading": re.compile(r"(?im)^\s*Abstract[:.]?\s*$"),
    "references_heading": re.compile(
        r"(?im)^\s*(?:References|Bibliography|Works Cited|Literature Cited)[:.]?\s*$"
    ),
    "journal_volume": re.compile(r"\bJournal of\b[^\n]{0,120}\bVol(?:ume)?\.?\s*\d+", re.IGNORECASE),
}
_PAPER_LABEL_RE = re.compile(
    r"\b(?:white|working|discussion|policy|research) paper\b|\btechnical report\b",
    re.IGNORECASE,
)
_OPENING_CHARS = 3000
# Signals read in the opening only: a report's or article's front matter.
_OPENING_PUBLICATION_SIGNALS = {
    "prepared_by": re.compile(r"(?im)^\s*Prepared (?:by|for)\b"),
    "byline": re.compile(r"(?m)^\s*By:?\s+[A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){1,3}\s*(?:,|$)"),
    "article_type": re.compile(
        r"(?im)^\s*(?:Original (?:Paper|Article)|Research (?:Article|Paper)|Review Article"
        r"|Executive Summary|Table of Contents)\s*$"
    ),
    "statute": re.compile(r"(?m)^\s*(?:Public Law \d+|An Act$|\d+ STAT\. \d+)"),
    "report_label": re.compile(
        r"(?i)\b(?:final|technical|annual|research|staff|issue) report\b|\bfact sheet\b"
        r"|\bpolicy brief\b|\bissue brief\b"
    ),
}
# Signals counted over the whole text: the apparatus of a study.
_COUNTED_PUBLICATION_SIGNALS = {
    "et_al_citations": (re.compile(r"\bet al\.?"), 5),
    "figure_table_captions": (re.compile(r"(?m)^\s*(?:Figure|Table|Exhibit|Chart)\s+\d+"), 3),
}
# A text needs this many words before the absence of comment language
# means anything; a shorter one is left to the word floor.
_NO_COMMENT_LANGUAGE_MIN_WORDS = 100
# Language a comment uses somewhere: the rule, the proposal, the docket, the
# agency's request, or a stance on them. Its absence from the whole text
# marks an attachment that is not a comment.
_COMMENT_LANGUAGE_RE = re.compile(
    r"\bcomment|\bpropos(?:ed|al|als|e|es)\b|\brule(?:s|making)?\b|\bdocket\b|\bNPRM\b"
    r"|\bregulat(?:ion|ions|ory|e|es|ed)\b|\b(?:urge|oppose|recommend)s?\b",
    re.IGNORECASE,
)
# Someone speaking for themselves, to a reader or making a request. A letter
# can do that without any of the words above; a roster, dataset or statute
# does not. Case matters: "US" is not a pronoun.
_SPEAKER_RE = re.compile(
    r"\b(?:I|[Mm]y|[Ww]e|[Oo]ur|[Yy]ou|[Yy]our|[Pp]lease|[Pp]etition(?:ers?|s)?)\b"
    r"|\b[Ii]n response to\b"
)
_COMMENT_MARKER_RE = re.compile(
    r"\bdocket\b|\bproposed (?:rule|rulemaking)\b|\bnotice of proposed\b"
    r"|\bcomments? (?:on|regarding|in response)\b"
    r"|\bDear (?:Administrator|Secretary|Director|Commissioner|Sir|Madam|Ms|Mr|Dr)\b"
    r"|\bTo whom it may concern\b"
    r"|\b[A-Z]{2,}-[A-Z0-9]{2,}-\d{4}-\d{4}\b",
    re.IGNORECASE,
)


def email_wrapper_headers(text: str) -> list[str]:
    """Header names when the text opens as a forwarded email, else ``[]``.

    Looks at the first non-blank lines. An Outlook-style printout (``From:``
    and ``Sent:`` plus one more of To/Cc/Subject/Date) is a wrapper whether
    or not it shows addresses, since Outlook often prints display names
    only. Otherwise a wrapper needs ``From:`` and ``To:`` lines that both
    carry an email address. A memo (To/From/Date/Subject with no addresses,
    or with only the sender's) is not a wrapper, even with an address in its
    letterhead.
    """
    lines = [ln for ln in text.splitlines() if ln.strip()][:_EMAIL_HEADER_WINDOW]
    names: set[str] = set()
    addressed: set[str] = set()
    dated_with_time = False
    bare_labels = 0
    for ln in lines:
        m = _EMAIL_HEADER_RE.match(ln)
        if m:
            name = m.group(1).title()
            names.add(name)
            if not ln[m.end():].strip():
                bare_labels += 1
            if _EMAIL_ADDRESS_RE.search(ln):
                addressed.add(name)
            if name in ("Date", "Sent") and _CLOCK_TIME_RE.search(ln):
                dated_with_time = True
    if "From" not in names:
        return []
    if ("Sent" in names and len(names) >= 3) or {"From", "To"} <= addressed:
        return sorted(names)
    # An email client's header block: a Date line stamped with a clock time
    # beside To or Subject. A memo dates itself without a time, whatever
    # address its From line carries. A printout that also lists Cc or
    # Attachments, its labels standing alone with the values printed below
    # them, is a client header outright; a memo that lists its attachments
    # gives each label a value.
    if dated_with_time and names & {"To", "Subject"}:
        return sorted(names)
    if names & {"Cc", "Attachments"} and len(names) >= 4 and bare_labels >= 3:
        return sorted(names)
    return []


# A regulations.gov web-form cover sheet: the submission's tracking fields
# and the form's "Submitter Information" block. Field labels only; two of
# them in the opening mark the cover sheet.
_COVER_SHEET_FIELDS = {
    "submitter_information": re.compile(r"(?im)^\s*Submitter Information\s*$"),
    "tracking_number": re.compile(r"(?im)^\s*Tracking No\.?\s*:?\s*\S"),
    "submission_type": re.compile(r"(?im)^\s*Submission Type\s*:"),
    "comments_due": re.compile(r"(?im)^\s*Comments Due\s*:"),
    "status_pending_post": re.compile(r"(?im)^\s*Status\s*:\s*Pending_Post\b"),
    "comment_on": re.compile(r"(?im)^\s*Comment On\s*:"),
    "received_date": re.compile(r"(?im)^\s*Received\s*:\s*\w+\s+\d{1,2},\s*\d{4}"),
}
_COVER_SHEET_MIN_FIELDS = 2


def web_form_cover_fields(text: str) -> list[str]:
    """Field names when the text opens as a regulations.gov web-form cover
    sheet (the submission's tracking and submitter fields), else ``[]``."""
    opening = text[:_OPENING_CHARS]
    fields = sorted(name for name, rx in _COVER_SHEET_FIELDS.items() if rx.search(opening))
    return fields if len(fields) >= _COVER_SHEET_MIN_FIELDS else []


_FAX_COVER_FIELDS = {
    "pages_including_cover": re.compile(
        r"(?i)\bpages?\s*:?\s*\d+\s*\(?\s*incl(?:uding|\.)?\s+(?:the\s+|this\s+)?cover"
    ),
    # A fax machine's stamp: "(1/5) 10/24/2018 03:55", OCR spaces allowed.
    "fax_page_stamp": re.compile(
        r"\(\s*\d{1,3}\s*/\s*\d{1,3}\s*\)\s*\d{1,2}\s*/\s*\d{1,2}\s*/\s*\d{2}"
    ),
}


def fax_cover_fields(text: str) -> list[str]:
    """Field names when the text opens with a fax cover sheet, else ``[]``.

    Needs both the cover's page count and a fax machine's page stamp. A
    letterhead that prints a fax number has neither.
    """
    opening = text[:_OPENING_CHARS]
    if all(rx.search(opening) for rx in _FAX_COVER_FIELDS.values()):
        return sorted(_FAX_COVER_FIELDS)
    return []


# Attachments whose form shows what they are, whatever words they use.
_PAGE_COUNTER_RE = re.compile(r"(?m)^\s*(\d{1,3})/(\d{1,3})\s*$")
_URL_LINE_RE = re.compile(r"(?m)^\s*(https?://\S+)")
_PRESS_RELEASE_RE = re.compile(
    r"(?m)^[^\n]{0,40}\b(?:PRESS RELEASE|NEWS RELEASE|FOR IMMEDIATE RELEASE)\b"
    r"|^\s*(?:Press|News) Release\s*$|^\s*For Immediate Release\b"
)
_REVIEW_DATES_RE = re.compile(
    # One date counts only in the parentheses a journal prints it in: a letter can carry
    # an agency's "Received for review: May 3, 2018" stamp or use the words in a sentence.
    r"\(received for review\s+(?:[A-Z][a-z]+\.?\s+\d{1,2}|\d{1,2}\s+[A-Z][a-z]+\.?),?\s+\d{4}\)"
    r"|\bReceived:?\s[^\n]{0,30}\d{4}\s*[;,.|/]?\s*(?:Revised|Accepted)\b"
)
_NEWSLETTER_SIGNALS = (
    re.compile(r"(?im)^\s*in this issue\s*:?\s*$"),
    re.compile(r"(?i)\b(?:weekly|monthly|bimonthly|quarterly) (?:publication|newsletter) of\b"),
    re.compile(r"(?im)^[^\n]{0,40}\beditor\s*:"),
    re.compile(r"(?im)^\s*(?:president|chair|editor)['\u2019]s (?:message|column|corner)\b"),
)
_FACT_SHEET_RE = re.compile(r"(?im)^\s*(?:fast|quick) facts\b|^\s*fact sheet\b")
_OUTREACH_RE = re.compile(r"(?i)\bfollow us on\b|\bvisit our web\s?site\b|\blike us on\b")
_MEMORANDUM_RE = re.compile(r"(?m)^\s*(?:MEMORANDUM|Memorandum)\s*$")
_DOCKET_ID_RE = re.compile(r"\b[A-Z]{2,}(?:-[A-Z0-9]{2,})*-\d{4}-\d{4}\b")
_DASHES_RE = re.compile("[\u2010-\u2015\u2212]")
_SLIDE_HEADING_RE = re.compile(r"(?im)^\s*(?:agenda|outline|questions\??)\s*$")
_SALUTATION_RE = re.compile(r"(?im)^\s*(?:dear\b|to whom it may concern)")
_SLIDE_MAX_PROSE_SHARE = 0.10
_PROSE_PARAGRAPH_MIN_WORDS = 25


def _prose_share(text: str) -> float:
    """Share of the words in full paragraphs ending a sentence or its note number."""
    total = prose = 0
    for block in re.split(r"\n\s*\n", ac.reflow_hard_wraps(text)):
        words = len(block.split())
        total += words
        if (words >= _PROSE_PARAGRAPH_MIN_WORDS
                and re.search(r"[.!?][\"\u201d\u2019)]?\s*\[?\d{0,3}\]?\s*$", block)):
            prose += words
    return prose / total if total else 0.0


def attached_document_signals(text: str, docket: str | None = None) -> list[str]:
    """What an attachment's form shows it to be, else ``[]``.

    Unlike :func:`prior_publication_signals`, one hit is enough and comment
    language does not excuse it: a news story about a proposed rule is still
    a news story. ``docket`` is the docket the attachment was filed to; a
    memorandum that names only other dockets in its opening was written for
    one of them.
    """
    opening = text[:_OPENING_CHARS]
    signals = []
    # A browser prints the page's own address and 1/7, 2/7, 3/7 ... on every sheet.
    # A letter can have page counters and links, but not that repeat.
    pages: dict[str, set[str]] = {}
    for page, of in _PAGE_COUNTER_RE.findall(text):
        if 1 <= int(page) <= int(of):
            pages.setdefault(of, set()).add(page)
    urls = _URL_LINE_RE.findall(text)
    if (max(map(len, pages.values()), default=0) >= 3
            and max(map(urls.count, set(urls)), default=0) >= 3):
        signals.append("printed_web_page")
    if _PRESS_RELEASE_RE.search(opening[:1000]):
        signals.append("press_release")
    if _REVIEW_DATES_RE.search(opening):
        signals.append("journal_review_dates")
    if sum(bool(rx.search(opening)) for rx in _NEWSLETTER_SIGNALS) >= 2:
        signals.append("newsletter")
    if _FACT_SHEET_RE.search(opening[:1000]) and _OUTREACH_RE.search(text):
        signals.append("fact_sheet")
    if docket and _MEMORANDUM_RE.search(opening):
        plain = _DASHES_RE.sub("-", opening)
        if _DOCKET_ID_RE.search(plain) and docket not in plain:
            signals.append("memo_to_another_docket")
    if (_SLIDE_HEADING_RE.search(text) and not _SALUTATION_RE.search(opening)
            and _prose_share(text) < _SLIDE_MAX_PROSE_SHARE):
        signals.append("slide_deck")
    return sorted(signals)


def _docket_from_key(key: str) -> str | None:
    """The docket folder in ``derived-data/<AGENCY>/<DOCKET>/...``."""
    parts = key.split("/")
    if len(parts) > 2 and _DOCKET_ID_RE.fullmatch(parts[2]):
        return parts[2]
    return None


def prior_publication_signals(text: str) -> list[str]:
    """Publication signals when the text reads as an attached publication.

    Two or more signals and no comment-letter marker in the opening, or a
    text with neither comment language nor anyone speaking in it.
    """
    opening = text[:_OPENING_CHARS]
    if _COMMENT_MARKER_RE.search(opening):
        return []
    if (len(re.findall(r"[A-Za-z]{2,}", text)) >= _NO_COMMENT_LANGUAGE_MIN_WORDS
            and not _COMMENT_LANGUAGE_RE.search(text) and not _SPEAKER_RE.search(text)):
        # Nothing anywhere speaks to a rule, a proposal or the agency's
        # request, and nobody speaks for themselves: an attached study,
        # dataset, roster or statute.
        return ["no_comment_language"]
    signals = [name for name, rx in _PUBLICATION_SIGNALS.items() if rx.search(text)]
    signals += [name for name, rx in _OPENING_PUBLICATION_SIGNALS.items() if rx.search(opening)]
    for name, (rx, least) in _COUNTED_PUBLICATION_SIGNALS.items():
        if len(rx.findall(text)) >= least:
            signals.append(name)
    if _PAPER_LABEL_RE.search(opening[:2000]):
        signals.append("paper_label")
    return sorted(signals) if len(signals) >= 2 else []


# ---- Discovery + extraction ---------------------------------------


def _title_from_key(key: str) -> str:
    stem = Path(key).stem
    return stem or "untitled"


def discover_items(
    options: ProcessOptions, store: ObjectStore,
) -> Iterable[ItemMeta]:
    """List each prefix and yield keys matching the extracted-text pattern."""
    seen: set[str] = set()
    for prefix in options.prefixes:
        for key in store.list_keys(prefix):
            if key in seen:
                continue
            if not options.text_key_re.search(key):
                continue
            seen.add(key)
            yield ItemMeta(locator=key, title=_title_from_key(key))


# Control characters pdfminer can leave in its text (NUL above all), kept
# out of the written text: tab, newline, carriage return and form feed stay.
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")
# pdfminer's placeholder for a glyph with no Unicode mapping: "(cid:9)".
_UNMAPPED_GLYPH_RE = re.compile(r"\(cid:\d+\)")


def clean_extracted_text(text: str) -> str:
    """The decoded object text without control characters (NUL bytes
    break downstream readers) or pdfminer's unmapped-glyph placeholders."""
    return _UNMAPPED_GLYPH_RE.sub("", _CONTROL_CHARS_RE.sub("", text))


def extract_one(
    item: ItemMeta, options: ProcessOptions, store: ObjectStore,
) -> tuple[str, str, str, _dt.date | None]:
    """Read the object and decode its text. ``("", …)`` skips on missing/empty."""
    item.metadata_receipt = None
    item.content_flags = []
    item.cleaning = None
    data = store.get_bytes(item.locator)
    if not data:
        return "", "", "", None
    text = clean_extracted_text(data.decode("utf-8", "replace"))
    if not text.strip():
        return "", "", "", None
    date = None
    if options.metadata_mode == "standard":
        evidence = _source_metadata(item.locator, data, options, store)
        item.metadata_receipt = MetadataReceipt(
            stage="fetched",
            locator=item.locator,
            bucket=options.bucket,
            mode=options.metadata_mode,
            decoded_body_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            raw_text_sha256=hashlib.sha256(data).hexdigest(),
            raw_text_bytes=len(data),
            source_metadata=evidence,
            source_metadata_sha256=_source_metadata_digest(evidence),
        )
        date, _basis = date_written_from_metadata(
            evidence, options.date_written_from,
        )
    return text, item.title or "untitled", options.author or DEFAULT_AUTHOR, date


# ---- Per-comment processing ---------------------------------------


def _source_metadata_digest(source_metadata: dict[str, Any]) -> str:
    canonical = json.dumps(
        source_metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _key_binding(key: Any, bucket: str) -> dict[str, Any]:
    """The receipt fields fixed by the text key and bucket alone.

    Raises ``MetadataSkip`` for a key outside the supported grammar.
    """
    metadata_key, docket, comment, number, expected_url = _standard_metadata_key(key)
    return {
        "schema": "setec.mirrulations_source_metadata.v1",
        "status": "binding_verified",
        "bucket": bucket,
        "text_object_key": key,
        "metadata_object_key": metadata_key,
        "docket_id": docket,
        "comment_id": comment,
        "attachment_number": number,
        "attachment_pdf_file_url": expected_url,
    }


def _require_receipt(
    item: ItemMeta, options: ProcessOptions, *, stage: str,
) -> MetadataReceipt:
    receipt = item.metadata_receipt
    if (
        receipt is None or receipt.stage != stage
        or receipt.locator != item.locator
        or receipt.bucket != options.bucket
        or receipt.mode != options.metadata_mode
        or not isinstance(receipt.source_metadata, dict)
    ):
        raise MetadataSkip("metadata-custody-mismatch")
    try:
        expected = _key_binding(item.locator, options.bucket)
        metadata_digest = _source_metadata_digest(receipt.source_metadata)
    except (MetadataSkip, TypeError, ValueError, OverflowError, RecursionError):
        raise MetadataSkip("metadata-custody-mismatch") from None
    expected["text_object_sha256"] = receipt.raw_text_sha256
    expected["text_object_bytes"] = receipt.raw_text_bytes
    if (
        receipt.source_metadata_sha256 != metadata_digest
        or any(receipt.source_metadata.get(key) != value
               for key, value in expected.items())
    ):
        raise MetadataSkip("metadata-custody-mismatch")
    return receipt


def _era_conflict(date: _dt.date | None, era: str) -> str | None:
    """The detail when ``date`` falls in a later era than ``era``, else None.

    date_written is the latest date the comment existed, so one in a later
    era contradicts the manifest's era (and its default pre_ai_human status).
    """
    if date is None or era not in _ERA_ORDER:
        return None
    date_era = ac.era_from_date(date)
    if _ERA_ORDER.index(date_era) <= _ERA_ORDER.index(era):
        return None
    return f"date_written={date.isoformat()} is {date_era}, after --era {era}"


def _restore_refusal(
    options: ProcessOptions, meta: dict[str, Any], text: str,
) -> str | None:
    """Why fresh acquisition under ``options`` would not write a stored
    comment's manifest entry, judged from its sidecar and verified text.

    These are the checks that need no fetch: in standard mode, a verified
    source-metadata receipt for this key and bucket; the date_written this
    run derives (from that receipt under --date-written-from, none in off
    mode); the era; content flags kept by an earlier --flagged-content keep;
    and the word floor.
    """
    expected = None
    if options.metadata_mode == "standard":
        receipt = meta.get("source_metadata")
        try:
            binding = _key_binding(meta.get("source_url"), options.bucket)
        except MetadataSkip:
            binding = None
        if binding is None or not isinstance(receipt, dict) or any(
            receipt.get(key) != value for key, value in binding.items()
        ):
            return "metadata-unverified: no verified receipt for this key in the sidecar"
        expected, _basis = date_written_from_metadata(receipt, options.date_written_from)
    stored = ac.parse_iso_date(meta.get("date_written"))
    if stored != expected:
        return (
            f"date-mismatch: the sidecar's date_written is "
            f"{stored.isoformat() if stored else 'absent'}, this run derives "
            f"{expected.isoformat() if expected else 'none'}"
        )
    conflict = _era_conflict(stored, options.era)
    if conflict:
        return f"era-date-conflict: {conflict}"
    flags = meta.get("content_flags")
    if flags and options.flagged_content == "skip":
        return "flagged-content: " + ",".join(map(str, flags))
    words = len(re.findall(r"\S+", text))
    if words < options.min_words:
        return f"below-min-words: words={words} < {options.min_words}"
    return None


def process_one_item(
    item: ItemMeta,
    body_text: str,
    title: str,
    author: str,
    date: _dt.date | None,
    *,
    options: ProcessOptions,
    summary: ac.RunSummary,
) -> Optional[ac.AcquiredPiece]:
    """Filter -> reflow -> preprocess -> length-gate -> hash -> dedupe -> piece.

    Mutates summary. In standard mode ``date`` must be the date the verified
    receipt yields under ``options.date_written_from``.
    """
    completed = False
    try:
        if options.metadata_mode == "standard":
            receipt = _require_receipt(item, options, stage="fetched")
            expected_date, _basis = date_written_from_metadata(
                receipt.source_metadata, options.date_written_from,
            )
            if (
                date != expected_date
                or receipt.decoded_body_sha256
                != hashlib.sha256(body_text.encode("utf-8")).hexdigest()
            ):
                raise MetadataSkip("metadata-custody-mismatch")
        else:
            item.metadata_receipt = None

        # A date_written in a later era than --era is skipped, not written.
        conflict = _era_conflict(date, options.era)
        if conflict:
            summary.skipped_filtered += 1
            summary.log_skip(reason="era-date-conflict", url=item.locator, detail=conflict)
            return None

        if not body_text or len(body_text.strip()) < 200:
            summary.skipped_filtered += 1
            summary.log_skip(
                reason="no-text", url=item.locator, detail=f"len={len(body_text)}",
            )
            return None

        # Content filters. Details name matched signals only, never text.
        flags: list[tuple[str, str]] = []
        headers = email_wrapper_headers(body_text)
        cover = web_form_cover_fields(body_text)
        fax = fax_cover_fields(body_text)
        if headers:
            flags.append(("email-wrapper", "headers=" + ",".join(headers)))
        elif cover:
            # A regulations.gov web-form cover sheet wraps the comment the
            # same way a forwarded email does, with the submitter's details.
            flags.append(("email-wrapper", "cover-sheet-fields=" + ",".join(cover)))
        elif fax:
            flags.append(("email-wrapper", "fax-cover-fields=" + ",".join(fax)))
        signals = (attached_document_signals(body_text, _docket_from_key(item.locator))
                   or prior_publication_signals(body_text))
        if signals:
            flags.append(("likely-prior-publication", "signals=" + ",".join(signals)))
        if flags and options.flagged_content == "skip":
            reason, detail = flags[0]
            summary.skipped_filtered += 1
            summary.log_skip(reason=reason, url=item.locator, detail=detail)
            return None
        item.content_flags = [reason for reason, _ in flags]

        reflowed = ac.reflow_hard_wraps(body_text)
        # The reflow is the only cleaner: dropped number lines and rejoined
        # hyphenations.
        removed = {"furniture": len(re.findall(r"\S+", body_text))
                   - len(re.findall(r"\S+", reflowed))}
        over_cleaned = ac.over_cleaning(body_text, reflowed, body=body_text, removed=removed)
        if over_cleaned:
            summary.skipped_parse_error += 1
            summary.log_skip(reason="over-cleaned", url=item.locator, detail=over_cleaned)
            return None
        item.cleaning = ac.cleaning_record(body_text, reflowed, removed)
        cleaned, prep_meta = ac.preprocess_text(
            reflowed,
            rules=options.strip_rules,
            allow_non_prose=options.allow_non_prose,
            strip_aggressive=options.strip_aggressive,
        )
        if not cleaned or len(cleaned.strip()) < 200:
            summary.skipped_parse_error += 1
            summary.log_skip(
                reason="empty-after-preprocess", url=item.locator,
                detail=f"raw={len(body_text)} clean={len(cleaned)}",
            )
            return None

        word_count = len(re.findall(r"\S+", cleaned))
        if word_count < options.min_words:
            summary.skipped_filtered += 1
            summary.log_skip(
                reason="below-min-words", url=item.locator,
                detail=f"words={word_count} < {options.min_words}",
            )
            return None

        piece = ac.AcquiredPiece(
            title=title or "untitled",
            author=author or DEFAULT_AUTHOR,
            persona=options.persona,
            register=options.register,
            date_written=date,
            source_url=item.locator,
            cleaned_text=cleaned,
            raw_byte_length=len(body_text.encode("utf-8")),
            preprocessing_meta=prep_meta,
            acquired_via=options.acquired_via,
            consent_status=options.consent_status,
            era=options.era,
            register_match=options.register_match,
            topic_match=options.topic_match,
            impostor_for=list(options.impostor_for),
        )

        existing = ac.content_hash_already_present(
            piece.content_hash, options.output_dir, cleaning_policy=ac.CLEANING_POLICY,
        )
        if existing is not None:
            summary.skipped_duplicate += 1
            summary.log_skip(
                reason="duplicate-hash", url=item.locator, detail=str(existing),
            )
            sys.stderr.write(
                f"  duplicate hash; skipping {item.locator} "
                f"(matches {existing.name})\n"
            )
            return None

        summary.record_strip_meta(prep_meta)
        summary.total_cleaned_words += piece.word_count
        if options.metadata_mode == "standard":
            receipt.stage = "processed"
            receipt.piece_source_url = piece.source_url
            receipt.piece_content_hash = piece.content_hash
        completed = True
        return piece
    finally:
        if not completed:
            item.metadata_receipt = None


def emit_piece(
    piece: ac.AcquiredPiece, *, options: ProcessOptions, summary: ac.RunSummary,
    item: ItemMeta | None = None,
) -> None:
    """Write piece + sidecar + manifest entry. No-op for dry-run."""
    try:
        extra_meta: dict[str, Any] = {
            "paragraph_qc": ac.paragraph_qc(piece.cleaned_text),
        }
        if options.metadata_mode == "standard":
            if item is None:
                raise MetadataSkip("metadata-custody-mismatch")
            receipt = _require_receipt(item, options, stage="processed")
            expected_date, basis = date_written_from_metadata(
                receipt.source_metadata, options.date_written_from,
            )
            if (
                receipt.piece_source_url != piece.source_url
                or receipt.piece_content_hash != piece.content_hash
                or piece.date_written != expected_date
            ):
                raise MetadataSkip("metadata-custody-mismatch")
            extra_meta["source_metadata"] = receipt.source_metadata
            extra_meta["date_written_basis"] = basis
        if item is not None and item.content_flags:
            extra_meta["content_flags"] = list(item.content_flags)
        if item is not None and item.cleaning is not None:
            extra_meta["cleaning"] = item.cleaning
        if options.dry_run:
            sys.stderr.write(
                f"  [dry-run] would write {piece.filename_stem()} "
                f"({piece.word_count} words)\n"
            )
            summary.acquired += 1
            return
        text_path, _meta_path = ac.write_piece(
            piece, output_dir=options.output_dir, scraper_version=SCRAPER_VERSION,
            extra_meta=extra_meta,
        )
        entry = ac.compose_manifest_entry(
            piece, text_path=text_path,
            manifest_relative_to=options.manifest_path.parent,
            language_status=options.language_status,
        )
        # An object read again because its earlier text failed its hash
        # replaces that copy's manifest row instead of adding a second one.
        ac.replace_manifest_entry(options.manifest_path, entry)
        summary.acquired += 1
        sys.stderr.write(
            f"  acquired {text_path.name} ({piece.word_count} words)\n"
        )
    finally:
        if item is not None:
            item.metadata_receipt = None


# ---- CLI ----------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=TOOL_NAME,
        description=(
            "Acquire regulatory comments from the Mirrulations S3 mirror into "
            "the impostor pool (the regulatory_comment population baseline). "
            "See internal/SPEC_acquire_mirrulations.md."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--prefix", action="append", required=True, dest="prefixes",
                   help="S3 key prefix to list, rooted at derived-data/, e.g. "
                        "derived-data/EPA/EPA-HQ-OAR-2013-0602 (repeatable; "
                        "required). raw-data/ also holds comment JSON; "
                        "extracted text is under derived-data/. Pick "
                        "substantive, pre-2020 dockets.")
    p.add_argument("--bucket", default=DEFAULT_BUCKET,
                   help=f"S3 bucket (default: {DEFAULT_BUCKET}).")
    p.add_argument("--region", default=DEFAULT_REGION,
                   help=f"AWS region (default: {DEFAULT_REGION}).")
    p.add_argument("--text-key-pattern", default=DEFAULT_TEXT_KEY_PATTERN,
                   help="Regex selecting extracted-text keys "
                        f"(default: {DEFAULT_TEXT_KEY_PATTERN!r}).")
    p.add_argument(
        "--metadata-mode", choices=["off", "standard"], default="off",
        help=("off (default): current text-only route; standard: verify the "
              "Mirrulations comment JSON/attachment join and write a "
              "source-metadata receipt to the private sidecar."),
    )
    p.add_argument(
        "--date-written-from", choices=["received", "posted", "none"],
        default=None,
        help=("Standard metadata mode only (off mode refuses it): which "
              "source date becomes the manifest date_written. received "
              "(default) uses the agency receiveDate and falls back to "
              "postedDate; posted uses postedDate only; none leaves "
              "date_written absent."),
    )
    p.add_argument(
        "--flagged-content", choices=["skip", "keep"], default="skip",
        help=("What to do with text flagged as a forwarded web-form email "
              "(email-wrapper) or an attached prior publication "
              "(likely-prior-publication). skip (default) counts it under "
              "the filter skips; keep writes it and lists the flags in the "
              "sidecar's content_flags."),
    )

    # Persona / impostor metadata.
    p.add_argument("--persona", default="mirrulations",
                   help="Persona slug for emitted entries "
                        "(default: mirrulations).")
    p.add_argument("--author", default="",
                   help="Author display name override (default: "
                        "'Regulatory Commenter').")
    p.add_argument("--impostor-for", nargs="+", required=True,
                   help=("Persona slug(s) this impostor pool serves "
                         "(required; the schema rejects empty)."))
    p.add_argument("--register", required=True,
                   help="Manifest register; use regulatory_comment.")
    p.add_argument("--register-match",
                   choices=["high", "medium", "low"], default="high")
    p.add_argument("--topic-match",
                   choices=["high", "medium", "low"], default="medium")
    p.add_argument("--consent-status", required=True,
                   choices=[
                       "public_record", "cc_licensed", "fair_use_research",
                       "author_consent", "undocumented",
                   ],
                   help="Consent / legal posture (public_record for federal "
                        "docket comments).")
    p.add_argument("--era",
                   choices=[
                       "pre_chatgpt", "pre_ai_widespread",
                       "post_ai_widespread", "undated",
                   ],
                   default="pre_chatgpt")

    p.add_argument(
        "--language-status",
        choices=[
            "native", "non_native_advanced", "non_native_intermediate",
            "learner", "unknown",
        ],
        default="unknown",
        help=(
            "Author language status relative to the text language (default: "
            "unknown). Every non-unknown value is a batch-wide operator "
            "assertion requiring evidence for every affected record; English "
            "text, institutional source, dates, and metadata custody do not "
            "establish native status."
        ),
    )

    # Caps.
    p.add_argument("--max-items", type=int, default=500,
                   help="Maximum comments to acquire (default: 500).")
    p.add_argument("--min-words", type=int, default=1000,
                   help="Drop comments below this cleaned word count "
                        "(default: 1000).")

    # Output paths.
    p.add_argument("--output-dir",
                   help=("Where to write .txt and .meta.json files. Defaults "
                         "to <baselines>/impostors/<register>/<persona>/."))
    p.add_argument("--emit-manifest",
                   help=("Where to write draft manifest JSONL. Defaults to "
                         "<output-dir>/draft_manifest.jsonl."))
    p.add_argument("--out", help="Write summary report here (JSON).")

    # Behavior.
    p.add_argument("--dry-run", action="store_true",
                   help="Inventory what would be acquired without writing.")
    ac.add_allow_empty_arg(p)
    p.add_argument("--allow-public-output", action="store_true",
                   help=("Allow writing outside ai-prose-baselines-private/. "
                         "Acquired prose is corpus-baseline input; only use "
                         "for non-personal corpora."))

    # Preprocessing pass-throughs.
    p.add_argument("--allow-non-prose", action="store_true",
                   help="Skip preprocessing's corpus-hygiene gate.")
    p.add_argument("--strip-rules",
                   help=("Comma-separated subset of preprocessing rules. "
                         "Default: all standard rules."))
    p.add_argument("--strip-aggressive", action="store_true",
                   help="Also apply aggressive (link/citation) strip rules.")

    return p


def parse_options(args: argparse.Namespace) -> ProcessOptions:
    if args.output_dir:
        output_dir = Path(args.output_dir).expanduser()
    else:
        output_dir = ac.default_output_dir(
            register=args.register, author_slug=args.persona,
        )
    if args.emit_manifest:
        manifest_path = Path(args.emit_manifest).expanduser()
    else:
        manifest_path = output_dir / "draft_manifest.jsonl"

    acquired_via = f"acquire_mirrulations_{_dt.date.today().isoformat()}"

    return ProcessOptions(
        persona=args.persona,
        author=args.author,
        impostor_for=list(args.impostor_for or []),
        register=args.register,
        register_match=args.register_match,
        topic_match=args.topic_match,
        consent_status=args.consent_status,
        era=args.era,
        bucket=args.bucket,
        metadata_mode=args.metadata_mode,
        prefixes=list(args.prefixes or []),
        text_key_re=re.compile(args.text_key_pattern),
        output_dir=output_dir,
        manifest_path=manifest_path,
        max_items=args.max_items,
        min_words=args.min_words,
        dry_run=args.dry_run,
        allow_non_prose=args.allow_non_prose,
        strip_rules=args.strip_rules,
        strip_aggressive=args.strip_aggressive,
        acquired_via=acquired_via,
        language_status=getattr(args, "language_status", "unknown"),
        date_written_from=getattr(args, "date_written_from", None) or "received",
        flagged_content=getattr(args, "flagged_content", "skip"),
    )


_DATE_WRITTEN_FROM_OFF = (
    "--date-written-from needs --metadata-mode standard (off mode reads no "
    "source dates)"
)


def _record_metadata_skip(
    summary: ac.RunSummary, item: ItemMeta, skip: MetadataSkip,
) -> None:
    if skip.reason in {"metadata-missing", "metadata-transport"}:
        summary.skipped_network_error += 1
    elif skip.reason == "metadata-unsupported-key":
        summary.skipped_filtered += 1
    else:
        summary.skipped_parse_error += 1
    summary.log_skip(reason=skip.reason, url=item.locator)


def run(args: argparse.Namespace, store: ObjectStore | None = None) -> int:
    """Top-level acquisition driver. Returns the shell exit code."""
    options = parse_options(args)
    if options.metadata_mode not in {"off", "standard"}:
        raise ValueError("unknown metadata mode")
    if options.metadata_mode == "standard" and options.bucket != DEFAULT_BUCKET:
        raise ValueError("standard metadata mode requires the mirrulations bucket")
    if options.metadata_mode == "off" and getattr(args, "date_written_from", None):
        raise ValueError(_DATE_WRITTEN_FROM_OFF)

    paths_to_check = [options.output_dir, options.manifest_path]
    if args.out:
        paths_to_check.append(Path(args.out).expanduser())
    ac.check_output_privacy(
        paths_to_check, allow_public=args.allow_public_output, tool=TOOL_NAME,
    )

    if store is None:
        store = make_s3_store(args.bucket, args.region)

    summary = ac.RunSummary(
        draft_manifest_path=str(options.manifest_path) if not args.dry_run else None,
        output_dir=str(options.output_dir),
    )

    sys.stderr.write(
        f"Acquiring Mirrulations comments from {len(options.prefixes)} "
        f"prefix(es) into {options.output_dir}\n"
        f"Persona: {options.persona} (impostor_for: {options.impostor_for})\n"
        f"Metadata mode: {options.metadata_mode}\n"
        "  note: exact-hash dedup only; near-duplicate campaign text is not "
        "removed (LSH follow-up).\n"
    )

    for item in discover_items(options, store):
        if summary.acquired >= options.max_items:
            break
        # The same object written by an earlier scraper version hashes
        # differently; it is still the same comment, so skip it unread,
        # once its manifest entry is there too. A copy written before the
        # over-cleaning guard is read again so the guard checks it.
        existing = ac.source_url_already_present(
            item.locator, options.output_dir, cleaning_policy=ac.CLEANING_POLICY,
        )
        if existing is not None:
            restored = not options.dry_run and ac.restore_manifest_entry(
                existing, options.manifest_path,
                persona=options.persona, register=options.register,
                consent_status=options.consent_status, era=options.era,
                register_match=options.register_match, topic_match=options.topic_match,
                impostor_for=options.impostor_for, acquired_via=options.acquired_via,
                language_status=options.language_status,
                refuse=lambda meta, text: _restore_refusal(options, meta, text),
            )
            if isinstance(restored, str):
                summary.skipped_filtered += 1
                summary.log_skip(
                    reason="restore-refused", url=item.locator,
                    detail=f"{existing}: {restored}",
                )
                continue
            if restored:
                sys.stderr.write(f"  restored manifest entry for {existing.name}\n")
            summary.skipped_duplicate += 1
            summary.log_skip(
                reason="duplicate-source", url=item.locator,
                detail=str(existing) + ("; manifest entry restored" if restored else ""),
            )
            continue
        try:
            try:
                body_text, title, author, date = extract_one(item, options, store)
            except MetadataSkip:
                raise
            except Exception as exc:
                summary.skipped_parse_error += 1
                summary.log_skip(
                    reason="extract-error", url=item.locator,
                    detail=f"{type(exc).__name__}: {exc}",
                )
                continue
            piece = process_one_item(
                item, body_text, title, author, date,
                options=options, summary=summary,
            )
            if piece is not None:
                emit_piece(piece, options=options, summary=summary, item=item)
        except MetadataSkip as skip:
            _record_metadata_skip(summary, item, skip)
        finally:
            item.metadata_receipt = None

    sys.stderr.write("\n" + summary.render_stderr())
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(summary.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    if ac.report_over_cleaned(summary, "comment"):
        return 1
    if summary.acquired == 0 and not args.allow_empty and not any(
        s.get("reason") in ("duplicate-hash", "duplicate-source")
        for s in summary.skip_log
    ):
        # Zero acquired with no duplicate skip seen: nothing matched the
        # source/filters (a likely misconfiguration), not a dedupe-only rerun.
        sys.stderr.write(
            "No comments acquired. Verify the --prefix is rooted at "
            "derived-data/ (raw-data/ also holds comment JSON), the "
            "--text-key-pattern (with --dry-run), and S3 connectivity; pass "
            "--allow-empty to allow an empty run.\n"
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if args.metadata_mode == "standard" and args.bucket != DEFAULT_BUCKET:
        parser.error("standard metadata mode requires the mirrulations bucket")
    if args.metadata_mode == "off" and args.date_written_from:
        parser.error(_DATE_WRITTEN_FROM_OFF)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
