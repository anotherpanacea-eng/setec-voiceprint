"""CB-13 follow-on units: call-time re-checks (A1), the legacy MiniLM Tier 3 (S2)
and the surprisal launchers' torch probes (S10).

Spec: specs/svp-hermetic-construction-sites.md, with the review amendments A1-A3.

Under ``setec_hermetic_backend=stub`` these paths must refuse, or behave exactly as
if the dependency were absent, before importing a model library, reusing a cached
model or sending a request, including for an object built before the mode was set.
Nothing is substituted and the mode off is unchanged.

The subprocess cases install a ``sitecustomize`` import hook (in a ``PYTHONPATH``
directory) that intercepts the poisoned dotted names, records each attempt in a
marker file and raises ``ImportError``. A hook on ``sys.meta_path`` intercepts
``google.genai`` whatever ``google`` package is installed, and a positive control
proves the hook fires in the same environment. All text is synthetic. No model is
loaded and no request is sent.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

import judge_backends  # type: ignore
import narrative_judge as nj  # type: ignore
import variance_audit as va  # type: ignore
from setec.core import hermetic
from setec.surfaces import rewriting_invariance_audit as ria

SCRIPTS = Path(__file__).resolve().parents[1]
A1_STAGE = SCRIPTS / "replication" / "stages" / "a1_prompt_extraction.py"
MODE = hermetic.MODE_ENV
POISONED = ("torch", "transformers", "sentence_transformers", "anthropic", "openai",
            "google.genai", "mutual_implication_score")
PROVIDERS = ("anthropic", "openai", "gemini")


def _load_a1():
    import importlib.util
    spec = importlib.util.spec_from_file_location("cb13_a1_prompt_extraction", A1_STAGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


a1 = _load_a1()


def _sentences() -> list[str]:
    return [
        "The ferry left the harbor before the bell rang.",
        "A gull watched the keeper count the crates on the pier.",
        "Fog covered the north wall until the late afternoon.",
        "Nobody remembered who planted the pear trees by the road.",
        "The ledger on the desk was green and almost full.",
    ]


def _doc(seed: int) -> str:
    import random
    nouns = "gull ferry ledger harbor bell lighthouse keeper fog pear wall island".split()

    def para(k: int) -> str:
        r = random.Random(seed * 100 + k)
        return " ".join(
            f"The {r.choice(nouns)} near the {r.choice(nouns)} was "
            f"{r.choice(['quiet', 'late', 'grey', 'small', 'early'])} again."
            for _ in range(12))

    return "\n\n".join(para(k) for k in range(6)) + "\n"


class _Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *a, **k):
        self.calls.append((a, k))
        return self


# ---------- A1: the API judge's returned function --------------------------------


def _make_judge(provider: str):
    return judge_backends.make_api_judge(
        provider, model="synthetic-model", system_preamble="", user_prompt="",
        temperature=0.0, max_tokens=16, build_user_content=lambda _u, _i: "content",
        build_result=lambda payload, *_a: payload, judge_error=nj.JudgeError,
        extract_json=lambda _t: {"ok": True},
    )


@pytest.mark.parametrize("provider", judge_backends.PROVIDERS)
def test_api_judge_built_before_the_mode_refuses_at_call(monkeypatch, provider):
    sent = _Recorder()
    monkeypatch.setattr(judge_backends, "_provider_setup",
                        lambda *_a, **_k: (None, sent, lambda _r: ("{}", {})))
    monkeypatch.delenv(MODE, raising=False)
    run = _make_judge(provider)
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(nj.JudgeError, match=f"^{MODE}=stub: the {provider} API judge"):
        run("synthetic input")
    assert sent.calls == []
    monkeypatch.delenv(MODE)
    assert run("synthetic input") == {"ok": True}
    assert len(sent.calls) == 1


# ---------- A1/S6: the rewrite function --------------------------------------------


class _FakeAnthropicModule(types.ModuleType):
    """A recording stand-in for the SDK: records construction and every request."""

    def __init__(self):
        super().__init__("anthropic")
        self.constructed = 0
        self.requests = []
        outer = self

        class _Messages:
            def create(self, **kwargs):
                outer.requests.append(kwargs)
                return SimpleNamespace(content=[SimpleNamespace(type="text", text="rewritten")])

        class Anthropic:
            def __init__(self, *a, **k):
                outer.constructed += 1
                self.messages = _Messages()

        self.Anthropic = Anthropic


def test_rewrite_backend_refuses_before_sdk_import(monkeypatch):
    class _Poison(types.ModuleType):
        def __getattr__(self, name):
            raise AssertionError(f"tripwire: anthropic.{name} touched")

    monkeypatch.setitem(sys.modules, "anthropic", _Poison("anthropic"))
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(ria.RewriteError, match=f"^{MODE}=stub: the anthropic rewrite"):
        ria.build_rewrite_fn("synthetic-model")


def test_rewrite_fn_built_before_the_mode_refuses_at_call(monkeypatch):
    fake = _FakeAnthropicModule()
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.delenv(MODE, raising=False)
    fn = ria.build_rewrite_fn("synthetic-model")
    assert fake.constructed == 1
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(ria.RewriteError, match=f"^{MODE}=stub"):
        fn("A synthetic sentence.")
    assert fake.requests == []
    monkeypatch.delenv(MODE)
    assert fn("A synthetic sentence.") == "rewritten"
    assert len(fake.requests) == 1


# ---------- A1/S9: the prompt-extraction callable -----------------------------------


def _fake_provider_modules(monkeypatch):
    """Recording stand-ins for the three SDKs; returns the shared request log."""
    requests = []

    def _ok(text):
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)],
            choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
            text=text)

    class _Anth:
        def __init__(self, *a, **k):
            self.messages = SimpleNamespace(
                create=lambda **kw: requests.append(("anthropic", kw)) or _ok("p"))

    class _OpenAI:
        def __init__(self, *a, **k):
            self.chat = SimpleNamespace(completions=SimpleNamespace(
                create=lambda **kw: requests.append(("openai", kw)) or _ok("p")))

    class _GenaiClient:
        def __init__(self, *a, **k):
            self.models = SimpleNamespace(
                generate_content=lambda **kw: requests.append(("gemini", kw)) or _ok("p"))

    anth = types.ModuleType("anthropic")
    anth.Anthropic = _Anth
    oai = types.ModuleType("openai")
    oai.OpenAI = _OpenAI
    genai = types.ModuleType("google.genai")
    genai.Client = _GenaiClient
    google = types.ModuleType("google")
    google.genai = genai
    monkeypatch.setitem(sys.modules, "anthropic", anth)
    monkeypatch.setitem(sys.modules, "openai", oai)
    monkeypatch.setitem(sys.modules, "google", google)
    monkeypatch.setitem(sys.modules, "google.genai", genai)
    monkeypatch.setenv("GOOGLE_API_KEY", "synthetic-not-a-key")
    return requests


def _a1_args(kind):
    return SimpleNamespace(judge=kind, judge_model="synthetic-model", judge_temperature=0.3)


@pytest.mark.parametrize("kind", PROVIDERS)
def test_prompt_extraction_refuses_before_sdk_import(monkeypatch, kind):
    for name in ("anthropic", "openai", "google", "google.genai"):
        monkeypatch.setitem(sys.modules, name, None)    # any import now raises ImportError
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(a1.JudgeError, match=f"^{MODE}=stub: the {kind} prompt-extraction"):
        a1.build_a1_judge(_a1_args(kind))


@pytest.mark.parametrize("kind", PROVIDERS)
def test_prompt_extraction_callable_built_before_the_mode_refuses_at_call(monkeypatch, kind):
    requests = _fake_provider_modules(monkeypatch)
    monkeypatch.delenv(MODE, raising=False)
    run = a1.build_a1_judge(_a1_args(kind))
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(a1.JudgeError, match=f"^{MODE}=stub"):
        run("synthetic story")
    assert requests == []
    monkeypatch.delenv(MODE)
    assert run("synthetic story") == "p"
    assert [r[0] for r in requests] == [kind]


# ---------- S2: variance_audit legacy MiniLM Tier 3 ---------------------------------


class _RecordingST:
    def __init__(self):
        self.encoded = 0

    def encode(self, sentences, **_k):
        self.encoded += 1
        import numpy as np
        return np.eye(len(sentences), dtype="float32")


def _tier3(monkeypatch, *, mode, has_st, cached):
    if mode:
        monkeypatch.setenv(MODE, "stub")
    else:
        monkeypatch.delenv(MODE, raising=False)
    monkeypatch.setattr(va, "HAS_ST", has_st)
    monkeypatch.setattr(va, "_ST_MODEL", cached)
    text = " ".join(_sentences() * 4)
    return va.audit_text(text, do_tier2=False, do_tier3=True)["tier3"]


def test_minilm_cache_warmed_before_the_mode_is_not_used(monkeypatch):
    """A2: a MiniLM loaded with the mode off is not reused once the mode is set, and
    Tier 3 equals a run on a machine without sentence-transformers."""
    fake = _RecordingST()
    on = _tier3(monkeypatch, mode=True, has_st=True, cached=fake)
    assert fake.encoded == 0
    absent = _tier3(monkeypatch, mode=False, has_st=False, cached=None)
    assert on == absent


def test_minilm_is_not_constructed_under_the_mode(monkeypatch):
    built = _Recorder()
    st_mod = types.ModuleType("sentence_transformers")
    st_mod.SentenceTransformer = built
    monkeypatch.setitem(sys.modules, "sentence_transformers", st_mod)
    on = _tier3(monkeypatch, mode=True, has_st=True, cached=None)
    assert built.calls == []
    assert on == _tier3(monkeypatch, mode=False, has_st=False, cached=None)


def test_minilm_probe_imported_under_the_mode_runs_once_the_mode_clears(monkeypatch):
    """Review P2: importing under the mode must not disable MiniLM for the module's
    lifetime. The probe is deferred, and runs as before on the first mode-off call."""
    monkeypatch.setattr(va, "HAS_ST", None)            # as left by an import under the mode
    monkeypatch.setattr(va, "_probe_st", lambda: True)
    monkeypatch.setenv(MODE, "stub")
    assert va._st_available() is False
    assert va.HAS_ST is None                           # not probed under the mode
    monkeypatch.delenv(MODE)
    assert va._st_available() is True
    assert va.HAS_ST is True


def test_minilm_mode_off_still_uses_the_cached_model(monkeypatch):
    fake = _RecordingST()
    _tier3(monkeypatch, mode=False, has_st=True, cached=fake)
    assert fake.encoded >= 1


# ---------- subprocess harness ------------------------------------------------------


_SITECUSTOMIZE = '''\
import os, sys
_NAMES = set(filter(None, os.environ.get("CB13_POISON_NAMES", "").split(",")))
_DIR = os.environ.get("CB13_POISON_MARKERS")


class _CB13Poison:
    @staticmethod
    def find_spec(name, path=None, target=None):
        if name in _NAMES:
            if _DIR:
                with open(os.path.join(_DIR, name), "a", encoding="utf-8") as f:
                    f.write(name + " ")
            raise ImportError("poison: " + name + " imported under the CB-13 harness")
        return None


sys.meta_path.insert(0, _CB13Poison)
'''


@pytest.fixture
def harness(tmp_path):
    poison, markers, work = tmp_path / "poison", tmp_path / "markers", tmp_path / "work"
    for d in (poison, markers, work):
        d.mkdir()
    (poison / "sitecustomize.py").write_text(_SITECUSTOMIZE, encoding="utf-8")
    # An empty namespace portion: supplies a ``google`` parent when none is installed,
    # so the hook sees ``google.genai``; it never shadows an installed ``google``.
    (poison / "google").mkdir()
    (work / "target.txt").write_text(_doc(1), encoding="utf-8")
    with (work / "stories.jsonl").open("w", encoding="utf-8") as f:
        for i in range(2):
            f.write(json.dumps({"story_id": f"s{i}", "story_text": _doc(i + 5)}) + "\n")

    def run(*args: str, mode: str | None) -> subprocess.CompletedProcess:
        for m in markers.iterdir():
            m.unlink()
        # Windows upper-cases environment keys, so match the mode key case-insensitively.
        env = {k: v for k, v in os.environ.items() if k.upper() != MODE.upper()}
        if mode is not None:
            env[MODE] = mode
        env.update(PYTHONPATH=str(poison), CB13_POISON_MARKERS=str(markers),
                   CB13_POISON_NAMES=",".join(POISONED), PYTHONIOENCODING="utf-8",
                   HIP_VISIBLE_DEVICES="-1", CUDA_VISIBLE_DEVICES="-1")
        argv = list(args)
        if argv[0].endswith(".py") and not os.path.isabs(argv[0]):
            argv[0] = str(SCRIPTS / argv[0])
        return subprocess.run([sys.executable, *argv], cwd=work, env=env,
                              capture_output=True, text=True, encoding="utf-8",
                              timeout=300)

    run.markers = lambda: sorted(p.name for p in markers.iterdir())
    run.attempts = lambda name: (
        len((markers / name).read_text(encoding="utf-8").split())
        if (markers / name).exists() else 0)
    run.work = work
    return run


@pytest.mark.parametrize("name", POISONED)
def test_poison_hook_positive_control(harness, name):
    proc = harness("-c", f"import {name}", mode="stub")
    assert proc.returncode != 0
    assert "poison:" in proc.stderr
    assert harness.markers() == [name]


# rewriting_invariance_audit (S6 refusal, CLI scoped per review A5)

def test_rewrite_cli_refuses_without_import(harness):
    proc = harness("rewriting_invariance_audit.py", "target.txt", "--judge",
                   "synthetic-model", "--json", mode="stub")
    assert proc.returncode == 1, proc.stderr
    assert proc.stderr.strip() == (
        f"Rewrite backend error: {MODE}=stub: the anthropic rewrite backend is disabled.")
    assert proc.stdout == ""
    assert harness.markers() == []


def test_rewrite_cli_mode_off_failure_is_unchanged(harness):
    """Mode off, SDK unimportable: the import is attempted and the construction
    error still propagates as before (the new handler is scoped to the mode)."""
    proc = harness("rewriting_invariance_audit.py", "target.txt", "--judge",
                   "synthetic-model", "--json", mode=None)
    assert proc.returncode != 0
    assert harness.markers() == ["anthropic"]
    assert "Traceback" in proc.stderr and "RewriteError" in proc.stderr
    assert MODE not in proc.stderr


# a1_prompt_extraction (S9 refusal)

@pytest.mark.parametrize("kind", PROVIDERS)
def test_prompt_extraction_cli_refuses_before_reading_stories(harness, kind):
    proc = harness(str(A1_STAGE), "--human-corpus", "stories.jsonl", "--output-dir", "out",
                   "--judge", kind, "--judge-model", "synthetic-model", mode="stub")
    assert proc.returncode == 2, proc.stderr
    assert proc.stderr.strip() == (
        f"error: {MODE}=stub: the {kind} prompt-extraction judge is disabled.")
    assert not (harness.work / "out" / "prompts.jsonl").exists()
    assert harness.markers() == []


def test_prompt_extraction_mock_judge_still_runs_under_the_mode(harness):
    proc = harness(str(A1_STAGE), "--human-corpus", "stories.jsonl", "--output-dir", "out",
                   "--judge", "mock", mode="stub")
    assert proc.returncode == 0, proc.stderr
    rows = (harness.work / "out" / "prompts.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 2
    assert harness.markers() == []


@pytest.mark.parametrize("kind", ["anthropic", "openai"])
def test_prompt_extraction_mode_off_failure_is_unchanged(harness, kind):
    proc = harness(str(A1_STAGE), "--human-corpus", "stories.jsonl", "--output-dir", "out",
                   "--judge", kind, "--judge-model", "synthetic-model", mode=None)
    assert proc.returncode != 0
    assert harness.markers() == [kind]
    assert "Traceback" in proc.stderr and "JudgeError" in proc.stderr


# variance_audit (S2)

def _variance(harness, mode):
    proc = harness("variance_audit.py", "target.txt", "--no-tier2", "--json", mode=mode)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


# spaCy's thinc probes ``import torch`` in a try/except when the core tier loads.
# spaCy is not a hermetic target (spec section 2, "Out of the table"), so these two
# rows pin only the S2 site: sentence-transformers is never imported.
SPACY_TORCH_PROBE = {"torch"}


def test_variance_tier3_under_the_mode_skips_minilm_and_matches_absent(harness):
    on = _variance(harness, "stub")
    assert set(harness.markers()) <= SPACY_TORCH_PROBE
    off_absent = _variance(harness, None)                  # the hook makes ST unimportable
    assert "sentence_transformers" in harness.markers()
    assert on["results"]["audit"]["tier3"] == off_absent["results"]["audit"]["tier3"]
    assert on["results"]["audit"]["tier3"]["adjacent_cosine"]["method"] == "tfidf-cosine"


def test_manuscript_audit_under_the_mode_does_not_import_sentence_transformers(harness):
    proc = harness("manuscript_audit.py", "target.txt", "--json", mode="stub")
    assert proc.returncode == 0, proc.stderr
    assert set(harness.markers()) <= SPACY_TORCH_PROBE


# surprisal launchers (S10)

S10_LAUNCHERS = [
    ("fast_detect_curvature.py", [], "gpt2"),
    ("specdetect_audit.py", [], "gpt2"),
    ("structural_shuffle_audit.py", ["--scorer", "gpt2_medium"], "gpt2_medium"),
]


@pytest.mark.parametrize("launcher,extra,label", S10_LAUNCHERS)
def test_surprisal_launcher_refuses_before_the_torch_probe(harness, launcher, extra, label):
    import surprisal_backend as sb  # type: ignore
    if launcher == "fast_detect_curvature.py":
        import fast_detect_curvature as fdc  # type: ignore
        label = fdc.DEFAULT_MODEL
    proc = harness(launcher, "target.txt", *extra, mode="stub")
    assert proc.returncode == 3, proc.stderr
    assert proc.stderr.strip() == (
        f"error: backend construction failed ({label}): {sb.HERMETIC_REFUSAL}")
    assert harness.markers() == []


def test_surprisal_launchers_share_the_backend_message(monkeypatch):
    import surprisal_backend as sb  # type: ignore
    backend = sb.SurprisalBackend(model_id="gpt2")
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(sb.SurprisalBackendError) as exc:
        backend._load()
    assert str(exc.value) == sb.HERMETIC_REFUSAL
    assert sb.HERMETIC_REFUSAL == f"{MODE}=stub: the surprisal backend is disabled."


@pytest.mark.parametrize("launcher,extra,label", S10_LAUNCHERS)
def test_surprisal_launcher_mode_off_still_probes_torch(harness, launcher, extra, label):
    proc = harness(launcher, "target.txt", *extra, mode=None)
    assert proc.returncode == 2, proc.stderr
    assert "torch" in harness.markers()
    assert "requirements-surprisal.txt" in proc.stderr
    assert MODE not in proc.stderr


def test_structural_shuffle_invalid_scorer_still_wins_under_the_mode(harness):
    proc = harness("structural_shuffle_audit.py", "target.txt", "--scorer",
                   "not-a-registered-scorer", mode="stub")
    assert proc.returncode == 3
    assert "does not resolve" in proc.stderr
    assert MODE not in proc.stderr
    assert harness.markers() == []


# storyscope_atlas operator steps (S7 batch client, S8 headless claude CLI)

def _atlas():
    from setec.calibration import storyscope_atlas as sa
    return sa


@pytest.mark.parametrize("argv,what", [
    (["submit", "--step", "cards", "--max-usd", "1"], "the anthropic batch client"),
    (["collect", "--step", "cards"], "the anthropic batch client"),
    (["headless", "--step", "cards", "--claude", "synthetic-claude"], "the headless claude CLI"),
])
def test_atlas_network_steps_refuse_before_reading_importing_or_launching(
        monkeypatch, tmp_path, capsys, argv, what):
    sa = _atlas()

    def tripwire(*_a, **_k):
        raise AssertionError("tripwire: reached past the hermetic check")

    class _Poison(types.ModuleType):
        def __getattr__(self, name):
            raise AssertionError(f"tripwire: anthropic.{name} touched")

    monkeypatch.setitem(sys.modules, "anthropic", _Poison("anthropic"))
    for name in ("check_budget", "_verified_meta", "_state", "_read_jsonl"):
        monkeypatch.setattr(sa, name, tripwire)
    monkeypatch.setattr(sa.shutil, "which", tripwire)
    monkeypatch.setattr(sa.subprocess, "run", tripwire)
    monkeypatch.setenv(MODE, "stub")
    rc = sa.main([argv[0], "--run", str(tmp_path / "run"), *argv[1:]])
    assert rc == 2
    assert capsys.readouterr().err.strip() == f"refused: {MODE}=stub: {what} is disabled."


@pytest.mark.parametrize("argv", [
    ["submit", "--step", "cards", "--max-usd", "1"],
    ["collect", "--step", "cards"],
    ["headless", "--step", "cards", "--claude", "synthetic-claude"],
])
def test_atlas_network_steps_mode_off_unchanged(monkeypatch, tmp_path, capsys, argv):
    """Mode off on an empty run directory: the step's own validation refuses first,
    exactly as before, and nothing names the mode."""
    sa = _atlas()
    monkeypatch.delenv(MODE, raising=False)
    rc = sa.main([argv[0], "--run", str(tmp_path / "run"), *argv[1:]])
    assert rc == 2
    assert capsys.readouterr().err.strip() == (
        "refused: no built requests for cards; run build first")


@pytest.mark.parametrize("argv,what", [
    (["submit", "--step", "cards", "--max-usd", "1"], "the anthropic batch client"),
    (["collect", "--step", "cards"], "the anthropic batch client"),
    (["headless", "--step", "cards", "--claude", "synthetic-claude"], "the headless claude CLI"),
])
def test_atlas_cli_refuses_without_import(harness, argv, what):
    """Fresh process, import hook active: a step that imported the SDK before its
    check would leave an ``anthropic`` marker (the in-process test cannot see a bare
    import of a preloaded module)."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); "
            "from setec.calibration import storyscope_atlas as m; "
            "sys.exit(m.main(sys.argv[2:]))")
    proc = harness("-c", code, str(SCRIPTS), argv[0], "--run", "run", *argv[1:],
                   mode="stub")
    assert proc.returncode == 2, proc.stderr
    assert proc.stderr.strip() == f"refused: {MODE}=stub: {what} is disabled."
    assert harness.markers() == []


