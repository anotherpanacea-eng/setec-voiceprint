"""VP-COLAB-1. Real audit/envelope paths with synthetic scores, no weights or network."""
import ast
import builtins
import importlib.util
import json
import math
import tempfile
import re
import socket
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile, ZIP_DEFLATED

import pytest

from conftest import run_offline_python_probe
from setec.core import remote_bundle as rb
from setec.paths import scripts_dir

ROOT = scripts_dir().parents[2]
CLI = ROOT / "tools/setec_remote.py"
NOTEBOOK = ROOT / "notebooks/vp_remote_surprisal.ipynb"
spec = importlib.util.spec_from_file_location("setec_remote", CLI)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)

SUR, BIN, LAP = "surprisal_audit", "binoculars_audit", "lapd_audit"
TOOLS = (SUR, BIN, LAP)
COMMIT = "a" * 40
FIRST, SECOND = "input-001.json", "input-002.json"


def confirm(prompt):
    return re.search("[0-9a-f]{16}", prompt)[0]


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    def refuse(*args, **kwargs):
        pytest.fail("unexpected network access")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setenv("setec_hermetic_backend", "stub")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(cli, "installed", lambda: ("1.133.0", COMMIT))


def options(tool):
    ids = ["gpt2"] if tool == SUR else ["smollm2_360m", "smollm2_360m_instruct"]
    return dict(tool=tool, models=dict(zip(rb.ROLES[tool], map(rb.resolve_model, ids))),
                provenance="synthetic", setec_version="1.133.0", setec_commit=COMMIT,
                confirm_fn=confirm)


def pack(tmp, tool=SUR, count=2, **changes):
    files = [tmp / f"secret-{i}.txt" for i in range(count)]
    for i, file in enumerate(files):
        file.write_bytes(f"One two café {i}\r\n".encode())
    return rb.pack_bundle(files, output_dir=tmp, **(options(tool) | changes))


@pytest.mark.parametrize("tool", TOOLS)
def test_pack_boundaries(tmp_path, tool):
    opts = options(tool)
    role = next(iter(opts["models"]))
    for patch in ({"revision": None}, {"revision": "b" * 40}, {"id": "private/model"}):
        models = deepcopy(opts["models"])
        models[role].update(patch)
        with pytest.raises(ValueError):
            pack(tmp_path, tool, models=models)
    for key in ("output", "threshold_low", "licenses_text", "does_not_license", "target_path"):
        with pytest.raises(ValueError, match="param"):
            pack(tmp_path, tool, params={key: "forbidden"})
    for bad in (dict(provenance="own_private"), dict(dtype="auto"), dict(confirm_fn=lambda _: "yes")):
        with pytest.raises(ValueError):
            pack(tmp_path, tool, **bad)
    assert not list(tmp_path.glob("*.zip"))


@pytest.mark.parametrize("tool,params", [
    (SUR, {"stride": 0}), (SUR, {"top_k": False}), (SUR, {"window_size": -1}),
    (SUR, {"sliding_window": 1}), (BIN, {"top_k": 1}), (LAP, {"max_tokens": 1}),
    (LAP, {"max_tokens": 2.1}), (LAP, {"per_position": "true"}), (LAP, {"load_mode": "cpu"}),
])
def test_param_types(tmp_path, tool, params):
    with pytest.raises(ValueError, match="param"):
        pack(tmp_path, tool, params=params)


def test_lapd_rejects_cross_pair_and_accepts_inkling(tmp_path):
    models = options(LAP)["models"]
    models["base"] = rb.resolve_model("inkling_2_mini")
    with pytest.raises(ValueError, match="pair"):
        pack(tmp_path, LAP, models=models)
    models["aligned"] = rb.resolve_model("inkling_2_mini_instruct")
    job, _ = rb.read_bundle(pack(tmp_path, LAP, models=models))
    assert rb.ALLOWED_MODELS[job["models"]["base"]["id"]]["min_vram_gb"] == 40


