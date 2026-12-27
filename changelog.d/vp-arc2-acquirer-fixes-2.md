### Fixed

Fix four acquirer defects the VP-ARC2 pilot collection run found.

`acquisition_core.reflow_hard_wraps` rejoins sentences cut at a PDF page
break. Double-spaced text (pdfminer puts a blank line after every printed
line) is detected, and only a run of two or more blank lines counts as a
paragraph gap there. A blank line after a full printed line of prose that
stops on a lowercase word or a comma is bridged when the next page opens
with a capital, bracket, figure or quote and is not a heading, list item or
footnote. When footnotes or short page furniture (a running head, a
classification line, a stray glyph) sit between the two halves, the halves
are joined and the footnotes follow the joined paragraph; nothing is
removed. A list item between them stays where it is. `paragraph_qc` now counts contents entries, letterhead, address and
contact lines, memo and email header lines, sign-offs and wordless lines as
`non_prose`, outside `without_terminal_punctuation`, and reports
`body_paragraphs`, the denominator of the unterminated share.

`acquire_mirrulations` (scraper 1.4): the email-wrapper filter also catches
a regulations.gov web-form cover sheet (two of its tracking or submitter
field labels in the opening), an email client header whose Date or Sent
line carries a clock time, and an Outlook printout listing Cc or
Attachments; a memo dated without a time is still kept, whatever address
its From line carries. The prior-publication filter also flags an
attachment of 100 or more words with no comment language anywhere and nobody
speaking for themselves (a study, dataset, roster or statute), and counts report front matter ("Prepared
by", a byline, an article-type heading, a statute heading, a report label),
five or more "et al." citations and three or more figure or table captions
as publication signals. NUL and other control characters and pdfminer's
"(cid:N)" glyph placeholders are stripped from the decoded text.

`acquire_govinfo_gaoreports` (scraper 1.4): a page footer whose report
number OCR spaced out ("Page 14 GAO- 01- 18 ...") is page furniture.
`acquire_everycrsreport` (scraper 1.3) picks up the reflow change.
