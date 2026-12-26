# How can I divide a long corpus run into recoverable pieces?

Local, with one exception: if the run folder is inside a git repository, workers pull and push its state file unless you pass `--no-sync-state`. Check the task’s own dependencies and rerun `work` with the same `--run-id` and `--base-dir` to resume.