@pytest.mark.parametrize("tool", TOOLS)
def test_preview_consent_and_anonymous_bytes(tmp_path, capsys, tool):
    files = [tmp_path / "personal-α.txt", tmp_path / "another.txt"]
    for f in files:
        f.write_bytes(b"One two\r\n")
    opts = options(tool) | dict(output_dir=tmp_path / "out")
    assert rb.pack_bundle(files, **opts, dry_run=True) is None
    assert not opts["output_dir"].exists()
    preview = capsys.readouterr().out
    for phrase in ("no protected-folder list found at", "personal-α", "2 words", "synthetic",
                   "18 bytes", "Google Colab VM", "terms", "deleted or reclaimed"):
        assert phrase in preview

    def change(prompt):
        files[0].write_bytes(b"changed")
        files[1].unlink()
        return confirm(prompt)

    opts["confirm_fn"] = change
    path = rb.pack_bundle(files, **opts)
    job, texts = rb.read_bundle(path)
    assert path.name == f"vp-remote-{job['job_id']}.zip"
    assert job["consent"]["confirmation"] == job["job_id"] and job["consent"]["confirmed_utc"]
    assert set(texts.values()) == {"One two\r\n"}
    with ZipFile(path) as z:
        assert sorted(z.namelist()) == ["README.txt", "inputs/input-001.txt", "inputs/input-002.txt", "job.json"]
        metadata = z.read("job.json") + z.read("README.txt")
        assert not any(x.encode() in metadata for x in (str(tmp_path), "personal-", "another.txt"))


def test_protected_paths_fail_before_any_read(tmp_path, monkeypatch):
    folder = tmp_path / "protected"
    folder.mkdir()
    private = folder / "sample.txt"
    public = tmp_path / "public.txt"
    private.touch()
    public.touch()
    listing = tmp_path / "setec-voiceprint/protected-folders.txt"
    listing.parent.mkdir()
    listing.write_text(str(folder))
    monkeypatch.setattr(Path, "read_bytes", lambda _: pytest.fail("Read before guard"))
    inputs = [private]
    alternate = tmp_path / "PROTECTED/sample.txt"
    if alternate.exists():
        inputs.append(alternate)
    for path in inputs:
        with pytest.raises(ValueError, match="protected"):
            rb.pack_bundle([public, path], **(options(SUR) | {"provenance": "public_domain"}))
    listing.write_text("nonexistent")
    with pytest.raises(OSError):
        rb.pack_bundle([public], **options(SUR))
    listing.unlink()
    with pytest.raises(OSError):
        rb.pack_bundle([tmp_path / "missing"], **options(SUR))
    with pytest.raises(OSError):
        rb.pack_bundle([public], protected_list=tmp_path, **options(SUR))


