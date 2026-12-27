### Fixed

- `acquire_epub` reads chapters whose file names are percent-encoded in the
  book's package file, such as `ch%201.xhtml`. It used to skip them as empty.
- `acquire_manuscript` keeps text moved under Word tracked changes only at its
  new position, reads each text box once, and keeps line breaks. Words on either
  side of a line break used to be joined.
- `pdf_inventory` labels a scan of several pages with no text `image_only`. The
  newlines between empty pages used to count as text, so it was `mixed` and could
  be marked as having an OCR layer. **Character counts of other PDFs drop by one
  per page join**, which can move a file at the 100-character limit.
- `acquire_gmail_sent` skips and counts a message that does not have exactly one
  valid Message-ID. A real run used to stop with an error that the dry run did not
  show.
