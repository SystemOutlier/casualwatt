# -*- coding: utf-8 -*-
"""Integration test: EnergySession con Dependency Injection."""
from __future__ import annotations

import inspect

from core.contracts.process_tree import ProcessTreeProtocol
from energy.energy_session import SESSION, EnergySession, _ProcessTreeProvider
from energy.worker_tree import ProcInfo
from tests.fakes.fake_process_tree import FakeProcessTree

# Tabella sintetica: una radice ollama con due discendenti (uno dei quali e' un
# runner per nome, l'altro no) piu' un runner orfano che non discende da alcuna
# radice. La forma conta piu' del numero: il runner orfano e' il caso che
# find_stray_runner_procs deve saper vedere, e il discendente con nome qualunque
# e' il caso che build_worker_tree deve includere per discendenza.
_TABLE = [
    ProcInfo(pid=100, ppid=1, name="ollama.exe", create_time=1.0),
    ProcInfo(pid=200, ppid=100, name="cmd.exe", create_time=2.0),
    ProcInfo(pid=300, ppid=100, name="llama-server.exe", create_time=3.0),
    ProcInfo(pid=400, ppid=1, name="llama-server.exe", create_time=4.0),
]


def _sessione_con_albero_finto(cpu_times=None):
    """Sessione con provider iniettato e il fake che ha registrato le chiamate."""
    fake = FakeProcessTree(table=_TABLE, cpu_times=cpu_times or {})
    return EnergySession(process_tree=fake), fake


def _membri_protocollo() -> set:
    return {
        name for name, _ in inspect.getmembers(
            ProcessTreeProtocol, predicate=inspect.isfunction
        )
        if not name.startswith("_")
    }


def test_energy_session_imports():
    """Verifica che EnergySession sia importabile e istanziabile."""
    session = EnergySession()
    assert session is not None
    # EnergySession espone source_method, non cpu_counter
    assert hasattr(session, "source_method")


class TestProcessTreeInjection:
    """Il campo DI ``process_tree`` viene letto dal percorso di produzione.

    Questi test esistono perche' un campo DI che nessuno legge e' peggio di un
    campo assente: fa sembrare la sostituzione avvenuta. Ogni test qui inietta
    un provider finto e verifica che il numero o l'albero restituito venga da
    lui, non da psutil.
    """

    def test_il_default_di_produzione_soddisfa_il_protocollo(self):
        """_ProcessTreeProvider espone esattamente i membri del protocollo."""
        provider = _ProcessTreeProvider()
        for name in _membri_protocollo():
            assert hasattr(provider, name), name

    def test_il_default_delega_alle_funzioni_di_modulo(self, monkeypatch):
        """Il provider di produzione chiama worker_tree per nome, non per riferimento.

        La risoluzione per nome e' ciò che mantiene viva la cucitura di
        monkeypatch di tests/test_measurement_edge.py: se l'adattatore
        conservasse il riferimento alla funzione originale, quella
        sostituzione non avrebbe piu' effetto.
        """
        import energy.energy_session as es

        viste = []
        monkeypatch.setattr(
            es, "read_process_table", lambda *a, **k: viste.append("rpt") or []
        )
        provider = _ProcessTreeProvider()
        assert provider.read_process_table() == []
        assert viste == ["rpt"]

    def test_il_singleton_usa_il_provider_di_produzione(self):
        """SESSION, il percorso reale, non inietta nulla: default di produzione."""
        assert type(SESSION._tree) is _ProcessTreeProvider

    def test_find_worker_tree_legge_il_provider_iniettato(self):
        """Con un provider finto l'albero non viene da psutil."""
        session, fake = _sessione_con_albero_finto()
        tree = session.find_worker_tree()
        assert [w.pid for w in tree] == [100, 200, 300]
        assert "read_process_table" in fake.call_log
        assert "build_worker_tree" in fake.call_log

    def test_find_worker_tree_include_il_discendente_per_nome_qualunque(self):
        """cmd.exe entra nell'albero per discendenza, non per nome."""
        session, _ = _sessione_con_albero_finto()
        tree = session.find_worker_tree()
        nomi = {w.pid: w.name for w in tree}
        assert nomi[200] == "cmd.exe"

    def test_find_stray_runner_procs_passa_dal_provider(self):
        """Il runner orfano si vede solo passando dal provider iniettato."""
        session, fake = _sessione_con_albero_finto()
        stray = session.find_stray_runner_procs()
        assert [w.pid for w in stray] == [400]
        assert "stray_runners" in fake.call_log

    def test_find_stray_runner_procs_con_albero_dato_non_lo_ricostruisce(self):
        """Con l'albero passato dal chiamante il provider non rilegge la tabella."""
        session, fake = _sessione_con_albero_finto()
        tree = session.find_worker_tree()
        fake.call_log.clear()
        stray = session.find_stray_runner_procs(tree)
        assert [w.pid for w in stray] == [400]
        assert "build_worker_tree" not in fake.call_log
        assert "read_process_table" in fake.call_log

    def test_find_ollama_procs_restituisce_i_pid_dell_albero(self):
        """La forma di compatibilita' resta sui PID dell'albero iniettato."""
        session, _ = _sessione_con_albero_finto()
        assert session.find_ollama_procs() == [100, 200, 300]

    def test_read_measurement_edge_usa_il_provider_iniettato(self):
        """Anche il bordo di misura legge albero e cpu_times dal provider."""
        session, fake = _sessione_con_albero_finto(
            cpu_times={100: 1.0, 200: 2.0, 300: 3.0}
        )
        edge = session.read_measurement_edge(include_counter=False)
        assert [w.pid for w in edge["tree"]] == [100, 200, 300]
        assert sorted(edge["worker"].values()) == [1.0, 2.0, 3.0]
        assert "read_worker_cpu_times" in fake.call_log

    def test_il_provider_iniettato_e_quello_effettivamente_letto(self):
        """L'istanza tiene il provider iniettato, non una sua copia."""
        session, fake = _sessione_con_albero_finto()
        assert session._tree is fake
        assert not isinstance(session._tree, _ProcessTreeProvider)

    def test_worker_cpu_delta_raggiungibile_attraverso_il_provider(self):
        """Il metodo di completamento del protocollo resta chiamabile.

        Nessun chiamante interno lo usa (i runner importano la funzione pura),
        ma il protocollo lo dichiara: un provider che non ce l'avesse non
        potrebbe essere iniettato al suo posto.
        """
        session, fake = _sessione_con_albero_finto()
        delta = session._tree.worker_cpu_delta({}, {})
        assert delta.d_ollama == 0.0
        assert delta.worker_exit_in_window is False
        assert "worker_cpu_delta" in fake.call_log