def test_minilm_import_under_the_mode_defers_one_probe_to_mode_off(harness):
    """Review P3: in a fresh process, importing variance_audit under the mode leaves
    the probe unrun (no import attempt); clearing the mode runs it once, and an
    ImportError result is remembered rather than retried."""
    code = (
        "import os, sys; sys.path.insert(0, sys.argv[1]); "
        "m = os.path.join(os.environ['CB13_POISON_MARKERS'], 'sentence_transformers'); "
        "n = lambda: len(open(m, encoding='utf-8').read().split()) if os.path.exists(m) else 0; "
        "import variance_audit as va; "
        "print('import', va.HAS_ST, n()); "
        "print('stub', va._st_available(), n()); "
        f"os.environ.pop({MODE!r}); "
        "print('off1', va._st_available(), n()); "
        "print('off2', va._st_available(), n()); "
        "print('state', va.HAS_ST)")
    proc = harness("-c", code, str(SCRIPTS), mode="stub")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == [
        "import", "None", "0", "stub", "False", "0",
        "off1", "False", "1", "off2", "False", "1", "state", "False"]


class _Reached(Exception):
    pass


@pytest.mark.parametrize("step", ["submit", "collect"])
def test_atlas_batch_steps_mode_off_still_reach_the_sdk(monkeypatch, tmp_path, step):
    """Mode off, run validation stubbed to pass: the step goes on to build the SDK
    client exactly as before (the client constructor here stops the run)."""
    sa = _atlas()
    built = []

    class _Anthropic:
        def __init__(self, *a, **k):
            built.append(step)
            raise _Reached()

    fake = types.ModuleType("anthropic")
    fake.Anthropic = _Anthropic
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.setattr(sa, "check_budget", lambda *_a, **_k: {})
    monkeypatch.setattr(sa, "_verified_meta", lambda *_a, **_k: {})
    monkeypatch.setattr(sa, "_read_jsonl", lambda *_a, **_k: [])
    monkeypatch.setattr(sa, "_state", lambda *_a, **_k: {"steps": {"cards": {"batch_id": "b"}}})
    monkeypatch.delenv(MODE, raising=False)
    argv = [step, "--run", str(tmp_path / "run"), "--step", "cards"]
    if step == "submit":
        argv += ["--max-usd", "1"]
    with pytest.raises(_Reached):
        sa.main(argv)
    assert built == [step]


