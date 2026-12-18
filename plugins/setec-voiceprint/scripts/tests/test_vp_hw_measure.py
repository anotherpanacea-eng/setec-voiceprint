"""Hardware harness regressions using synthetic cache refs and model stand-ins."""
import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from setec.paths import find_plugin_root
from setec.surfaces.lapd_audit import LAPD_MODEL_PAIRS

sys.path.insert(0, str(find_plugin_root().parents[1] / "tools"))
from vp_hw_measure import measure  # noqa: E402


def test_lapd_plan_is_opt_in(tmp_path):
    regular = measure.cases(tmp_path, "none", 1, "all")
    assert all("lapd" not in c["name"] for c in regular)
    plan = measure.cases(tmp_path, "mps", 2, "lapd")
    loads = [c for c in plan if c["kind"] == "load"]
    runs = [c for c in plan if c["kind"] == "lapd"]
    assert len(loads) == 8 and len(runs) == 12
    for dev in ("mps", "cpu"):
        for r in (1, 2):
            assert [c["model_id"] for c in loads if c["device"] == dev
                    and c["name"].endswith(f"_r{r}")] == list(LAPD_MODEL_PAIRS["qwen25_0_5b"])
            for size in measure.SIZES:
                case = next(c for c in runs if c["name"] == f"lapd_{dev}_{size}_r{r}")
                assert case["script"] == "setec/surfaces/lapd_audit.py"
                assert case["args"] == [
                    str(tmp_path / f"draft_{size}.txt"), "--pair", "qwen25_0_5b",
                    "--max-tokens", "1024", "--device", dev, "--local-files-only", "--json",
                ]


