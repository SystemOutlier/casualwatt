"""Command-line entry point for the architecture-v2 vertical slice.

Wires the composition root (``MeasurementRunner``) for one bounded workload:

    energy source (EMI Windows | RAPL Linux) -> Ollama inference -> CSV export

The CLI is the first production entry point that imports ``architecture_v2``. It
does **not** import the legacy ``benchmark_v4`` module (which owns the global
``SESSION`` singleton): the Ollama payload is built here from the documented
``/api/generate`` contract, so the v2 dependency rule holds
(``AGENTS.md`` line 24: new features must not depend on singleton state).

Exit codes:
    0  measurement recorded (status may be INCOMPLETE if no baseline was used)
    2  energy source unavailable / unsupported platform (explicit, not zero)
    1  any other error (inference failure, storage failure, ...)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from uuid import uuid4

from .acquisition import (
    AdaptiveBaselineWindowCollector,
    AdaptiveWindowConfig,
    CumulativeCounterPowerSampler,
)
from .adapters import (
    EnergySourceUnavailable,
    UnsupportedEnergyPlatform,
    create_energy_source,
)
from .baseline import BaselineProtocolConfig, SessionBaselineAnalyzer
from .baseline_session import BaselineSessionWorkflow
from .domain import (
    MeasurementResult,
    MeasurementStatus,
    WorkloadUsage,
    WorkloadUsageStatus,
)
from .export import measurement_results_csv
from .observation import ProcessTreeSnapshot, ProcessTreeUsageObserver
from .ports import EnergySource, WorkloadObserver
from .runner import MeasurementRunner
from .service import MeasurementRequest
from .storage import CanonicalRunStore, RunManifest

_DEFAULT_OLLAMA_HOST = "http://127.0.0.1:11434"


class _NoopObserver:
    """Observer that declares process state unavailable (attribution blocked).

    Gross energy is still measured; attribution is explicitly not computed. This
    is the honest default for the vertical slice when no process-tree observer is
    requested.
    """

    def begin(self, workload_id: str) -> object:
        return workload_id

    def finish(self, observation: object) -> WorkloadUsage:
        return WorkloadUsage(
            workload_cpu_s=None,
            system_busy_cpu_s=None,
            process_identity=None,
            provenance="noop-observer-v2",
            status=WorkloadUsageStatus.PROCESS_STATE_UNAVAILABLE,
            reasons=("process_observer_not_requested",),
        )


class OllamaInference:
    """Minimal Ollama ``/api/generate`` client for the vertical slice.

    Builds the payload directly (no legacy import) and returns the token counts
    and latency the server reports. Non-streaming: the whole response is one
    round-trip, which is enough for the slice gate.
    """

    def __init__(
        self,
        *,
        host: str | None = None,
        timeout_s: float = 120.0,
        num_ctx: int = 8192,
        keep_alive: int = -1,
        poster: Callable[..., object] | None = None,
    ):
        self._host = (host or os.environ.get("OLLAMA_HOST", _DEFAULT_OLLAMA_HOST)).rstrip("/")
        if not self._host.startswith("http"):
            self._host = "http://" + self._host
        self._endpoint = f"{self._host}/api/generate"
        self._timeout_s = timeout_s
        self._num_ctx = num_ctx
        self._keep_alive = keep_alive
        self._poster = poster

    def run(
        self, *, model: str, prompt: str, temperature: float, num_predict: int,
    ) -> dict[str, object]:
        """POST one non-streaming generation and return a normalized outcome.

        Returns a dict with ``text``, ``prompt_tokens``, ``completion_tokens``,
        ``latency_s`` and ``raw`` (the server JSON). Token counts are the
        server's own; they are never estimated (P2.6).
        """
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": float(temperature),
                "num_predict": int(num_predict),
                "num_ctx": int(self._num_ctx),
            },
            "keep_alive": int(self._keep_alive),
        }
        started = time.monotonic()
        if self._poster is not None:
            response = self._poster(self._endpoint, json=payload, timeout=self._timeout_s)
        else:
            import requests

            response = requests.post(self._endpoint, json=payload, timeout=self._timeout_s)
        response.raise_for_status()
        data = response.json()
        latency_s = time.monotonic() - started
        return {
            "text": data.get("response", "") or "",
            "prompt_tokens": int(data.get("prompt_eval_count") or 0),
            "completion_tokens": int(data.get("eval_count") or 0),
            "latency_s": latency_s,
            "raw": data,
        }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _build_manifest(args: argparse.Namespace, source: EnergySource) -> RunManifest:
    return RunManifest(
        run_id=args.run_id,
        experiment_id=args.experiment_id,
        protocol_version=args.protocol_version,
        created_at_utc=_utc_now(),
        software_commit=args.software_commit,
        host_fingerprint=args.host_fingerprint,
        platform=type(source).__name__,
        platform_version=args.platform_version,
        source={
            "method": getattr(source, "method", "unknown"),
            "domain": getattr(source, "domain", "unknown"),
            "counter_id": getattr(source, "counter_id", "unknown"),
        },
        hardware={},
        configuration={
            "model": args.model,
            "temperature": args.temperature,
            "num_predict": args.num_predict,
        },
    )


def main(
    argv: Optional[list[str]] = None,
    *,
    source_factory: Callable[[], EnergySource] | None = None,
    observer: WorkloadObserver | None = None,
    inference: OllamaInference | None = None,
    store: CanonicalRunStore | None = None,
    baseline_session_factory: Callable[
        [MeasurementRequest, EnergySource], BaselineSessionWorkflow
    ] | None = None,
) -> int:
    """Run one vertical-slice measurement.

    Args:
        argv: Argument list (defaults to ``sys.argv[1:]``).
        source_factory: Injectable energy-source factory (tests).
        observer: Injectable workload observer (tests).
        inference: Injectable Ollama client (tests).
        store: Injectable canonical store (tests).
        baseline_session_factory: Injectable session-workflow factory (tests).
            When provided it takes precedence over the ``--baseline`` flags.

    Returns:
        Process exit code (0 / 1 / 2).
    """
    parser = argparse.ArgumentParser(
        prog="casualwatt-v2",
        description="Architecture-v2 vertical slice: EMI/RAPL -> Ollama -> CSV.",
    )
    parser.add_argument("--model", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--session-id", default=None)
    parser.add_argument("--workload-id", default=None)
    parser.add_argument("--experiment-id", default="casualwatt-v2-slice")
    parser.add_argument("--protocol-version", default="casualwatt-v2")
    parser.add_argument("--software-commit", default="unknown")
    parser.add_argument("--host-fingerprint", default="caller-supplied")
    parser.add_argument("--platform-version", default="unknown")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--num-predict", type=int, default=160)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--num-ctx", type=int, default=8192)
    parser.add_argument("--keep-alive", type=int, default=-1)
    parser.add_argument("--platform", default=None, help="windows | linux (default: auto)")
    parser.add_argument(
        "--observer", default="none", choices=("none", "process-tree"),
        help="none: attribution explicitly unavailable; process-tree: Windows only.",
    )
    baseline_group = parser.add_mutually_exclusive_group()
    baseline_group.add_argument(
        "--baseline", dest="baseline", action="store_true", default=True,
        help="wire the session-matched pre/post baseline workflow (default).",
    )
    baseline_group.add_argument(
        "--no-baseline", dest="baseline", action="store_false",
        help="skip the baseline workflow: result stays INCOMPLETE (Fase B behavior).",
    )
    parser.add_argument("--baseline-blocks", type=int, default=3,
                        help="baseline blocks per phase before the stability check.")
    parser.add_argument("--baseline-max-blocks", type=int, default=8,
                        help="hard cap on baseline blocks per phase.")
    parser.add_argument("--baseline-min-samples", type=int, default=6,
                        help="minimum samples per baseline window.")
    parser.add_argument("--baseline-min-duration", type=float, default=3.0,
                        help="minimum window duration in seconds.")
    parser.add_argument("--baseline-max-duration", type=float, default=15.0,
                        help="hard cap on window duration in seconds.")
    parser.add_argument("--baseline-sample-interval", type=float, default=0.5,
                        help="target period between power samples in seconds.")
    parser.add_argument("--baseline-max-cv", type=float, default=10.0,
                        help="maximum within-window CV percent for stability.")
    parser.add_argument("--baseline-max-drift", type=float, default=10.0,
                        help="maximum pre/post drift percent for stability.")
    parser.add_argument("--baseline-drift-floor", type=float, default=1.0,
                        help="positive power floor (W) for the drift denominator.")
    parser.add_argument(
        "--ollama-host", default=None,
        help="Ollama base URL (default: $OLLAMA_HOST or http://127.0.0.1:11434).",
    )
    args = parser.parse_args(argv)

    args.run_id = args.run_id or f"run-{uuid4().hex[:12]}"
    args.session_id = args.session_id or f"session-{uuid4().hex[:12]}"
    args.workload_id = args.workload_id or f"workload-{uuid4().hex[:12]}"

    source_factory = source_factory or (lambda: create_energy_source(platform_name=args.platform))
    try:
        source = source_factory()
    except (UnsupportedEnergyPlatform, EnergySourceUnavailable) as exc:
        print(f"casualwatt-v2: energy source unavailable: {exc}", file=sys.stderr)
        return 2

    if observer is None:
        observer = _build_observer(args.observer)

    inference = inference or OllamaInference(
        host=args.ollama_host, timeout_s=args.timeout,
        num_ctx=args.num_ctx, keep_alive=args.keep_alive,
    )
    store = store or CanonicalRunStore(args.output_dir or "casualwatt_v2_runs")

    request = MeasurementRequest(
        workload_id=args.workload_id,
        method=getattr(source, "method", "unknown"),
        domain=getattr(source, "domain", "unknown"),
        session_id=args.session_id,
        result_id=f"result-{uuid4().hex[:12]}",
        run_id=args.run_id,
        protocol_version=args.protocol_version,
        configuration={
            "model": args.model, "temperature": args.temperature,
            "num_predict": args.num_predict,
        },
    )

    if baseline_session_factory is None and args.baseline:
        baseline_session_factory = _build_baseline_session_factory(args)

    runner = MeasurementRunner(
        observer=observer,
        source_factory=lambda: source,
        baseline_session_factory=baseline_session_factory,
    )

    def _prepare() -> None:
        return None

    def _start() -> None:
        return None

    def _completion() -> object:
        return inference.run(
            model=args.model, prompt=args.prompt,
            temperature=args.temperature, num_predict=args.num_predict,
        )

    def _cleanup() -> None:
        return None

    try:
        result = runner.run(
            request, prepare=_prepare, start=_start,
            completion=_completion, cleanup=_cleanup,
        )
    except Exception as exc:  # noqa: BLE001 - surface any failure with exit 1
        print(f"casualwatt-v2: measurement failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    try:
        manifest = _build_manifest(args, source)
        store.create_run(manifest)
        store.append_result(result)
        csv_text = store.export_csv(args.run_id)
    except Exception as exc:  # noqa: BLE001
        print(f"casualwatt-v2: persistence failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    csv_path = Path(args.output_dir or "casualwatt_v2_runs") / args.run_id / "result.csv"
    csv_path.write_text(csv_text, encoding="utf-8")
    print(
        f"casualwatt-v2: status={result.status.value} "
        f"gross_j={_fmt(result.gross_energy)} "
        f"incremental_j={_fmt(result.incremental_energy)} "
        f"csv={csv_path}",
    )
    return 0


def _build_observer(kind: str) -> WorkloadObserver:
    if kind == "process-tree":
        return _build_windows_process_tree_observer()
    return _NoopObserver()


def _build_windows_process_tree_observer() -> WorkloadObserver:
    """Build the Windows process-tree observer with a psutil root-PID resolver."""
    import psutil

    from .adapters.windows_process_tree import WindowsProcessTreeUsageObserver

    def _root_pid(workload_id: str) -> int | None:
        for proc in psutil.process_iter(["name"]):
            name = (proc.info.get("name") or "").lower()
            if name in ("ollama.exe", "ollama"):
                return proc.pid
        return None

    return WindowsProcessTreeUsageObserver(root_pid=_root_pid)


def _build_baseline_session_factory(args: argparse.Namespace) -> Callable[
    [MeasurementRequest, EnergySource], BaselineSessionWorkflow
]:
    """Build a factory that constructs the session-matched baseline workflow.

    The factory is called by ``MeasurementRunner`` with ``(request, source)``.
    """
    protocol_config = BaselineProtocolConfig(
        protocol_version="baseline-v2",
        min_samples_per_window=args.baseline_min_samples,
        min_window_duration_s=args.baseline_min_duration,
        max_cv_percent=args.baseline_max_cv,
        max_pre_post_drift_percent=args.baseline_max_drift,
        relative_drift_floor_w=args.baseline_drift_floor,
    )
    acquisition_config = AdaptiveWindowConfig(
        min_duration_s=args.baseline_min_duration,
        max_duration_s=args.baseline_max_duration,
        sample_interval_s=args.baseline_sample_interval,
        min_samples=args.baseline_min_samples,
        stability_tail_samples=min(args.baseline_min_samples, 3),
        max_tail_cv_percent=args.baseline_max_cv,
    )

    def _factory(request: MeasurementRequest, source: EnergySource) -> BaselineSessionWorkflow:
        sampler = CumulativeCounterPowerSampler(
            source, minimum_interval_s=args.baseline_sample_interval)
        collector = AdaptiveBaselineWindowCollector(sampler, acquisition_config)
        analyzer = SessionBaselineAnalyzer(protocol_config)
        return BaselineSessionWorkflow(
            session_id=request.session_id,
            profile_id=f"profile-{args.run_id}",
            method=getattr(source, "method", "unknown"),
            domain=getattr(source, "domain", "unknown"),
            collector=collector,
            analyzer=analyzer,
            blocks_per_phase=args.baseline_blocks,
            max_blocks_per_phase=args.baseline_max_blocks,
        )

    return _factory


def _fmt(quantity) -> str:
    return "n/a" if quantity is None else f"{quantity.joules:.6f}"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())