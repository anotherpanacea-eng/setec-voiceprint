### Fixed

**Agent workflow.** Automated build instructions now start builds from freshly fetched `origin/main`, push build branches, and stop and report when the checkout holds work the agent did not create or local `main` has drifted from `origin/main`. They no longer allow a hard reset or any other cleanup that could discard uncommitted or unpushed work.