def test_protected_link(tmp_path):
    folder = tmp_path / "protected"
    folder.mkdir()
    (folder / "file").touch()
    link = tmp_path / "link"
    try:
        link.symlink_to(folder, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable")
    listing = tmp_path / "list"
    listing.write_text(str(folder))
    with pytest.raises(ValueError, match="protected"):
        rb.pack_bundle([link / "file"], protected_list=listing, **options(SUR))
    listing.unlink()
    listing.symlink_to(tmp_path / "absent")
    with pytest.raises(OSError):
        rb.pack_bundle([link / "file"], protected_list=listing, **options(SUR))


class Tokenizer:
    vocab_size = 3

    def get_vocab(self):
        return {"one": 0, "two": 1, "three": 2}

    def __call__(self, text, **kwargs):
        ids = ids_raw()
        if kwargs.get("return_tensors"):
            ids = [SimpleNamespace(tolist=ids_raw)]
        return {"input_ids": ids}


def ids_raw():
    return [0, 1, 2, 1]


class Model:
    config = SimpleNamespace(max_position_embeddings=10)

    def __init__(self, device):
        self.to(device)

    def to(self, device):
        self.device = "cuda:0" if device == "cuda" else device
        return self

    def parameters(self):
        return [self, self]


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.delenv("setec_hermetic_backend")
    state = SimpleNamespace(loads=[], calls=[], cuda=True, bf16=True)
    cuda = SimpleNamespace(is_available=lambda: state.cuda, get_device_name=lambda: "Test T4",
                           is_bf16_supported=lambda: state.bf16, get_device_capability=lambda: (8, 0))
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(cuda=cuda, __version__="2.test"))
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace(__version__="4.test"))

    def load(self):
        if self._model is None:
            state.loads.append((self.model_id, self.device, self.local_files_only))
            self._model, self._tokenizer = Model(self.device), Tokenizer()
            self._resolved_dtype_label = self.dtype
        return self._model, self._tokenizer

    def forward(self):
        model, _ = self._load()
        assert model.device.split(":")[0] == self.device
        state.calls.append(self.model_id)
        return list(map(math.log, [.2, .3, .5] if "Instruct" in self.model_id else [.5, .3, .2]))

    def series(self, text, **kwargs):
        forward(self)
        return [1., 2., 3.]

    def distributions(self, text):
        return [1., 2., 3.], [forward(self)] * 3, ids_raw()

    def window(self, ids, *, start, end):
        return [forward(self)] * (end - start - 1)

    monkeypatch.setattr(cli.SurprisalBackend, "_load", load)
    monkeypatch.setattr(cli.SurprisalBackend, "score_text", series)
    monkeypatch.setattr(cli.SurprisalBackend, "score_text_with_distributions", distributions)
    monkeypatch.setattr(cli.SurprisalBackend, "score_token_ids_window_log_probs", window)
    return state


def invoke(bundle, folder, *flags):
    return cli.main(["run", str(bundle), "--work-dir", str(folder), *map(str, flags)])


def archive(path):
    with ZipFile(path) as z:
        return {name: json.loads(z.read(name)) for name in z.namelist()}


def save(tmp, data):
    path = tmp / "edited.zip"
    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        for name, value in data.items():
            z.writestr(name, value if isinstance(value, bytes) else json.dumps(value))
    return path


@pytest.fixture(params=TOOLS)
def completed(request, tmp_path, fake):
    tool = request.param
    bundle = pack(tmp_path, tool)
    assert invoke(bundle, tmp_path) == 0
    return bundle, archive(tmp_path / "results.zip")


def test_real_envelopes_roundtrip_and_cli_import(completed, tmp_path, fake, monkeypatch):
    bundle, data = completed
    job, _ = rb.read_bundle(bundle)
    assert len(fake.loads) == len(job["models"])
    assert all(device == "cuda" for _, device, _ in fake.loads)
    assert len(fake.calls) == 2 * len(job["models"])
    assert set(data) == {"result.json", FIRST, SECOND}
    result = tmp_path / "results.zip"
    monkeypatch.setenv("setec_hermetic_backend", "stub")
    assert cli.main(["import", str(result), "--bundle", str(bundle), "--output-dir", str(tmp_path)]) == 0
    out = tmp_path / ("remote-" + job["job_id"])
    for name in (FIRST, SECOND):
        expected = data[name]
        expected["warnings"].append(rb.REMOTE_WARNING)
        assert json.loads((out / name).read_bytes()) == expected
    assert "Google Colab" in (out / "README.txt").read_text()
    assert json.loads((out / "result.json").read_bytes()) == data["result.json"]


