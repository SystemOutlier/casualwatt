# -*- coding: utf-8 -*-
"""Integration test: BackgroundMonitorProtocol compliance with the fake."""
from __future__ import annotations

import inspect
import json

from core.contracts.background_monitor import BackgroundMonitorProtocol
from tests.fakes.fake_background_monitor import FakeBackgroundMonitor

# Membri dichiarati dal protocollo: sample_pre, sample_post, evaluate_local,
# evaluate_global, record_block_verdict e to_notes_string sono quelli che
# benchmark_v4.py chiama sull'istanza creata a :2716. L'alias deprecato
# evaluate_background e to_json non hanno chiamanti di produzione e restano
# fuori: il test protegge dal drift in entrambe le direzioni.
_PROTOCOL_MEMBERS = {
    "sample_pre",
    "sample_post",
    "evaluate_local",
    "evaluate_global",
    "record_block_verdict",
    "to_notes_string",
}


def _protocol_members() -> set:
    return {
        name for name, _ in inspect.getmembers(
            BackgroundMonitorProtocol, predicate=inspect.isfunction
        )
        if not name.startswith("_")
    }


class TestBackgroundMonitorProtocol:
    """Test che FakeBackgroundMonitor implementa il protocollo."""

    def test_protocol_dichiara_i_metodi_reali(self):
        """Il protocollo dichiara esattamente i metodi usati dai chiamanti."""
        assert _protocol_members() == _PROTOCOL_MEMBERS

    def test_protocol_dichiara_l_attributo_block_verdicts(self):
        """block_verdicts e' un attributo dichiarato, non un metodo."""
        assert "block_verdicts" in BackgroundMonitorProtocol.__annotations__

    def test_fake_espone_tutti_i_metodi_del_protocollo(self):
        """Verifica che il fake esponga ogni membro del protocollo."""
        monitor = FakeBackgroundMonitor()
        for name in _PROTOCOL_MEMBERS:
            assert hasattr(monitor, name), name
        assert monitor.block_verdicts == []

    def test_sample_pre_diventa_il_riferimento(self):
        """Il primo campione pre e' il riferimento; il post non lo sostituisce."""
        monitor = FakeBackgroundMonitor()
        pre = monitor.sample_pre()
        assert pre["kind"] == "pre"
        assert monitor.reference_signature is pre
        post = monitor.sample_post()
        assert post["kind"] == "post"
        assert monitor.reference_signature is pre
        assert monitor.samples == [pre, post]

    def test_evaluate_local_con_firme_uguali_usa_il_verdetto_iniettato(self):
        """Firme identiche: il verdetto configurato dal costruttore."""
        monitor = FakeBackgroundMonitor(verdict="stable", diff=[])
        sig = {"kind": "pre", "cpu_total_mean_pct": 5.0}
        verdict, diff = monitor.evaluate_local(sig, dict(sig))
        assert verdict == "stable"
        assert diff == []

    def test_evaluate_local_con_firme_diverse_dice_unstable(self):
        """Firme diverse: il vocabolario chiuso resta stable/unstable/insufficient_data."""
        monitor = FakeBackgroundMonitor(verdict="stable")
        verdict, diff = monitor.evaluate_local(
            {"cpu_total_mean_pct": 5.0}, {"cpu_total_mean_pct": 90.0}
        )
        assert verdict == "unstable"
        assert diff

    def test_evaluate_local_senza_campioni_dice_insufficient_data(self):
        """Un campione mancante non e' un verdetto: e' insufficient_data."""
        monitor = FakeBackgroundMonitor()
        verdict, diff = monitor.evaluate_local(None, {"kind": "post"})
        assert verdict == "insufficient_data"
        assert diff

    def test_evaluate_global_senza_riferimento_dice_insufficient_data(self):
        """Senza riferimento iniziale il confronto globale non e' decidibile."""
        monitor = FakeBackgroundMonitor()
        verdict, diff = monitor.evaluate_global()
        assert verdict == "insufficient_data"
        assert diff

    def test_evaluate_global_con_riferimento_usa_il_verdetto_iniettato(self):
        """Con riferimento e campioni il verdetto globale e' quello configurato."""
        monitor = FakeBackgroundMonitor(global_verdict="unstable", diff=["x"])
        monitor.sample_pre()
        monitor.sample_post()
        verdict, diff = monitor.evaluate_global()
        assert verdict == "unstable"
        assert diff == ["x"]

    def test_record_block_verdict_appende_con_l_overhead(self):
        """Il verdetto registrato porta l'overhead del monitoraggio."""
        monitor = FakeBackgroundMonitor()
        monitor.record_block_verdict(
            block_id="b1",
            local_verdict="stable",
            local_diff=[],
            global_verdict="stable",
            global_diff=[],
            overhead_s=3.0,
        )
        assert len(monitor.block_verdicts) == 1
        recorded = monitor.block_verdicts[0]
        assert recorded["block_id"] == "b1"
        assert recorded["overhead_s"] == 3.0
        assert "record_block_verdict" in monitor.call_log

    def test_to_notes_string_ha_il_formato_della_produzione(self):
        """Il riepilogo notes usa la chiave strutturata background_monitor."""
        monitor = FakeBackgroundMonitor()
        monitor.sample_pre()
        text = monitor.to_notes_string()
        assert text.startswith("background_monitor:")
        payload = json.loads(text.split("background_monitor:", 1)[1])
        assert payload["background_monitor"]["samples_collected"] == 1
        assert payload["background_monitor"]["reference_available"] is True