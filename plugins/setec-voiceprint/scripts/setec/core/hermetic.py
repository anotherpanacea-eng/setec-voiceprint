"""setec.core.hermetic: the single definition of ``setec_hermetic_backend=stub``.

Per ``specs/svp-hermetic-construction-sites.md`` (CB-13) section 1.1. Stdlib only, and
it must stay that way: every model construction site imports this module before it
imports a model library, so anything heavy here would defeat the check.

Under the mode, a site that is *required* (rule R) raises its own existing error type
with ``disabled_message(...)`` before it imports a model library, reads a cached model
or constructs a client. A site that is *optional* (rule A) takes the path it already
takes when the dependency is not installed. Nothing is substituted: no fake vectors,
scores or judgments. With the mode off nothing changes.

The variable is read at each call, never cached at import. Sites check where they
construct a model or client, so set the mode before building one: an object built with
the mode off is not re-checked when it is used.
"""

from __future__ import annotations

import os

MODE_ENV = "setec_hermetic_backend"

# Model libraries the mode treats as absent. setec_run's dispatcher refuses a surface
# whose required dependencies include one of these; dependency_check reports them missing.
MODEL_MODULES = frozenset({"torch", "transformers", "sentence_transformers"})


def stub_active() -> bool:
    """True only when ``setec_hermetic_backend`` is exactly ``stub``, read now."""
    return os.environ.get(MODE_ENV) == "stub"


def absent_reason(reason: str) -> str:
    """Rule A: the absent-dependency ``reason`` with the mode named when the mode is
    on; unchanged with the mode off. Every rule-A site takes its wording from here."""
    return f"{reason} ({MODE_ENV}=stub)" if stub_active() else reason


def disabled_message(what: str) -> str:
    """Rule R: the refusal text, e.g. ``disabled_message("the embedding backend")``.
    Every site names the mode the same way, so tests and operators can match one
    prefix."""
    return f"{MODE_ENV}=stub: {what} is disabled."