def test_lapd_snapshot_gate_and_resume(monkeypatch, tmp_path, capsys):
    inputs, out = tmp_path / "inputs", tmp_path / "out"
    (inputs / "baseline").mkdir(parents=True)
    for size in measure.SIZES:
        (inputs / f"draft_{size}.txt").write_text("Example.")
    # The real interpreter probe reads refs from this temporary cache only.
    (tmp_path / "huggingface_hub.py").write_text(
        f"from types import SimpleNamespace\nconstants = SimpleNamespace(HF_HUB_CACHE={str(tmp_path)!r})\n"
    )
    (tmp_path / "sitecustomize.py").write_text(
        "import sys\nfor name in ('torch', 'transformers', 'spacy', 'scipy'):\n    sys.modules[name] = None\n"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.setattr(measure, "run_case", lambda *args: pytest.fail("unexpected model run"))
    args = ["--inputs", str(inputs), "--out", str(out), "--scripts", str(inputs),
            "--phase", "lapd", "--lapd-pair", "smollm2_360m"]
    with pytest.raises(SystemExit) as exc:
        measure.main([*args, "--lapd-max-tokens", "1"])
    assert exc.value.code == 2
    base, aligned = LAPD_MODEL_PAIRS["smollm2_360m"]
    for mid in (base, aligned):
        ref = tmp_path / ("models--" + mid.replace("/", "--")) / "refs" / "main"
        ref.parent.mkdir(parents=True)
        ref.write_text("revision")
        if mid == base:
            assert measure.main(args) == 2
            assert aligned in capsys.readouterr().out
            assert not (out / "run_config.json").exists()

    # Stop at the real pre-case RAM guard before launching any loads.
    monkeypatch.setattr(measure, "_free_ram", lambda: 0)
    assert measure.main([*args, "--lapd-max-tokens", "64"]) == 4
    config = json.loads((out / "run_config.json").read_text())
    assert config["lapd_pair"] == "smollm2_360m" and config["lapd_max_tokens"] == 64
    assert config["interpreters"]["main"]["model_snapshots"] == {base: "revision", aligned: "revision"}
    machine = json.loads((out / "machine.json").read_text())
    for label in ("main", "cpu_python"):
        assert {k for k in machine[label] if k.startswith("cached_main_")} == {
            f"cached_main_{base}", f"cached_main_{aligned}"}
    assert measure.main(args) == 2
    assert "lapd_max_tokens" in capsys.readouterr().out
    regular = measure.run_config(inputs, inputs, 4, sys.executable, out)
    assert set(regular["interpreters"]["main"]["model_snapshots"]) == set(measure.MODELS.values())


@pytest.mark.parametrize(("device", "bf16", "dtype"), [
    ("cpu", True, "float32"), ("mps", True, "float32"),
    # LAPD loads fp32 everywhere, as lapd_audit does: bf16 moved lapd_score by 0.29.
    ("cuda:0", True, "float32"), ("cuda:0", False, "float32"),
])
def test_lapd_load_is_local_and_device_aware(monkeypatch, tmp_path, device, bf16, dtype):
    torch, hf = MagicMock(), MagicMock()
    torch.cuda.is_bf16_supported.return_value = bf16
    torch.__version__ = "fake"
    torch.get_num_threads.return_value = 1
    torch.cuda.is_initialized.return_value = False
    torch.mps.driver_allocated_memory.return_value = torch.mps.current_allocated_memory.return_value = 0
    model = hf.AutoModelForCausalLM.from_pretrained.return_value
    model.parameters.return_value = iter([SimpleNamespace(device=device)])
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(sys.modules, "transformers", hf)
    mid = LAPD_MODEL_PAIRS["smollm2_360m"][1]
    measure.child_load(str(tmp_path / "load.json"), "lapd_aligned", device, mid)
    hf.AutoTokenizer.from_pretrained.assert_called_once_with(mid, local_files_only=True)
    hf.AutoModelForCausalLM.from_pretrained.assert_called_once_with(
        mid, local_files_only=True, torch_dtype=getattr(torch, dtype))
    model.to.assert_called_once_with(device)


def test_nested_lapd_child_records_envelope(monkeypatch, tmp_path):
    scripts = tmp_path / "scripts"
    case = next(c for c in measure.cases(tmp_path, "none", 1, "lapd", "smollm2_360m", 8)
                if c["kind"] == "lapd")
    launcher = scripts / case["script"]
    launcher.parent.mkdir(parents=True)
    metrics = {"lapd_score": -0.25, "rai_sum_nats": 1.5, "n_tokens_total": 10,
               "n_tokens_evaluated": 8, "n_positions_scored": 7, "load_mode": "sequential"}
    base, aligned = LAPD_MODEL_PAIRS["smollm2_360m"]
    results = dict(metrics, base={"model_id": base, "identifier_block": {"dtype_loaded": "fp32"}},
                   aligned={"model_id": aligned, "identifier_block": {"dtype_loaded": "bf16"}})
    # Import a module found only at the scripts root in a fresh child process.
    (scripts / "fake_report.py").write_text(f"results = {results!r}\n")
    launcher.write_text("""import json, os, sys
from pathlib import Path
from fake_report import results
assert sys.argv[2:10] == ['--pair', 'smollm2_360m', '--max-tokens', '8',
                         '--device', os.environ['SETEC_SURPRISAL_DEVICE'], '--local-files-only', '--json']
Path(sys.argv[sys.argv.index('--out') + 1]).write_text(json.dumps(
    {'available': True, 'results': results}))
""")
    monkeypatch.setitem(sys.modules, "psutil", SimpleNamespace(
        virtual_memory=lambda: SimpleNamespace(available=8 * measure.GIB)))
    rec = measure.run_case(case, tmp_path, scripts, "1", sys.executable, 30)
    assert rec["succeeded"], (tmp_path / f"{case['name']}.stderr.log").read_text()
    assert metrics.items() <= rec.items()
    assert (rec["base_model_id"], rec["aligned_model_id"]) == (base, aligned)
    assert (rec["base_dtype_loaded"], rec["aligned_dtype_loaded"]) == ("fp32", "bf16")
    assert not measure.succeeded(dict(rec, aligned_model_id="different/checkpoint"))
