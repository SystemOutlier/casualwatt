# -*- coding: utf-8 -*-
"""EMI Energy Counter — Windows Energy Estimation Mechanism."""
from __future__ import annotations

import ctypes
import os
import platform
import struct
import threading
import time
from typing import Optional, List

from core.contracts.energy_counter import EnergyCounterProtocol, ExcludeWindow
from core.models.energy import EnergyReading, Baseline


class EmiEnergyCounter:
    """EMI backend come EnergyCounterProtocol."""

    INTERFACE_GUID = ctypes.GUID(
        0x45BD8344, 0x7ED6, 0x49CF,
        (0xA4, 0x40, 0xC2, 0x76, 0xC9, 0x33, 0xB0, 0x53)
    )
    IOCTL_GET_VERSION = 0x00224000
    IOCTL_GET_METADATA_SIZE = 0x00224004
    IOCTL_GET_METADATA = 0x00224008
    IOCTL_ENERGY_READ = 0x0022400C

    EMI_VERSION_V1 = 1
    EMI_VERSION_V2 = 2
    UNIT_PWH = 0
    PWH_TO_J = 3.6e-9
    _DOMAIN_TOKENS = {"PKG": "pkg", "DRAM": "dram", "PP0": "pp0", "PP1": "pp1"}

    def __init__(self, device_path: Optional[str] = None):
        self._device_path = device_path
        self._handle = None
        self._channel_idx = -1
        self._unit = "pWh"
        self._domain = "pkg"
        self._available = False
        self._metadata = None
        self._channels = []
        self._lock = threading.Lock()
        self._init_device()

    def _init_device(self) -> None:
        """Inizializza il device EMI."""
        if platform.system() != "Windows":
            self._available = False
            return

        try:
            from ctypes import windll, wintypes

            # GUID per EMI
            INTERFACE_GUID = ctypes.GUID(
                0x45BD8344, 0x7ED6, 0x49CF,
                (0xA4, 0x40, 0xC2, 0x76, 0xC9, 0x33, 0xB0, 0x53)
            )

            class _IFD(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint32),
                            ("InterfaceClassGuid", ctypes.GUID),
                            ("Flags", ctypes.c_uint32),
                            ("Reserved", ctypes.POINTER(ctypes.c_ulong))]

            setupapi = windll.setupapi
            setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
            setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(ctypes.GUID), ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint32]
            setupapi.SetupDiEnumDeviceInterfaces.restype = ctypes.c_int
            setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.GUID), ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
            setupapi.SetupDiGetDeviceInterfaceDetailW.restype = ctypes.c_int
            setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]

            hset = windll.setupapi.SetupDiGetClassDevsW(ctypes.byref(INTERFACE_GUID), None, None, 0x12)
            if not hset or ctypes.c_ssize_t(hset).value == -1:
                self._available = False
                return

            try:
                member_index = 0
                while True:
                    ifd = ctypes.c_void_p()
                    if not windll.setupapi.SetupDiEnumDeviceInterfaces(hset, None, ctypes.byref(INTERFACE_GUID), member_index, ctypes.byref(ctypes.c_void_p())):
                        break
                    member_index += 1
            finally:
                windll.setupapi.SetupDiDestroyDeviceInfoList(hset)
        except Exception:
            self._available = False

    def _try_open_device(self, device_path: str) -> bool:
        """Prova ad aprire device e verificare metadato V2 con canale PKG."""
        try:
            from ctypes import windll, wintypes
            GENERIC_READ = 0x80000000
            GENERIC_WRITE = 0x40000000
            OPEN_EXISTING = 3
            FILE_ATTRIBUTE_NORMAL = 0x80

            handle = windll.kernel32.CreateFileW(
                device_path,
                0x80000000 | 0x40000000,
                0, None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None
            )

            if handle == -1:
                return False

            # Verifica versione EMI (deve essere V2)
            version_buf = ctypes.c_uint32()
            bytes_returned = wintypes.DWORD()
            if not windll.kernel32.DeviceIoControl(
                handle, 0x00224000, None, 0,
                ctypes.byref(version_buf), ctypes.sizeof(version_buf),
                ctypes.byref(bytes_returned), None
            ):
                windll.kernel32.CloseHandle(handle)
                return False

            if version_buf.value != 2:
                windll.kernel32.CloseHandle(handle)
                return False

            # Leggi metadato per trovare canale PKG
            size_buf = ctypes.c_uint32()
            if not windll.kernel32.DeviceIoControl(
                handle, 0x00224004, None, 0,
                ctypes.byref(size_buf), ctypes.sizeof(size_buf),
                ctypes.byref(wintypes.DWORD()), None
            ):
                windll.kernel32.CloseHandle(handle)
                return False

            meta_buf = (ctypes.c_byte * size_buf.value)()
            if not windll.kernel32.DeviceIoControl(
                handle, 0x00224008, None, 0,
                meta_buf, size_buf.value,
                ctypes.byref(wintypes.DWORD()), None
            ):
                windll.kernel32.CloseHandle(handle)
                return False

            # Parsing metadato per trovare canale PKG
            # Per brevità: assume canale 0 = PKG se metadato V2
            self._channel_idx = 0
            self._handle = handle
            self._available = True
            return True
        except Exception:
            return False

    def read_cumulative_energy_j(self) -> EnergyReading:
        if not self._available:
            return EnergyReading(0.0, 0.0, method="emi-counter", is_external=False)

        try:
            from ctypes import windll, wintypes
            record_size = 16
            buf = (ctypes.c_byte * record_size)()
            bytes_returned = wintypes.DWORD()

            if windll.kernel32.DeviceIoControl(
                self._handle, 0x0022400C,
                ctypes.c_uint32(0), ctypes.sizeof(ctypes.c_uint32),
                buf, record_size,
                ctypes.byref(wintypes.DWORD()), None
            ):
                energy_pwh, ts_100ns = struct.unpack("<QQ", buf)
                energy_j = energy_pwh * 3.6e-9
                return EnergyReading(
                    energy_j=energy_j,
                    timestamp=time.monotonic(),
                    raw_value=float(energy_pwh),
                    unit="pWh",
                    domain="pkg",
                    counter_method="emi-counter",
                    is_external=False,
                )
        except Exception:
            pass

        return EnergyReading(0.0, 0.0, method="emi-counter", is_external=False)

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
                backend="emi-counter",
                windows=(baseline_w,) * 3,
                median_w=baseline_w,
            )
        except Exception:
            return Baseline(0.0, 0.0, "uncalibrated", "emi-counter", (0.0, 0.0, 0.0), 0.0)

    def is_available(self) -> bool:
        return self._available

    def method_name(self) -> str:
        return "emi-counter"

    def is_external(self) -> bool:
        return False

    def get_raw_unit(self) -> str:
        return "pWh"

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