# ---------- S3 to S5: local checkpoint loaders; S11: dependency survey ---------------

def _strip_suffix(text: str) -> str:
    assert text.endswith(hermetic.ABSENT_SUFFIX), text
    return text[: -len(hermetic.ABSENT_SUFFIX)]


# S3 edit_magnitude_audit (rule R)

def test_edit_magnitude_loader_refuses_before_path_or_import(monkeypatch):
    from setec.surfaces import edit_magnitude_audit as ema
    monkeypatch.setitem(sys.modules, "transformers", None)
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(ema.EditMagnitudeModelError,
                       match=f"^{MODE}=stub: the calibrated edit-magnitude model"):
        ema.default_load_model("no/such/checkpoint")


def test_edit_magnitude_model_loaded_before_the_mode_is_not_used(monkeypatch):
    from setec.surfaces import edit_magnitude_audit as ema

    class _Model:
        def __getattr__(self, name):
            raise AssertionError(f"tripwire: model.{name} touched")

    monkeypatch.setitem(sys.modules, "torch", None)
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(ema.EditMagnitudeModelError, match=f"^{MODE}=stub"):
        ema.default_score_fn(_Model(), "A synthetic sentence.")


def test_edit_magnitude_cli_refuses_without_import(harness):
    (harness.work / "ckpt").mkdir()
    proc = harness("edit_magnitude_audit.py", "target.txt", "--model", "ckpt", "--json",
                   mode="stub")
    assert proc.returncode == 3, proc.stderr
    assert proc.stderr.strip() == (
        f"error: {MODE}=stub: the calibrated edit-magnitude model is disabled.")
    assert harness.markers() == []


