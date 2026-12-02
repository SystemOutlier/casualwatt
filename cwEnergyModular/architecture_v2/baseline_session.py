"""Orchestrate the session-matched baseline protocol around a workload.

The caller explicitly brackets the workload: begin() collects the pre-window;
finish() collects the post-window and evaluates the pair. This component does
not execute or own the workload process.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .acquisition import AdaptiveBaselineWindowCollector, AdaptiveWindowConfig, WindowAcquisition
from .baseline import BaselineAnalysis, BaselineProtocolConfig, SessionBaselineAnalyzer


class BaselineSessionState(StrEnum):
    NEW = "new"
    PRE_CAPTURED = "pre_captured"
    COMPLETE = "complete"


@dataclass(frozen=True, slots=True)
class BaselineSessionResult:
    session_id: str
    profile_id: str
    pre_acquisition: WindowAcquisition
    post_acquisition: WindowAcquisition
    analysis: BaselineAnalysis | None
    protocol_config: BaselineProtocolConfig
    acquisition_config: AdaptiveWindowConfig


class BaselineSessionWorkflow:
    """Stateful, single-use coordinator for pre/workload/post baseline data."""

    def __init__(
        self,
        *,
        session_id: str,
        profile_id: str,
        method: str,
        domain: str,
        collector: AdaptiveBaselineWindowCollector,
        analyzer: SessionBaselineAnalyzer,
    ):
        if not all(x.strip() for x in (session_id, profile_id, method, domain)):
            raise ValueError("session/profile/method/domain identity is required")
        self.session_id = session_id
        self.profile_id = profile_id
        self.method = method
        self.domain = domain
        self._collector = collector
        self._analyzer = analyzer
        self._state = BaselineSessionState.NEW
        self._pre: WindowAcquisition | None = None

    @property
    def state(self) -> BaselineSessionState:
        return self._state

    def begin(self) -> WindowAcquisition:
        if self._state is not BaselineSessionState.NEW:
            raise RuntimeError(f"begin() invalid in state {self._state.value}")
        captured = self._collector.collect(window_id=f"{self.session_id}:pre")
        self._pre = captured
        self._state = BaselineSessionState.PRE_CAPTURED
        return captured

    def finish(self) -> BaselineSessionResult:
        if self._state is not BaselineSessionState.PRE_CAPTURED or self._pre is None:
            raise RuntimeError(f"finish() invalid in state {self._state.value}")
        post = self._collector.collect(window_id=f"{self.session_id}:post")
        pre = self._pre.window
        analysis = None
        if pre is not None and post.window is not None:
            if post.window.start_monotonic_s < pre.end_monotonic_s:
                raise ValueError("post-workload baseline window overlaps pre-window")
            if self._pre.acquisition_status != "failed" and post.acquisition_status != "failed":
                analysis = self._analyzer.analyze(
                    pre=pre,
                    post=post.window,
                    method=self.method,
                    domain=self.domain,
                    session_id=self.session_id,
                    profile_id=self.profile_id,
                )
        self._state = BaselineSessionState.COMPLETE
        return BaselineSessionResult(
            session_id=self.session_id,
            profile_id=self.profile_id,
            pre_acquisition=self._pre,
            post_acquisition=post,
            analysis=analysis,
            protocol_config=self._analyzer.config,
            acquisition_config=self._collector.config,
        )
