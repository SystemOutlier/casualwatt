# -*- coding: utf-8 -*-
"""Verifica preparazione e instradamento delle opzioni v4 dalla GUI."""
from __future__ import annotations

from queue import Queue
from types import SimpleNamespace

import pytest

from gui.benchmark_panel import BenchmarkPanel, _build_v4_runner_kwargs


def _v4_kwargs(**overrides):
    """Parametri minimi validi per costruire l'avvio v4 dal pannello."""
    values = {
        "local_models": ["test-model"],
        "cloud_selection": [],
        "prompts": [{"id": "p1", "text": "prompt"}],
        "max_invalidated_k": "2",
        "substitution_seed": "seed-gui",
        "inter_run_spacing_s": "5.5",
        "warmup_convergent": True,
        "calibration_mode": "extended",
        "temperature": 0.2,
        "timeout_s": 60,
        "on_log": lambda _message: None,
        "stop_event": object(),
    }
    values.update(overrides)
    return values


def test_builder_propagates_v4_options_and_required_design_values():
    """Le scelte della GUI arrivano al runner con identica semantica e valori."""
    kwargs = _build_v4_runner_kwargs(**_v4_kwargs())

    assert kwargs["inter_run_spacing_s"] == 5.5
    assert kwargs["warmup_convergent"] is True
    assert kwargs["calibration_mode"] == "extended"
    assert kwargs["max_invalidated_blocks"] == 2
    assert kwargs["substitution_seed"] == "seed-gui"
    assert kwargs["prompts"] == [{"id": "p1", "text": "prompt"}]


def test_builder_rejects_cloud_models_in_v4_mode():
    """La modalità v4 non deve ignorare in silenzio selezioni cloud incompatibili."""
    with pytest.raises(ValueError, match="non supporta modelli cloud"):
        _build_v4_runner_kwargs(**_v4_kwargs(cloud_selection=[{"model": "cloud"}]))


def test_builder_requires_emenda8_values_without_configured_defaults(monkeypatch):
    """K e seme restano obbligatori quando non sono configurati altrove."""
    import benchmark_v4

    monkeypatch.delenv(benchmark_v4.ENV_MAX_INVALIDATED_BLOCKS, raising=False)
    monkeypatch.delenv(benchmark_v4.ENV_SUBSTITUTION_SEED, raising=False)
    monkeypatch.delattr(
        benchmark_v4.config, "V4_MAX_INVALIDATED_BLOCKS_K", raising=False)
    monkeypatch.delattr(benchmark_v4.config, "V4_SUBSTITUTION_SEED", raising=False)

    with pytest.raises(ValueError, match="manca il tetto K"):
        _build_v4_runner_kwargs(**_v4_kwargs(
            max_invalidated_k="", substitution_seed=""))


@pytest.mark.parametrize("spacing", ["-1", "nan", "inf", "non-numero"])
def test_builder_rejects_invalid_spacing(spacing):
    """Intervalli negativi, non finiti o non numerici non raggiungono il runner."""
    with pytest.raises(ValueError, match="intervallo"):
        _build_v4_runner_kwargs(**_v4_kwargs(inter_run_spacing_s=spacing))


def test_worker_dispatches_to_v4_runner(monkeypatch):
    """La scelta v4 instrada il worker al runner a blocchi, non a quello unificato."""
    import benchmark_v4

    expected = {"records": 3, "blocks": 1}
    calls = []

    def fake_run(**kwargs):
        calls.append(kwargs)
        return expected

    monkeypatch.setattr(benchmark_v4, "run_v4_benchmark", fake_run)
    panel = SimpleNamespace(_q=Queue())
    BenchmarkPanel._run_worker(
        panel, runner_mode="v4", local_models=["test-model"])

    assert calls == [{"local_models": ["test-model"]}]
    assert panel._q.get_nowait() == ("done", expected)


def test_worker_keeps_unified_runner_as_default(monkeypatch):
    """Il flusso unificato rimane selezionabile e mantiene il dispatch storico."""
    import benchmark_unified

    expected = {"records": 1, "errors": 0}
    calls = []

    def fake_run(**kwargs):
        calls.append(kwargs)
        return expected

    monkeypatch.setattr(benchmark_unified, "run_unified_benchmark", fake_run)
    panel = SimpleNamespace(_q=Queue())
    BenchmarkPanel._run_worker(
        panel, runner_mode="unified", local_models=["test-model"])

    assert calls == [{"local_models": ["test-model"]}]
    assert panel._q.get_nowait() == ("done", expected)