def test_edit_magnitude_cli_mode_off_still_reaches_the_import(harness):
    (harness.work / "ckpt").mkdir()
    proc = harness("edit_magnitude_audit.py", "target.txt", "--model", "ckpt", "--json",
                   mode=None)
    assert proc.returncode == 3, proc.stderr
    assert "transformers is not installed" in proc.stderr
    assert "transformers" in harness.markers()


def test_edit_magnitude_uncalibrated_path_still_runs_under_the_mode(harness):
    on = harness("edit_magnitude_audit.py", "target.txt", "--json", mode="stub")
    off = harness("edit_magnitude_audit.py", "target.txt", "--json", mode=None)
    assert on.returncode == off.returncode == 0, on.stderr
    assert json.loads(on.stdout)["results"] == json.loads(off.stdout)["results"]


# S4 biber_features (rule A)

def _biber(harness, mode):
    proc = harness("biber_features.py", "target.txt", "--json", mode=mode)
    return proc, json.loads(proc.stdout)


def test_biber_abstains_as_absent_without_import(harness):
    proc, on = _biber(harness, "stub")
    assert proc.returncode == 3
    assert on["reason_category"] == "missing_dependency", on
    assert harness.markers() == []
    off_proc, off = _biber(harness, None)              # the hook makes torch unimportable
    assert off_proc.returncode == 3
    assert "torch" in harness.markers()
    assert _strip_suffix(on.pop("reason")) == off.pop("reason")
    assert on == off