def test_archive_failures_are_all_or_nothing(completed, tmp_path):
    bundle, data = completed
    original = data["result.json"]
    role = next(iter(original["execution"]["models"]))
    cases = [dict(data, **{"result.json": broken}) for broken in (b"{", [], None)]
    cases.append({**data, "../extra": {}})
    cases.append({**data, "input-003.json": {}})
    for field in ("job_id", "setec_commit", "setec_version", "tool"):
        cases.append({**data, "result.json": {**original, field: "b" * 40}})
    for key in ("id", "revision"):
        corrupt = deepcopy(data)
        corrupt["result.json"]["execution"]["models"][role]["identifier_block"][key] = "changed"
        cases.append(corrupt)
    for key in ("dtype", "torch", "transformers"):
        corrupt = deepcopy(data)
        corrupt["result.json"]["execution"][key] = "changed"
        cases.append(corrupt)
    for name in ("input-001.txt", "input-003.txt"):
        corrupt = deepcopy(data)
        corrupt["result.json"]["inputs"][1]["name"] = name
        cases.append(corrupt)
    for case in cases:
        with pytest.raises(ValueError):
            rb.import_results(save(tmp_path, case), bundle=bundle, output_dir=tmp_path)
        assert not list(tmp_path.glob("remote-*"))


def test_invalid_entries_are_isolated_and_retried(completed, tmp_path, fake):
    bundle, data = completed
    job, _ = rb.read_bundle(bundle)
    for i, error in enumerate(("missing", "bad json", "junk", "device", "role")):
        damaged = deepcopy(data)
        first = damaged["result.json"]["inputs"][0]
        if error == "missing":
            del damaged[FIRST]
        elif error == "bad json":
            damaged[FIRST] = b"{"
        elif error == "junk":
            damaged[FIRST]["results"] = {"junk": 1}
        elif error == "device":
            first["devices"][next(iter(job["models"]))] = "cpu"
        else:
            first["devices"].pop(next(iter(job["models"])))
        partial = save(tmp_path, damaged)
        out = rb.import_results(partial, bundle=bundle, output_dir=tmp_path / str(i))
        entry = json.loads((out / "result.json").read_bytes())["inputs"][0]
        assert entry["status"] == "invalid" and entry["reason"]
        assert not (out / FIRST).exists() and (out / SECOND).is_file()
        assert "not run" in (out / "README.txt").read_text()
        fake.calls.clear()
        assert invoke(bundle, out, "--resume", partial) == 0
        assert len(fake.calls) == len(job["models"])
        assert set(archive(out / "results.zip")) == set(data)


def test_bad_envelope_fields(completed, tmp_path):
    bundle, data = completed
    job, _ = rb.read_bundle(bundle)
    original = data[FIRST]
    bad = {"schema_version": 1, "tool": "other", "task_surface": "other", "target.path": "wrong",
           "available": False, "warnings": "oops", "claim_license.licenses": "",
           "claim_license.does_not_license": None, "results": {"junk": 1}}
    for role in job["models"]:
        bad[f"results.{role}.revision"] = "other"
        bad[f"results.{role}." + ("id" if role == "backend" else "model_id")] = "other"
    if job["tool"] == SUR:
        bad.update({"results.series_length": True, "results.n_tokens_scored": 88,
                    **{"results.summary." + key: math.inf for key in rb.SUMMARY}})
    else:
        bad.update({"results.tokenizers_compatible": 1, "results.score_version": "perplexity_ratio_v1"})
        keys = rb.BIN_FIELDS if job["tool"] == BIN else (*rb.LAPD_FIELDS, "rai_mean_nats")
        bad.update({"results." + k: math.nan for k in keys})
        if job["tool"] == LAP:
            bad.update({"results.weighted_imprint_variance": -1, "results.weighted_imprint_sd": -1,
                        "results.n_positions_scored": 0, "results.n_tokens_evaluated": 77,
                        "results.lapd_score": None})
            near = deepcopy(original)
            near["results"].update(weighted_imprint_variance=1e-12, lapd_score=None)
            rb.validate_envelope_for_tool(near, job, "input-001.txt")
    for path, value in [*bad.items(), ("warnings", [None]), ("available", 1)]:
        env = deepcopy(original)
        obj = env
        *parents, key = path.split(".")
        for parent in parents:
            obj = obj[parent]
        obj[key] = value
        with pytest.raises(ValueError):
            rb.validate_envelope_for_tool(env, job, "input-001.txt")


