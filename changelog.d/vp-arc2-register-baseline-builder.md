### Added

Three operator tools that take judged documents to an argument register
baseline. `tools/judge_register_documents.py` labels a frozen split one document
at a time through the `agent_host` judge, saves each complete reply at once,
skips finished documents when run again and stops cleanly at a usage limit.
`tools/claude_host_judge.py` is a `SETEC_HOST_JUDGE_CMD` command for Claude Code:
one call with a named model and no tools, a receipt with the model, date and
settings, and a loud failure when a reply is cut off, continued, malformed or
from another model. It repairs one slip, a label word written without quotes, and
counts the repairs in the receipt. `tools/build_register_baseline.py` computes the mean, SD,
10th-90th percentile band and n from the build side only, runs seven fixed
checks, and writes operator-local YAML with a one-page result. A genre that fails
any check is written provisional, and the band stays uncalibrated. A row says
"human by source date" only when every document's date supports it.
`tools/register_baseline_demo.py` runs all three on 40 invented documents with a
scripted stand-in for the model. No baseline values ship with this change.

The pilot corpus also held attachments that were not comments, so
`acquire_mirrulations` (scraper 1.5) now skips attachments whose form shows they are
not comments: printed web pages, press releases, journal articles with review
dates, newsletters, fact sheets, slide decks and memoranda filed to another
docket (`likely-prior-publication`), and fax cover sheets (`email-wrapper`).
`--flagged-content keep` still keeps them.
