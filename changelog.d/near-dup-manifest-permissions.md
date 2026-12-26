### Fixed

**`near_dup_dedup.py` no longer widens access to a private manifest.** A new
kept-row manifest was created with the caller's umask, usually readable by
everyone, even when the source manifest was owner-only. It is now never more
readable than its source. This also lets `gmail_author_pipeline` finish under the
common umask 022, where stage 05 refused the file as non-private. An existing
output file keeps its permissions, and POSIX systems are the only ones affected.