def test_interrupted_rename_partial_download_and_resume(completed, tmp_path, fake, monkeypatch, capsys):
    bundle, data = completed
    work = tmp_path / "crash"
    folder = work / "results"
    original = Path.replace
    updates = []

    def stop_after_envelope(src, dest):
        assert src != dest and src.is_file()
        if dest.name == "result.json":
            statuses = [i["status"] for i in json.loads(src.read_bytes())["inputs"]]
            updates.append(statuses)
            if statuses == ["complete", "complete"]:
                raise KeyboardInterrupt
        return original(src, dest)

    with monkeypatch.context() as m:
        m.setattr(Path, "replace", stop_after_envelope)
        with pytest.raises(KeyboardInterrupt):
            invoke(bundle, work)
    assert updates == [["pending", "pending"], ["complete", "pending"], ["complete", "complete"]]
    assert (folder / SECOND).exists()
    assert invoke(bundle, work, "--download-only") == 0
    partial = archive(work / "results.zip")
    assert set(partial) == {"result.json", FIRST}
    partial[SECOND] = data[SECOND]
    out = rb.import_results(save(tmp_path, partial), bundle=bundle, output_dir=work)
    assert (out / FIRST).is_file() and not (out / SECOND).exists()
    assert "orphan" in capsys.readouterr().out
    fake.calls.clear()
    assert invoke(bundle, work) == 0
    assert len(fake.calls) == len(data["result.json"]["execution"]["models"])
    assert set(archive(work / "results.zip")) == set(data)
    fake.calls.clear()
    (folder / FIRST).write_bytes(b"{}")
    assert invoke(bundle, work) == 0
    assert len(fake.calls) == len(data["result.json"]["execution"]["models"])
    assert archive(work / "results.zip")[FIRST]["available"] is True


def test_damaged_deflate_member_is_one_entry_failure(tmp_path, fake):
    bundle = pack(tmp_path)
    assert invoke(bundle, tmp_path) == 0
    path = tmp_path / "results.zip"
    with ZipFile(path) as z:
        info = z.getinfo(FIRST)
        offset = info.header_offset + 30 + len(info.filename) + len(info.extra)
    damaged = bytearray(path.read_bytes())
    damaged[offset] = 255
    path.write_bytes(damaged)
    out = rb.import_results(path, bundle=bundle, output_dir=tmp_path)
    assert not (out / FIRST).exists() and (out / SECOND).exists()


def test_resume_new_library_starts_fresh(tmp_path, fake, capsys):
    bundle = pack(tmp_path)
    assert invoke(bundle, tmp_path) == 0
    sys.modules["transformers"].__version__ = "other"
    fake.calls.clear()
    assert invoke(bundle, tmp_path / "new", "--resume", tmp_path / "results.zip") == 0
    assert len(fake.calls) == 2 and "Starting fresh" in capsys.readouterr().out


def test_refuse_host_commit_dtype_and_device_fallback(tmp_path, fake, monkeypatch):
    bundle = pack(tmp_path, dtype="bf16")
    fake.cuda = False
    assert invoke(bundle, tmp_path) != 0
    fake.cuda, fake.bf16 = True, False
    assert invoke(bundle, tmp_path) != 0
    fake.bf16 = True
    for version, commit in [("1.0.0", COMMIT), ("1.133.0", "f" * 40)]:
        with monkeypatch.context() as m:
            m.setattr(cli, "installed", lambda: (version, commit))
            assert invoke(bundle, tmp_path) != 0
    assert not fake.loads
    monkeypatch.setattr(Model, "parameters", lambda self: [self, SimpleNamespace(device="cpu")])
    assert invoke(bundle, tmp_path) != 0
    assert not fake.calls and not (tmp_path / "results.zip").exists()


