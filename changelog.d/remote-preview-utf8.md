### Fixed

- `tools/setec_remote.py` now shows non-Latin paths in bundle previews and
  error messages on Windows. Calling `main()` switches supported stdout and
  stderr streams to UTF-8 even if a narrower encoding was requested. This
  also applies to in-process callers. Input and consent are unchanged.