# S5 period_ruler (rule A)

def _period_rows(harness):
    def rows(field, base):
        out = []
        for i in range(6):
            row = {field: base + 10 * i, "text": _doc(20 + i + (0 if field == "year" else 50)),
                   "group": f"g{i % 3}"}
            out.append(json.dumps(row))
        return "\n".join(out) + "\n"
    (harness.work / "cand.jsonl").write_text(rows("target_year", 1850), encoding="utf-8")
    (harness.work / "ref.jsonl").write_text(rows("year", 1850), encoding="utf-8")


def _period(harness, mode):
    proc = harness("period_ruler.py", "--candidates", "cand.jsonl", "--reference", "ref.jsonl",
                   "--channels", "date", "--json", mode=mode)
    return proc, json.loads(proc.stdout)


def test_period_ruler_abstains_as_absent_without_import(harness):
    _period_rows(harness)
    on_proc, on = _period(harness, "stub")
    assert on_proc.returncode == 3
    assert on["reason_category"] == "missing_dependency", on
    assert harness.markers() == []
    off_proc, off = _period(harness, None)
    assert off_proc.returncode == 3
    assert "torch" in harness.markers()
    assert _strip_suffix(on.pop("reason")) == off.pop("reason")
    assert on == off


def test_period_ruler_loader_returns_absent_before_construction(monkeypatch):
    """With torch and transformers importable (fakes), the mode returns None before
    any instrument is built; with the mode off the instruments are built as before."""
    import period_ruler as pr  # type: ignore

    def tripwire(*_a, **_k):
        raise AssertionError("tripwire: Chronologic instrument constructed")

    monkeypatch.setitem(sys.modules, "torch", types.ModuleType("torch"))
    monkeypatch.setitem(sys.modules, "transformers", types.ModuleType("transformers"))
    monkeypatch.setattr(pr, "_ChronologicDate", tripwire)
    monkeypatch.setattr(pr, "_ChronologicAuthenticity", tripwire)
    monkeypatch.setenv(MODE, "stub")
    assert pr._load_scorers(("date", "authenticity"), None) is None
    monkeypatch.delenv(MODE)
    with pytest.raises(AssertionError, match="tripwire"):
        pr._load_scorers(("date",), None)


