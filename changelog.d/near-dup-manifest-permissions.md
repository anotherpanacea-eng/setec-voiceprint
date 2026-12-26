### Fixed

**`near_dup_dedup.py` no longer widens access to private documents.** A new
kept-row manifest was created with the caller's umask, usually readable by
everyone, even when the source manifest was owner-only. A new manifest and a new
passage-mode `--report-out` file are now always owner-only on POSIX systems. This
includes manifests of public corpora: if other accounts need to read one, change
its permissions after the run. An existing output file keeps its permissions.
Rewriting a manifest in place is now refused, with nothing written, if another
file has taken its path since it was read.

This also lets `gmail_author_pipeline` finish under the common umask 022, where
stage 05 refused the manifest as non-private. A run that already failed that way
does not recover by retrying `run`, because the old manifest and dedup report are
still there. Either make the dedup manifest owner-only (`chmod 600`) and send
stage 05 a `verify` request, which checks both files and records the stage, or
delete the dedup manifest and dedup report and send `run` again.