def test_failed_scoring_never_published(tmp_path, fake, monkeypatch):
    for tool in (SUR, BIN):
        if tool == SUR:
            monkeypatch.setattr(cli.SurprisalBackend, "score_text", lambda *a, **k: [])
        else:
            def differing(self, text):
                ids = [0, 1] if "Instruct" in self.model_id else [0, 2]
                return [1.], [[-1.]], ids
            monkeypatch.setattr(cli.SurprisalBackend, "score_text_with_distributions", differing)
        assert invoke(pack(tmp_path, tool), tmp_path / tool) == 1
        data = archive(tmp_path / tool / "results.zip")
        assert set(data) == {"result.json"}
        assert [e["status"] for e in data["result.json"]["inputs"]] == ["failed", "pending"]


@pytest.mark.parametrize("tool", TOOLS)
def test_capture_and_compare(tmp_path, fake, tool):
    params = {SUR: {"top_k": 0, "sliding_window": True, "window_size": 2, "stride": 1},
              BIN: {}, LAP: {"max_tokens": 3, "per_position": True, "load_mode": "sequential"}}[tool]
    bundle = pack(tmp_path, tool, count=1, params=params)
    gpu_path, cpu_path = tmp_path / "gpu.json", tmp_path / "cpu.json"
    assert invoke(bundle, tmp_path, "--parity-output", gpu_path) == 0
    assert invoke(bundle, tmp_path, "--parity-output", gpu_path) != 0
    assert cli.main(["parity", "--bundle", str(bundle), "--parity-output", str(cpu_path)]) == 0
    assert all(local == (device == "cpu") for _, device, local in fake.loads)
    assert cli.main(["parity", "--cpu", str(cpu_path), "--gpu", str(gpu_path)]) == 0
    cpu, gpu = (json.loads(p.read_bytes()) for p in (cpu_path, gpu_path))
    assert rb.compare_parity(cpu, gpu)
    for field, value in (("devices", cpu["devices"]), ("token_ids", [1, 2, 3, 0])):
        with pytest.raises(ValueError):
            rb.compare_parity(cpu, {**gpu, field: value})
    if tool == SUR:
        for change in ({"series": [1.1, 2., 3.]}, {"max_context": 99}):
            with pytest.raises(ValueError):
                rb.compare_parity(cpu, {**gpu, **change})
        summary = gpu["envelope"]["results"]["summary"]
        for key in (*rb.SUMMARY, "variance_surprisal_bits", "skew", "excess_kurtosis",
                    "position_of_max", "series_too_short_for_acf"):
            with pytest.raises(ValueError):
                old = summary[key]
                summary[key] = 999
                rb.compare_parity(cpu, gpu)
            summary[key] = old
        summary["autocorrelation"]["lag_1"] = .1
        with pytest.raises(ValueError):
            rb.compare_parity(cpu, gpu)
    else:
        for key in (rb.BIN_FIELDS if tool == BIN else (*rb.LAPD_FIELDS, "lapd_score")):
            left, right = cpu["envelope"]["results"], gpu["envelope"]["results"]
            old = left[key]
            for x, ok, bad in [(0, .0000009, .0000011), (10., 10.009, 10.011)]:
                left[key], right[key] = x, ok
                assert rb.compare_parity(cpu, gpu)
                right[key] = bad
                with pytest.raises(ValueError):
                    rb.compare_parity(cpu, gpu)
            left[key] = right[key] = old


@pytest.mark.parametrize("tool,flags", [(SUR, ["--model", "gpt2"]),
                                      (BIN, ["--scorer", "smollm2_360m", "--observer", "smollm2_360m_instruct"]),
                                      (LAP, ["--pair", "qwen25_0_5b"])])
