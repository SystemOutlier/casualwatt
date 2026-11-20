# -*- coding: utf-8 -*-
"""Integration test: ProcessTreeProtocol compliance with FakeProcessTree."""
from __future__ import annotations

import inspect

from core.contracts.process_tree import ProcessTreeProtocol
from energy.worker_tree import ProcInfo, WorkerProc
from tests.fakes.fake_process_tree import FakeProcessTree

# Membri dichiarati dal protocollo: il test protegge dal drift in entrambe le
# direzioni, un metodo che entra nel protocollo senza un chiamante reale e un
# metodo che sparisce lasciando il fake incompleto.
_PROTOCOL_MEMBERS = {
    "read_process_table",
    "build_worker_tree",
    "stray_runners",
    "read_worker_cpu_times",
    "worker_cpu_delta",
}


def _protocol_members() -> set:
    return {
        name for name, _ in inspect.getmembers(
            ProcessTreeProtocol, predicate=inspect.isfunction
        )
        if not name.startswith("_")
    }


class TestProcessTreeProtocol:
    """Test che FakeProcessTree implementa correttamente ProcessTreeProtocol."""

    def test_protocol_dichiara_i_metodi_reali(self):
        """Il protocollo dichiara esattamente i metodi usati dai chiamanti."""
        assert _protocol_members() == _PROTOCOL_MEMBERS

    def test_fake_espone_tutti_i_metodi_del_protocollo(self):
        """Verifica che il fake esponga ogni metodo del protocollo."""
        tree = FakeProcessTree()
        for name in _PROTOCOL_MEMBERS:
            assert hasattr(tree, name), name

    def test_read_process_table_restituisce_la_tabella_iniettata(self):
        """Senza process_iter il fake restituisce la tabella del costruttore."""
        table = [
            ProcInfo(pid=10, ppid=1, name="ollama.exe", create_time=100.0),
            ProcInfo(pid=11, ppid=10, name="ollama_llama_server.exe", create_time=101.0),
        ]
        tree = FakeProcessTree(table=table)
        rows = tree.read_process_table()
        assert rows == table
        assert "read_process_table" in tree.call_log

    def test_build_worker_tree_include_i_discendenti_ricorsivi(self):
        """L'albero contiene la radice e tutti i discendenti, non solo i figli."""
        table = [
            ProcInfo(pid=10, ppid=1, name="ollama.exe", create_time=100.0),
            ProcInfo(pid=11, ppid=10, name="cmd.exe", create_time=101.0),
            ProcInfo(pid=12, ppid=11, name="llama-server.exe", create_time=102.0),
            ProcInfo(pid=99, ppid=1, name="other.exe", create_time=103.0),
        ]
        tree = FakeProcessTree(table=table)
        workers = tree.build_worker_tree(table, root_names=["ollama"])
        assert [w.pid for w in workers] == [10, 11, 12]

    def test_runner_names_non_decide_l_appartenenza(self):
        """Un runner entra nell'albero per discendenza, non per nome."""
        table = [
            ProcInfo(pid=10, ppid=1, name="ollama.exe", create_time=100.0),
            ProcInfo(pid=12, ppid=10, name="llama-server.exe", create_time=102.0),
        ]
        tree = FakeProcessTree(table=table)
        workers = tree.build_worker_tree(
            table, root_names=["ollama"], runner_names=["llama-server"]
        )
        assert [w.pid for w in workers] == [10, 12]

    def test_stray_runners_trova_il_runner_fuori_dall_albero(self):
        """Un llama-server che non discende da una radice e' fuori albero."""
        table = [
            ProcInfo(pid=10, ppid=1, name="ollama.exe", create_time=100.0),
            ProcInfo(pid=12, ppid=10, name="llama-server.exe", create_time=102.0),
            ProcInfo(pid=77, ppid=1, name="llama-server.exe", create_time=104.0),
        ]
        tree = FakeProcessTree(table=table)
        workers = tree.build_worker_tree(table, root_names=["ollama"])
        stray = tree.stray_runners(table, workers, runner_names=["llama-server"])
        assert [w.pid for w in stray] == [77]

    def test_read_worker_cpu_times_esclude_il_pid_riusato(self):
        """Un create_time diverso da quello dell'identita' esclude la voce."""
        wp = WorkerProc(pid=12, create_time=102.0, name="llama-server.exe")
        tree = FakeProcessTree(cpu_times={12: (102.0, 3.5), 13: (999.0, 9.0)})
        times = tree.read_worker_cpu_times([wp])
        assert times == {wp: 3.5}

    def test_read_worker_cpu_times_accetta_il_valore_secco(self):
        """Senza tupla il valore e' letto come cpu_seconds diretto."""
        wp = WorkerProc(pid=12, create_time=102.0, name="llama-server.exe")
        tree = FakeProcessTree(cpu_times={12: 3.5})
        times = tree.read_worker_cpu_times([wp])
        assert times == {wp: 3.5}

    def test_worker_cpu_delta_dichiara_nato_perso_e_riuso(self):
        """Il delta conta i nati da zero e dichiara perdite e riuso di PID."""
        a = WorkerProc(pid=12, create_time=102.0, name="llama-server.exe")
        b = WorkerProc(pid=13, create_time=103.0, name="llama-server.exe")
        start = {a: 2.0}
        end = {a: 5.0, b: 1.0}
        tree = FakeProcessTree()
        delta = tree.worker_cpu_delta(start, end)
        assert delta.d_ollama == 4.0
        assert delta.worker_exit_in_window is False
        assert delta.born == (b,)
        assert delta.lost == ()

    def test_worker_cpu_delta_segnala_l_uscita_dalla_finestra(self):
        """Un processo presente solo a t_start rende la finestra non integra."""
        a = WorkerProc(pid=12, create_time=102.0, name="llama-server.exe")
        tree = FakeProcessTree()
        delta = tree.worker_cpu_delta({a: 2.0}, {})
        assert delta.d_ollama == 0.0
        assert delta.worker_exit_in_window is True
        assert delta.lost == (a,)

    def test_close_marca_il_fake(self):
        """close registra la chiamata e marca il provider come chiuso."""
        tree = FakeProcessTree()
        tree.close()
        assert tree.closed is True
        assert "close" in tree.call_log