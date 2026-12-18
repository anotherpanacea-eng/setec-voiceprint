# Mirrulations comment metadata provenance

The Mirrulations acquirer reads pre-extracted attachment text from
derived-data/ in the public bucket. raw-data/ also holds per-comment JSON;
it is not a binary-only tree. The default --metadata-mode off retains the
existing text-only route, including custom buckets, key patterns, and
preprocessing. --metadata-mode standard is an explicit request to verify
one supported text key against its related comment metadata in the default
mirrulations bucket. Unsupported keys and failed joins are skipped with
a metadata-* reason; there is no silent off-mode fallback.

## Supported join

Standard mode accepts only a derived-data/<agency>/<docket>/mirrulations/
extracted_txt/comments_extracted_text/<engine>/<comment>_attachment_<n>_
extracted.txt key with reviewed ASCII segments. The comment ID must be the
docket plus a decimal suffix. The attachment number is a positive canonical
decimal without leading zeros; the comment suffix retains any leading zeros.
The corresponding metadata key is exactly raw-data/<agency>/<docket>/
text-<docket>/comments/<comment>.json. The acquirer makes no broad raw-data
listing or guessed filename join.

The JSON data must identify that comment and docket, type comments, and
contain exactly one related included attachment with a PDF fileFormat whose
fileUrl is https://downloads.regulations.gov/<comment>/attachment_<n>.pdf.
Duplicate relationship IDs, duplicate related included IDs, or multiple
matching PDF fileFormats make the relationship ambiguous. The JSON is read
with a 2 MiB maximum and a separately configured metadata S3 client with
finite connect/read timeouts and at most two total attempts. The raw JSON is
not archived by this mode.

On success, the private sidecar contains a top-level source_metadata receipt
with schema setec.mirrulations_source_metadata.v1 and status binding_verified.
It binds the fetched raw text-object bytes and the parsed JSON bytes with
separate SHA-256 hashes, byte counts, object keys, bucket, and the exact
comment/docket/attachment relationship. A decoded-body digest is transient
within the acquirer and is not a substitute for the raw object hash. The
existing cleaned content_hash and legacy raw_byte_length fields retain
their definitions. The sidecar is written once through the shared atomic
writer. No source PDF, metadata JSON, prose, or submitter details are embedded.

A hash without archived source bytes is a fetch receipt. binding_verified
means this fetch's identity relationship passed; it does not prove an
author's composition date, the historical identity of current extracted
text bytes, independent authorship, rights, AI status, or corpus admission.

## Source-reported timestamps

The receipt keeps these fields independently, each with valid, missing, or
invalid status and an exact value only when valid:

| Receipt field | Source field | Meaning |
| --- | --- | --- |
| received | comment receiveDate | Agency receipt |
| posted | comment postedDate | Public posting |
| postmark | comment postmarkDate | Mail postmark |
| comment_modified | comment modifyDate | Comment modification |
| attachment_modified | related attachment modifyDate | Attachment modification |

A valid value is an explicit timezone-aware ISO date-time. Date-only,
timezone-naive, non-string, and invalid-calendar values are invalid; absent
or null is missing. Invalid raw values are not copied into the receipt.
Mirror HTTP Last-Modified is storage metadata, not a posting date. Neither
received nor posted proves when the author wrote the text or that the
currently fetched text bytes existed at that time. era remains the
operator's selection.

## Manifest date_written (VP-ARC2)

In standard mode the manifest date_written now comes from these fields
(the VP-ARC2 acquirer fixes made this temporal decision; it replaces the
earlier rule that kept date_written absent):

| --date-written-from | date_written | sidecar date_written_basis |
| --- | --- | --- |
| received (default) | the received date; if received is missing or invalid, the posted date | received or posted |
| posted | the posted date only | posted |
| none | absent | null |

The date is the calendar day in the timestamp's own UTC offset, so
2014-06-02T23:30:00-04:00 is 2014-06-02. Received is chosen first because it
is the earliest timestamp tied to the submission; posting can lag by weeks.
The value is the latest date by which the comment existed, not a proven
composition date: the receipt still says authored_date_proven false. Off
mode has no metadata, so date_written stays absent there, and the run
refuses --date-written-from rather than ignore it.

The custody checks bind the date as well as the text. Processing and
emission each recompute the date from the verified receipt under the run's
--date-written-from and skip the item as metadata-custody-mismatch if the
piece carries any other date.

Because the date is an upper bound on when the comment was written, it
also checks the asserted era. A date_written in a later era than --era (a
comment received in 2023 on an older, still-open docket, under the default
pre_chatgpt) is skipped as era-date-conflict before output. With
--date-written-from none there is no date and no check.

A rerun writes back the missing manifest entry of a comment already in the
output dir (a run killed before the append, a lost manifest). That entry
pairs the stored sidecar with this run's assertions, so it must pass the
admission checks fresh acquisition would apply: in standard mode a verified
receipt for the key and bucket in the sidecar; a stored date_written equal
to the date this run derives under --date-written-from (absent in off mode
and under none); no era conflict; no content flags under --flagged-content
skip; and the --min-words floor. A comment that fails one is skipped as
restore-refused and its entry is not written. A comment whose stored text
no longer matches its sidecar's hash, or whose sidecar has no `cleaning`
record under the current over-cleaning policy (a copy acquired before the
guard), is fetched again; its manifest row for this output dir is replaced
rather than duplicated, and a row another output dir wrote to a shared
manifest is kept. A stored entry counts as present only when a row names
that very copy by its key, hash and path.

## Failure and custody behavior

In standard mode, missing, transport-failed, oversized, malformed, wrong
identity, ambiguous attachment, unsupported key, and handoff-custody failures
skip that item before output. The run continues; the existing zero-output
failure rule still applies. A verified metadata object with a missing or
invalid individual timestamp can emit a receipt with that field's status.
The run summary's existing skip_log holds exact fixed metadata-* reasons.
No raw exception body or remote prose enters the skip reason.

An internal one-use receipt binds text key, bucket, mode, raw and decoded
hash domains, then the processed piece's source and cleaned content hash.
It is cleared on filtering, dedupe, errors, dry-run, write failure, and
successful emission. Dry-run verifies the join but persists no receipt.