def test_cli_pack_and_allowlist(tmp_path, monkeypatch, capsys, tool, flags):
    assert cli.main(["allowlist"]) == 0
    allowed = json.loads(capsys.readouterr().out)
    assert allowed["models"]["openai-community/gpt2"]["license"] == "MIT"
    f = tmp_path / "source.txt"
    f.write_text("Synthetic text.")
    monkeypatch.setattr(builtins, "input", confirm)
    args = ["pack", str(f), "--tool", tool, "--output-dir", str(tmp_path), "--provenance", "synthetic"]
    assert cli.main(args + flags) == 0
    path, = tmp_path.glob("*.zip")
    assert rb.read_bundle(path)[0]["tool"] == tool
    with pytest.raises(SystemExit):
        cli.main([*args, *flags, "--yes"])
    with pytest.raises(SystemExit):
        cli.main(["import", "missing.zip"])
    if tool == SUR:
        assert cli.main(args + ["--model", "openai-community/gpt2"]) != 0


def test_cli_file_operations_hermetic(tmp_path, fake, monkeypatch):
    bundle = pack(tmp_path)
    assert invoke(bundle, tmp_path) == 0
    monkeypatch.setenv("setec_hermetic_backend", "stub")
    probe = """
import builtins, runpy, socket, sys
def forbidden(*args, **kwargs):
    raise AssertionError("socket or model import")
socket.socket = forbidden
def guard(event, args):
    if event == 'import' and args[0].split('.')[0] in ('torch','transformers'):
        forbidden()
sys.addaudithook(guard)
main = runpy.run_path(sys.argv[1])["main"]
builtins.input = lambda prompt: prompt.split()[1]
assert main(['pack','secret-0.txt','--provenance','synthetic','--tool','surprisal_audit','--model','gpt2']) == 0
assert main(['import','results.zip','--bundle',sys.argv[2]]) == 0
assert not {'torch','transformers'}.intersection(sys.modules)
"""
    result = run_offline_python_probe(probe, tmp_path, CLI, bundle)
    assert result.returncode == 0, result.stderr


def test_notebook_python_and_preflight(tmp_path, monkeypatch):
    import zipfile
    nb = json.loads(NOTEBOOK.read_bytes())
    assert nb["nbformat"] == 4 and nb["cells"][0]["cell_type"] == "markdown"
    assert len({c["id"] for c in nb["cells"]}) == len(nb["cells"])
    code = [c for c in nb["cells"] if c["cell_type"] == "code"]
    assert len(code) >= 7
    for cell in code:
        assert cell["outputs"] == [] and cell["execution_count"] is None
        ast.parse("".join(cell["source"]))

    # Exercise the upload cell end to end with an in-memory browser selection.
    selection = {}
    monkeypatch.setitem(sys.modules, "google.colab",
                        SimpleNamespace(files=SimpleNamespace(upload=lambda: selection)))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    ns = {}
    with pytest.raises(ValueError):  # Empty commit must stop before upload.
        exec("".join(code[0]["source"]), ns)
    ns["SETEC_COMMIT"] = COMMIT

    def upload(path):
        selection["example.zip"] = path.read_bytes()
        exec("".join(code[2]["source"]), ns)

    for tool in TOOLS:
        upload(pack(tmp_path, tool))
    partial = save(tmp_path, {"result.json": {}})
    selection["partial.zip"] = partial.read_bytes()
    for pair in rb.ALLOWED_LAPD_PAIRS.values():
        models = {r: rb.resolve_model(m, rb.ALLOWED_MODELS[m]["revision"])
                  for r, m in zip(("base", "aligned"), pair)}
        upload(pack(tmp_path, LAP, models=models))
    assert ns["partial"].read_bytes() == partial.read_bytes()
    with pytest.raises(ValueError):
        upload(pack(tmp_path, setec_commit=None))
    with zipfile.ZipFile(pack(tmp_path, BIN)) as z:
        contents = {name: z.read(name) for name in z.namelist()}
    job = json.loads(contents["job.json"])
    job["params"]["threshold_low"] = 1
    with pytest.raises(ValueError):
        upload(save(tmp_path, {**contents, "job.json": job}))
