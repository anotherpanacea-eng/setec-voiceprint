"""setec.core.hermetic: the single definition of ``setec_hermetic_backend=stub``.

Per ``specs/svp-hermetic-construction-sites.md`` (CB-13) section 1.1. Stdlib only, and
it must stay that way: every model construction site imports this module before it
imports a model library, so anything heavy here would defeat the check.

Under the mode, a site that is *required* (rule R) raises its own existing error type
with ``disabled_message(...)`` before it imports a model library, reads a cached model
or constructs a client. A site that is *optional* (rule A) takes the path it already
takes when the dependency is not installed. Nothing is substituted: no fake vectors,
scores or judgments. With the mode off nothing changes.

The variable is read at each call, never cached at import, so a caller that sets the
mode after importing a surface still gets the refusal.
"""

from __future__ import annotations

import os

MODE_ENV = "setec_hermetic_backend"
STUB = "stub"

# Model libraries the mode treats as absent. setec_run's dispatcher refuses a surface
# whose required dependencies include one of these (it re-exports this set as
# HERMETIC_MODEL_MODULES).
MODEL_MODULES = frozenset({"torch", "transformers", "sentence_transformers"})


def stub_active() -> bool:
    """True only when ``setec_hermetic_backend`` is exactly ``stub``, read now."""
    return os.environ.get(MODE_ENV) == STUB


# Rule A (behave as absent): the absent-dependency reason is kept and this suffix
# names the mode (owner decision 1, the spec's default). Changing the wording here
# changes every rule-A site.
ABSENT_SUFFIX = f" ({MODE_ENV}={STUB})"


def absent_reason(reason: str) -> str:
    """The absent-dependency ``reason`` with the mode named when the mode is on;
    unchanged with the mode off."""
    return reason + ABSENT_SUFFIX if stub_active() else reason


def disabled_message(what: str) -> str:
    """The refusal text a rule-R site raises, e.g. ``disabled_message("the embedding
    backend")``. Every site names the mode the same way, so tests and operators can
    match one prefix."""
    return f"{MODE_ENV}={STUB}: {what} is disabled."
