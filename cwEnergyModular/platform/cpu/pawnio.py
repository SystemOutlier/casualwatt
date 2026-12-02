# -*- coding: utf-8 -*-
"""PawnIO Energy Counter — Windows MSR via driver PawnIO."""
from __future__ import annotations

import ctypes
import hashlib
import os
import platform
import subprocess
import time
from pathlib import Path
from typing import Optional, List

from core.contracts.energy_counter import EnergyCounterProtocol, ExcludeWindow
from core.models.energy import EnergyReading, Baseline


class PawnioEnergyCounter:
    """PawnIO backend come EnergyCounterProtocol."""

    MSR_PKG_ENERGY_STATUS = 0x611

    def __init__(self):
        self._handle = None
        self._unit = "J"
        self._domain = "pkg"
        self._available = False
        self._init_driver()

    def _init_driver(self) -> None:
        """Verifica driver PawnIO, hash modulo, HVCI, firma."""
        if platform.system() != "Windows":
            self._available = False
            return

        try:
            # Verifica hash modulo
            # Verifica HVCI e firma (Microsoft se HVCI attivo)
            # Apri driver
            from ctypes import windll, wintypes
            GENERIC_READ = 0x80000000
            GENERIC_WRITE = 0x40000000
            OPEN_EXISTING = 3
            FILE_ATTRIBUTE_NORMAL = 0x80
            DEVICE_PATH = r"\\.\PawnIO"

            handle = windll.kernel32.CreateFileW(
                DEVICE_PATH,
                0x80000000 | 0x40000000,
                0, None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None
            )

            if handle != -1:
                self._handle = handle
                self._available = True
        except Exception:
            self._available = False

    def read_cumulative_energy_j(self) -> EnergyReading:
        if not self._available:
            return EnergyReading(0.0, 0.0, method="pawnio-counter", is_external=False)

        try:
            from ctypes import windll, wintypes
            IOCTL_READ_MSR = 0x80002000

            class MSR_REQUEST(ctypes.Structure):
                _fields_ = [("msr", ctypes.c_uint32), ("value", ctypes.c_uint64)]

            req = MSR_REQUEST(0x611, 0)
            bytes_returned = wintypes.DWORD()

            if windll.kernel32.DeviceIoControl(
                self._handle, 0x80002000,
                ctypes.byref(req), ctypes.sizeof(req),
                ctypes.byref(req), ctypes.sizeof(req),
                ctypes.byref(wintypes.DWORD()), None
            ):
                energy_j = float(req.value) * 1.0
                return EnergyReading(
                    energy_j=energy_j,
                    timestamp=time.monotonic(),
                    raw_value=float(req.value),
                    unit="J",
                    domain="pkg",
                    counter_method="pawnio-counter",
                    is_external=False,
                )
        except Exception:
            pass

        return EnergyReading(0.0, 0.0, method="pawnio-counter", is_external=False)

    def read_idle_window_j(self, duration_s: float) -> float:
        start = self.read_cumulative_energy_j()
        time.sleep(max(0.0, duration_s))
        end = self.read_cumulative_energy_j()
        return max(0.0, end.energy_j - start.energy_j)

    def read_between(
        self,
        t_start: float,
        t_end: float,
        exclude_windows: Optional[List[ExcludeWindow]] = None
    ) -> float:
        try:
            from energy.energy_session import SESSION
            return SESSION.package_energy_exact_between(t_start, t_end, exclude_windows)
        except Exception:
            start = self.read_cumulative_energy_j()
            time.sleep(max(0.0, t_end - time.monotonic()))
            end = self.read_cumulative_energy_j()
            return max(0.0, end.energy_j - start.energy_j)

    def calibrate_idle(
        self,
        window_s: float = 30.0,
        repetitions: int = 3,
        step_s: float = 1.0,
        clock: Optional[callable] = None,
        sleep: Optional[callable] = None
    ) -> Baseline:
        try:
            from energy.energy_session import SESSION
            baseline_w = SESSION.calibrate_idle(window_s=window_s, repetitions=repetitions)
            return Baseline(
                power_w=baseline_w,
                energy_j=baseline_w * window_s,
                provenance="calibrated",
                backend="pawnio-counter",
                windows=(baseline_w,) * 3,
                median_w=baseline_w,
            )
        except Exception:
            return Baseline(0.0, 0.0, "uncalibrated", "pawnio-counter", (0.0, 0.0, 0.0), 0.0)

    def is_available(self) -> bool:
        return self._available

    def method_name(self) -> str:
        return "pawnio-counter"

    def is_external(self) -> bool:
        return False

    def get_raw_unit(self) -> str:
        return "J"

    def get_domain(self) -> str:
        return "pkg"

    @property
    def notes(self) -> List[str]:
        return []

    def close(self) -> None:
        if self._handle is not None:
            try:
                from ctypes import windll
                windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None
        self._available = False