# S11 dependency_check (rule A, owner default: report model libraries as absent)

def _deps(survey):
    found = {}

    def walk(node):
        if isinstance(node, dict):
            if "import_name" in node and "installed" in node:
                found.setdefault(node["import_name"], []).append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(survey)
    return found


def test_dependency_check_reports_model_libraries_absent_without_import(harness):
    """The surprisal tier holds the model libraries and no spaCy, so the mode-on survey
    must attempt none of them (torch and transformers are in it); mode off (the hook makes them unimportable) attempts
    them directly. Both report the same missing rows and exit 1."""
    on_proc, on = _survey_tier(harness, "stub")
    assert harness.markers() == []
    off_proc, off = _survey_tier(harness, None)
    assert {"torch", "transformers"} <= set(harness.markers())
    assert on_proc.returncode == off_proc.returncode == 1
    on_deps, off_deps = _deps(on), _deps(off)
    assert {"torch", "transformers"} <= on_deps.keys()
    for name in hermetic.MODEL_MODULES & on_deps.keys():
        for row in on_deps[name]:
            assert row["installed"] is False and row["version"] is None
            assert row["error"] == f"No module named '{name}'" + hermetic.ABSENT_SUFFIX
            row["error"] = None
        for row in off_deps.get(name, []):
            assert row["installed"] is False and row["version"] is None
            row["error"] = None
    assert on == off


