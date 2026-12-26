### Fixed

- `lambdag_audit` refuses a query that is also a document in the reference or
  background corpus, under any name. The model was built from the text it then scored.
- `meaning_preservation` takes the token limit from the sentence encoder in use.
  It assumed 512 tokens, so a shorter encoder such as `minilm` could cut a text
  with no warning. A pairs line that is not a JSON object is now `bad_input`.
- `triage_agreement` warns that kappa and PABAK are undefined when every label on
  both sides is the same. The 0.0 it prints looked like no agreement.
- `voice_verifier` refuses a judge answer that has no overall band; it used to
  report `cannot_determine`. A quote with a wrong character offset is kept, with
  the offset corrected and a warning, when it occurs exactly once. It used to be dropped as
  hallucinated.
