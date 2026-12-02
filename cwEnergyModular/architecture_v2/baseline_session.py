"""Orchestrate the session-matched baseline protocol around a workload.

    The caller explicitly brackets the workload: begin() collects pre blocks;
    finish() collects post blocks and evaluates the phases. This component does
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
    pre_acquisitions: tuple[WindowAcquisition, ...] = ()
    post_acquisitions: tuple[WindowAcquisition, ...] = ()
    blocks_per_phase: int = 1
    max_blocks_per_phase: int = 1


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
        blocks_per_phase: int = 3,
        max_blocks_per_phase: int = 8,
    ):
        if not all(x.strip() for x in (session_id, profile_id, method, domain)):
            raise ValueError("session/profile/method/domain identity is required")
        self.session_id = session_id
        self.profile_id = profile_id
        self.method = method
        self.domain = domain
        self._collector = collector
        self._analyzer = analyzer
        if isinstance(blocks_per_phase, bool) or not isinstance(blocks_per_phase, int) or blocks_per_phase < 1:
            raise ValueError("blocks_per_phase must be a positive integer")
        if (isinstance(max_blocks_per_phase, bool) or not isinstance(max_blocks_per_phase, int)
                or max_blocks_per_phase < blocks_per_phase):
            raise ValueError("max_blocks_per_phase must be an integer >= blocks_per_phase")
        self.blocks_per_phase = blocks_per_phase
        self.max_blocks_per_phase = max_blocks_per_phase
        self._state = BaselineSessionState.NEW
        self._pre: WindowAcquisition | None = None
        self._pre_blocks: tuple[WindowAcquisition, ...] = ()

    @property
    def state(self) -> BaselineSessionState:
        return self._state

    def begin(self) -> WindowAcquisition:
        if self._state is not BaselineSessionState.NEW:
            raise RuntimeError(f"begin() invalid in state {self._state.value}")
        blocks = []
        for index in range(self.max_blocks_per_phase):
            if index >= self.blocks_per_phase and self._analyzer.phase_is_stable(
                    tuple(x.window for x in blocks if x.window is not None)):
                break
            captured = self._collector.collect(window_id=(
                f"{self.session_id}:pre" if self.blocks_per_phase == self.max_blocks_per_phase == 1
                else f"{self.session_id}:pre:{index + 1}"))
            blocks.append(captured)
            if captured.acquisition_status == "failed":
                break
        self._pre_blocks = tuple(blocks)
        captured = self._pre_blocks[0]
        self._pre = captured
        self._state = BaselineSessionState.PRE_CAPTURED
        return captured

    def finish(self) -> BaselineSessionResult:
        if self._state is not BaselineSessionState.PRE_CAPTURED or self._pre is None:
            raise RuntimeError(f"finish() invalid in state {self._state.value}")
        post_list = []
        for index in range(self.max_blocks_per_phase):
            if index >= self.blocks_per_phase and self._analyzer.phase_is_stable(
                    tuple(x.window for x in post_list if x.window is not None)):
                break
            captured = self._collector.collect(window_id=(
                f"{self.session_id}:post" if self.blocks_per_phase == self.max_blocks_per_phase == 1
                else f"{self.session_id}:post:{index + 1}"))
            post_list.append(captured)
            if captured.acquisition_status == "failed":
                break
        post_blocks = tuple(post_list)
        post = post_blocks[0]
        analysis = None
        pre_windows = tuple(x.window for x in self._pre_blocks)
        post_windows = tuple(x.window for x in post_blocks)
        if all(x is not None for x in pre_windows + post_windows):
            if post_windows[0].start_monotonic_s < pre_windows[-1].end_monotonic_s:
                raise ValueError("post-workload baseline window overlaps pre-window")
            if all(x.acquisition_status != "failed" for x in self._pre_blocks + post_blocks):
                analysis = self._analyzer.analyze_blocks(
                    pre=pre_windows,
                    post=post_windows,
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
            pre_acquisitions=self._pre_blocks,
            post_acquisitions=post_blocks,
            blocks_per_phase=self.blocks_per_phase,
            max_blocks_per_phase=self.max_blocks_per_phase,
        )