def _survey_tier(harness, mode, tier="surprisal"):
    proc = harness("dependency_check.py", "--tier", tier, "--json", mode=mode)
    return proc, json.loads(proc.stdout)


def test_dependency_check_optional_tier_reports_sentence_transformers_absent(harness):
    """sentence_transformers sits in the optional tier, which the surprisal-tier test
    above never surveys. Mode on must report it absent without importing it; mode off
    attempts it (the hook makes it unimportable). Rows match apart from the suffix."""
    _, on = _survey_tier(harness, "stub", tier="optional")
    assert "sentence_transformers" not in harness.markers()
    _, off = _survey_tier(harness, None, tier="optional")
    assert "sentence_transformers" in harness.markers()
    # The row appears under python_deps and again under missing_optional.
    on_rows, off_rows = _deps(on)["sentence_transformers"], _deps(off)["sentence_transformers"]
    assert on_rows and len(on_rows) == len(off_rows)
    for on_row, off_row in zip(on_rows, off_rows):
        assert on_row["installed"] is False and off_row["installed"] is False
        assert on_row["error"] == ("No module named 'sentence_transformers'"
                                   + hermetic.ABSENT_SUFFIX)
        on_row["error"] = off_row["error"] = None
        assert on_row == off_row


def test_dependency_check_gives_no_install_advice_for_mode_disabled_rows(harness):
    """Installing torch or transformers cannot clear a row the stub mode disables, so
    the terminal survey names the mode instead of install advice, and --suggest
    proposes no install for them. Mode off keeps the ordinary install advice."""
    on = harness("dependency_check.py", "--tier", "surprisal", mode="stub")
    assert "Mode: setec_hermetic_backend=stub" in on.stdout
    assert "(disabled by stub mode)" in on.stdout
    sug = harness("dependency_check.py", "--tier", "surprisal", "--suggest", mode="stub")
    assert "setec_hermetic_backend=stub is on" in sug.stdout
    # Other surprisal-tier packages (tokenizers, ...) depend on the host; branch on
    # what the stub survey itself reports missing besides the disabled rows.
    _, survey = _survey_tier(harness, "stub")
    (tier,) = survey["tiers"]
    others = [r["pip_name"] for r in tier["python_deps"] if not r["installed"]
              and not r["optional"] and r["import_name"] not in hermetic.MODEL_MODULES]
    pip_lines = [ln for ln in sug.stdout.splitlines() if ln.startswith("pip install")]
    assert all("-r " not in ln and "torch" not in ln.split()
               and "transformers" not in ln.split() for ln in pip_lines)
    if others:
        assert any(set(others) <= set(ln.split()) for ln in pip_lines)
        assert "the rest are disabled by setec_hermetic_backend=stub" in on.stdout
    else:
        assert pip_lines == []
        assert "to fix missing required deps" not in on.stdout
        assert "unset it to use this tier" in on.stdout
    off = harness("dependency_check.py", "--tier", "surprisal", mode=None)
    assert "Mode: setec_hermetic_backend" not in off.stdout
    assert "to fix missing required deps" in off.stdout
    sug_off = harness("dependency_check.py", "--tier", "surprisal", "--suggest", mode=None)
    assert "pip install" in sug_off.stdout
