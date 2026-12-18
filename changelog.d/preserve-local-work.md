### Fixed

**Agent workflow.** This repository's build instructions now start new work in its own worktree from freshly fetched `origin/main` (fixes from the PR's fetched branch), push build branches, and stop and report when something the build did not create is in the way. They no longer allow a hard reset or any other cleanup that could discard uncommitted or unpushed work, and tagging no longer checks out and pulls local `main`.
