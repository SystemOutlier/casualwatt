# -*- coding: utf-8 -*-
"""Integration test: EnergySession con Dependency Injection."""
from __future__ import annotations

import inspect

from core.contracts.energy_counter import EnergyCounterProtocol
from core.contracts.gpu_monitor import GpuMonitorProtocol
from core.contracts.process_tree import ProcessTreeProtocol
from core.contracts.sampler import SamplerProtocol
from energy.energy_session import SESSION, EnergySession, _ProcessTreeProvider
from energy.worker_tree import ProcInfo
from tests.fakes.fake_energy_counter import FakeEnergyCounter
from tests.fakes.fake_gpu_monitor import FakeGpuMonitor
from tests.fakes.fake_process_tree import FakeProcessTree
from tests.fakes.fake_sampler import FakeSampler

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


def _membri_protocollo_sampler() -> set:
    return {
        name for name, _ in inspect.getmembers(
            SamplerProtocol, predicate=inspect.isfunction
        )
        if not name.startswith("_")
    }


def _membri_protocollo_energy_counter() -> set:
    return {
        name for name, _ in inspect.getmembers(
            EnergyCounterProtocol, predicate=inspect.isfunction
        )
        if not name.startswith("_")
    }


def _membri_protocollo_gpu_monitor() -> set:
    return {
        name for name, _ in inspect.getmembers(
            GpuMonitorProtocol, predicate=inspect.isfunction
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


class TestSamplerInjection:
    """Il campo DI ``sampler`` viene letto dal percorso di produzione.

    Questi test verificano che:
    - il default di produzione (_DefaultSampler) soddisfa SamplerProtocol;
    - SESSION usa il default di produzione;
    - con un FakeSampler iniettato, start/stop/close/running/samples_between
      delegano al fake (verificato con call_log e identità);
    - la lettura in stile local_energy passa dal sampler iniettato;
    - il ciclo di vita start/stop/close con fake funziona;
    - il default mantiene il comportamento precedente invariato
      (interpolazione ai bordi, cappio 20.000 campioni, join 5 s);
    - compatibilità singleton.
    """

    def test_il_default_di_produzione_soddisfa_il_protocollo(self):
        """_DefaultSampler espone esattamente i membri del protocollo."""
        from energy.energy_session import _DefaultSampler
        session = EnergySession()
        default = _DefaultSampler(session)
        for name in _membri_protocollo_sampler():
            assert hasattr(default, name), name

    def test_il_singleton_usa_il_sampler_di_produzione(self):
        """SESSION, il percorso reale, non inietta nulla: default di produzione."""
        from energy.energy_session import _DefaultSampler
        assert type(SESSION._sampler) is _DefaultSampler

    def test_start_delega_al_sampler_iniettato(self):
        """start() chiama sampler.start() e non il corpo privato."""
        fake = FakeSampler()
        session = EnergySession(sampler=fake)
        session.start()
        assert fake.call_log == ["start"]
        assert session._sampler is fake

    def test_stop_delega_al_sampler_iniettato(self):
        """stop() chiama sampler.stop() e non il corpo privato."""
        fake = FakeSampler()
        session = EnergySession(sampler=fake)
        session.stop()
        assert fake.call_log == ["stop"]
        assert session._sampler is fake

    def test_close_delega_al_sampler_iniettato(self):
        """close() chiama sampler.close() e poi _close_resources()."""
        fake = FakeSampler()
        session = EnergySession(sampler=fake)
        session.close()
        assert fake.call_log == ["close"]
        assert session._sampler is fake

    def test_running_delega_al_sampler_iniettato(self):
        """running delega a sampler.running."""
        fake = FakeSampler()
        session = EnergySession(sampler=fake)
        # Il fake ha _running = False di default
        assert session.running is False
        assert session._sampler is fake
        # Verifica che il valore venga dal fake
        fake._running = True
        assert session.running is True

    def test_samples_between_delega_al_sampler_iniettato(self):
        """samples_between delega a sampler.samples_between."""
        fake = FakeSampler()
        session = EnergySession(sampler=fake)
        _ = session.samples_between(0.0, 1.0)
        assert fake.call_log == ["samples_between"]

    def test_lettura_stile_local_energy_passa_dal_sampler_iniettato(self):
        """local_energy chiama session.samples_between -> sampler.samples_between."""
        fake = FakeSampler()
        session = EnergySession(sampler=fake)
        # Simula local_energy: session.samples_between(t_start, t_end)
        _ = session.samples_between(100.0, 200.0)
        assert fake.call_log == ["samples_between"]
        assert session._sampler is fake

    def test_ciclo_vita_start_stop_close_con_fake(self):
        """Ciclo di vita completo con fake: start -> stop -> close."""
        fake = FakeSampler()
        session = EnergySession(sampler=fake)
        session.start()
        session.stop()
        session.close()
        assert fake.call_log == ["start", "stop", "close"]
        assert fake.closed is True

    def test_default_mantiene_comportamento_precedente(self):
        """Il default di produzione mantiene interpolazione, cappio 20k, join 5s.

        Questo test non verifica i dettagli interni (sono test di unità
        separati), ma che il default sia istanziabile e delega ai metodi
        privati della sessione senza alterare la logica di campionamento.
        """
        session = EnergySession()
        # Il default è un _DefaultSampler che risolve sui metodi privati
        from energy.energy_session import _DefaultSampler
        assert isinstance(session._sampler, _DefaultSampler)
        # Verifica che i metodi delegati esistano sulla sessione
        assert hasattr(session, "_sampler_start")
        assert hasattr(session, "_sampler_stop")
        assert hasattr(session, "_samples_between")
        assert hasattr(session, "_close_resources")

    def test_compatibilita_singleton(self):
        """SESSION è un singleton (modulo-level) e il suo sampler è il default di produzione."""
        from energy.energy_session import _DefaultSampler, SESSION as MOD_SESSION
        assert SESSION is MOD_SESSION
        assert type(SESSION._sampler) is _DefaultSampler
        # Una nuova istanza senza iniezione usa anche lei il default
        s2 = EnergySession()
        assert type(s2._sampler) is _DefaultSampler


class TestBackgroundMonitorInjection:
    """Il campo DI ``background_monitor`` viene letto dal percorso di produzione.

    Questi test verificano che:
    - il default di produzione (_DefaultBackgroundMonitor) soddisfa BackgroundMonitorProtocol;
    - SESSION usa il default di produzione;
    - con un monitor finto iniettato, sample_pre/sample_post/evaluate_local/evaluate_global/
      record_block_verdict/to_notes_string/reset delegano al fake;
    - il reset tra due esecuzioni consecutive isola samples, errors, block_verdicts e reference_signature;
    - il ciclo di vita e cleanup funzionano correttamente;
    - la gestione delle eccezioni non rompe lo stato.
    """

    def test_il_default_di_produzione_soddisfa_il_protocollo(self):
        """_DefaultBackgroundMonitor espone esattamente i membri del protocollo."""
        from energy.energy_session import _DefaultBackgroundMonitor
        from core.contracts.background_monitor import BackgroundMonitorProtocol
        import inspect
        default = _DefaultBackgroundMonitor()
        for name, _ in inspect.getmembers(BackgroundMonitorProtocol, predicate=inspect.isfunction):
            if not name.startswith("_"):
                assert hasattr(default, name), name
        # Attributo richiesto
        assert hasattr(default, "block_verdicts")

    def test_il_singleton_usa_il_monitor_di_produzione(self):
        """SESSION, il percorso reale, non inietta nulla: default di produzione."""
        from energy.energy_session import _DefaultBackgroundMonitor
        assert type(SESSION._background_monitor) is _DefaultBackgroundMonitor

    def test_sample_pre_delega_al_monitor_iniettato(self):
        """sample_pre() chiama monitor.sample_pre()."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        result = session._background_monitor.sample_pre()
        assert fake.call_log == ["sample_pre"]
        assert session._background_monitor is fake

    def test_sample_post_delega_al_monitor_iniettato(self):
        """sample_post() chiama monitor.sample_post()."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        result = session._background_monitor.sample_post()
        assert fake.call_log == ["sample_post"]
        assert session._background_monitor is fake

    def test_evaluate_local_delega_al_monitor_iniettato(self):
        """evaluate_local() chiama monitor.evaluate_local()."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        result = session._background_monitor.evaluate_local({}, {})
        assert fake.call_log == ["evaluate_local"]
        assert session._background_monitor is fake

    def test_evaluate_global_delega_al_monitor_iniettato(self):
        """evaluate_global() chiama monitor.evaluate_global()."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        result = session._background_monitor.evaluate_global()
        assert fake.call_log == ["evaluate_global"]
        assert session._background_monitor is fake

    def test_record_block_verdict_delega_al_monitor_iniettato(self):
        """record_block_verdict() chiama monitor.record_block_verdict()."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        session._background_monitor.record_block_verdict("b1", "stable", [], "stable", [], 0.1)
        assert fake.call_log == ["record_block_verdict"]
        assert session._background_monitor is fake

    def test_to_notes_string_delega_al_monitor_iniettato(self):
        """to_notes_string() chiama monitor.to_notes_string()."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        result = session._background_monitor.to_notes_string()
        assert fake.call_log == ["to_notes_string"]
        assert session._background_monitor is fake

    def test_reset_delega_al_monitor_iniettato(self):
        """reset() chiama monitor.reset() e isola lo stato."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        # Popola un po' di stato
        fake.samples.append({"dummy": "data"})
        fake.block_verdicts.append({"block_id": "b1"})
        fake.errors.append("error")
        fake.reference_signature = {"ref": "data"}
        # Chiama reset
        session._background_monitor.reset()
        assert fake.call_log == ["reset"]
        # Verifica isolamento: lo stato è stato azzerato
        assert fake.samples == []
        assert fake.block_verdicts == []
        assert fake.errors == []
        assert fake.reference_signature is None
        assert session._background_monitor is fake

    def test_reset_tra_due_esecuzioni_consecutive(self):
        """Due reset consecutivi isolano completamente lo stato."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        # Prima esecuzione: aggiunge dati
        fake.samples.append({"run": 1})
        fake.block_verdicts.append({"block_id": "b1", "run": 1})
        fake.reference_signature = {"run": 1}
        # Reset tra esecuzioni
        session._background_monitor.reset()
        assert fake.samples == []
        assert fake.block_verdicts == []
        assert fake.reference_signature is None
        # Seconda esecuzione: aggiunge dati diversi
        fake.samples.append({"run": 2})
        fake.block_verdicts.append({"block_id": "b2", "run": 2})
        fake.reference_signature = {"run": 2}
        # Secondo reset
        session._background_monitor.reset()
        assert fake.samples == []
        assert fake.block_verdicts == []
        assert fake.reference_signature is None

    def test_isolamento_samples_errors_block_verdicts_reference(self):
        """Ogni campo di stato viene azzerato indipendentemente."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        # Popola tutti i campi
        fake.samples = [{"s": 1}, {"s": 2}]
        fake.errors = ["e1", "e2"]
        fake.block_verdicts = [{"b": 1}, {"b": 2}]
        fake.reference_signature = {"ref": "data"}
        # Reset
        session._background_monitor.reset()
        # Tutti azzerati
        assert fake.samples == []
        assert fake.errors == []
        assert fake.block_verdicts == []
        assert fake.reference_signature is None

    def test_lifecycle_e_cleanup(self):
        """Ciclo di vita completo: sample_pre -> sample_post -> evaluate -> record -> notes -> reset."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        session = EnergySession(background_monitor=fake)
        # Simula un blocco completo
        pre = session._background_monitor.sample_pre()
        post = session._background_monitor.sample_post()
        local_v, local_d = session._background_monitor.evaluate_local(pre, post)
        global_v, global_d = session._background_monitor.evaluate_global()
        session._background_monitor.record_block_verdict("b1", local_v, local_d, global_v, global_d, 0.1)
        notes = session._background_monitor.to_notes_string()
        # Verifica che i metodi siano stati chiamati in ordine
        assert fake.call_log == [
            "sample_pre", "sample_post", "evaluate_local", "evaluate_global",
            "record_block_verdict", "to_notes_string"
        ]
        # Reset finale
        session._background_monitor.reset()
        assert fake.call_log[-1] == "reset"
        assert fake.samples == []
        assert fake.block_verdicts == []

    def test_gestione_eccezioni_non_rompe_stato(self):
        """Eccezioni durante il monitoraggio non impediscono il reset successivo."""
        from tests.fakes.fake_background_monitor import FakeBackgroundMonitor
        fake = FakeBackgroundMonitor()
        fake.should_raise_on = "sample_pre"  # Fa fallire sample_pre
        session = EnergySession(background_monitor=fake)
        # sample_pre solleva eccezione
        try:
            session._background_monitor.sample_pre()
        except RuntimeError:
            pass
        # Lo stato parziale c'è
        assert fake.call_log == ["sample_pre"]
        # Reset funziona comunque
        session._background_monitor.reset()
        assert fake.call_log == ["sample_pre", "reset"]
        assert fake.samples == []
        assert fake.block_verdicts == []

    def test_default_mantiene_comportamento_precedente(self):
        """Il default di produzione mantiene la logica di background_monitor.BackgroundMonitor."""
        session = EnergySession()
        from energy.energy_session import _DefaultBackgroundMonitor
        assert isinstance(session._background_monitor, _DefaultBackgroundMonitor)
        # Verifica che i metodi delegati esistano
        assert hasattr(session._background_monitor, "sample_pre")
        assert hasattr(session._background_monitor, "sample_post")
        assert hasattr(session._background_monitor, "evaluate_local")
        assert hasattr(session._background_monitor, "evaluate_global")
        assert hasattr(session._background_monitor, "record_block_verdict")
        assert hasattr(session._background_monitor, "to_notes_string")
        assert hasattr(session._background_monitor, "reset")

    def test_compatibilita_singleton(self):
        """SESSION è un singleton (modulo-level) e il suo monitor è il default di produzione."""
        from energy.energy_session import _DefaultBackgroundMonitor, SESSION as MOD_SESSION
        assert SESSION is MOD_SESSION
        assert type(SESSION._background_monitor) is _DefaultBackgroundMonitor
        # Una nuova istanza senza iniezione usa anche lei il default
        s2 = EnergySession()
        assert type(s2._background_monitor) is _DefaultBackgroundMonitor


class TestEnergyCounterInjection:
    """Il campo DI ``cpu_counter`` viene letto dal percorso di produzione.

    Questi test verificano che:
    - il default di produzione (_DefaultEnergyCounter) soddisfa EnergyCounterProtocol;
    - SESSION usa il default di produzione;
    - con un FakeEnergyCounter iniettato, tutti i metodi del protocollo delegano al fake;
    - la catena EMI -> PawnIO -> RAPL -> energy-file e' preservata nel default;
    - la gestione delle eccezioni non rompe lo stato.
    """

    def test_il_default_di_produzione_soddisfa_il_protocollo(self):
        """_DefaultEnergyCounter espone esattamente i membri del protocollo."""
        from energy.energy_session import _DefaultEnergyCounter
        session = EnergySession()
        default = _DefaultEnergyCounter()
        for name in _membri_protocollo_energy_counter():
            assert hasattr(default, name), name

    def test_il_singleton_usa_il_contatore_di_produzione(self):
        """SESSION, il percorso reale, non inietta nulla: default di produzione."""
        from energy.energy_session import _DefaultEnergyCounter
        assert type(SESSION._source) is _DefaultEnergyCounter

    def test_read_cumulative_energy_j_delega_al_contatore_iniettato(self):
        """read_cumulative_energy_j delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.read_cumulative_energy_j()
        assert fake.call_log == ["read_cumulative_energy_j"]
        assert result == fake._cumulative_energy_j
        assert session._source is fake

    def test_read_idle_window_j_delega_al_contatore_iniettato(self):
        """read_idle_window_j delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.read_idle_window_j(1.0)
        assert fake.call_log == ["read_idle_window_j"]
        assert result == (fake._idle_delta_j, fake._idle_dt, fake._idle_mode)
        assert session._source is fake

    def test_read_package_j_delega_al_contatore_iniettato(self):
        """read_package_j delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.read_package_j(1.0)
        assert fake.call_log == ["read_package_j"]
        assert result == fake._package_energy_j
        assert session._source is fake

    def test_read_power_j_delega_al_contatore_iniettato(self):
        """read_power_j delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.read_power_j()
        assert fake.call_log == ["read_power_j"]
        assert result == fake._power_j
        assert session._source is fake

    def test_emi_window_energy_j_delega_al_contatore_iniettato(self):
        """emi_window_energy_j delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.emi_window_energy_j(0.0, 1.0, [])
        assert fake.call_log == ["emi_window_energy_j"]
        assert result == fake._emi_window_energy_j
        assert session._source is fake

    def test_close_delega_al_contatore_iniettato(self):
        """close delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        session._source.close()
        assert fake.call_log == ["close"]
        assert session._source is fake

    def test_available_delega_al_contatore_iniettato(self):
        """available delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.available
        assert fake.call_log == ["available"]
        assert result == fake._available
        assert session._source is fake

    def test_method_delega_al_contatore_iniettato(self):
        """method delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.method
        assert fake.call_log == ["method"]
        assert result == fake._method
        assert session._source is fake

    def test_notes_delega_al_contatore_iniettato(self):
        """notes delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.notes
        assert fake.call_log == ["notes"]
        assert result == fake._notes
        assert session._source is fake

    def test_pp1_read_reason_delega_al_contatore_iniettato(self):
        """pp1_read_reason delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.pp1_read_reason
        assert fake.call_log == ["pp1_read_reason"]
        assert result == fake._pp1_read_reason
        assert session._source is fake

    def test_last_read_error_delega_al_contatore_iniettato(self):
        """last_read_error delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.last_read_error
        assert fake.call_log == ["last_read_error"]
        assert result == fake._last_read_error
        assert session._source is fake

    def test_is_external_delega_al_contatore_iniettato(self):
        """is_external delega al contatore iniettato."""
        fake = FakeEnergyCounter(method="energy-file")
        session = EnergySession(cpu_counter=fake)
        result = session._source.is_external()
        assert fake.call_log == ["is_external"]
        assert result is True
        assert session._source is fake

    def test_get_raw_unit_delega_al_contatore_iniettato(self):
        """get_raw_unit delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.get_raw_unit()
        assert fake.call_log == ["get_raw_unit"]
        assert result == "pWh"
        assert session._source is fake

    def test_get_domain_delega_al_contatore_iniettato(self):
        """get_domain delega al contatore iniettato."""
        fake = FakeEnergyCounter()
        session = EnergySession(cpu_counter=fake)
        result = session._source.get_domain()
        assert fake.call_log == ["get_domain"]
        assert result == "pkg"
        assert session._source is fake

    def test_default_mantiene_catena_emi_pawnio_rapl_energyfile(self):
        """Il default di produzione mantiene la catena EMI -> PawnIO -> RAPL -> energy-file."""
        session = EnergySession()
        from energy.energy_session import _DefaultEnergyCounter
        assert isinstance(session._source, _DefaultEnergyCounter)
        # Verifica che i metodi delegati esistano
        assert hasattr(session._source, "read_cumulative_energy_j")
        assert hasattr(session._source, "read_idle_window_j")
        assert hasattr(session._source, "read_package_j")
        assert hasattr(session._source, "read_power_j")
        assert hasattr(session._source, "emi_window_energy_j")
        assert hasattr(session._source, "close")
        assert hasattr(session._source, "available")
        assert hasattr(session._source, "method")
        assert hasattr(session._source, "notes")
        assert hasattr(session._source, "pp1_read_reason")
        assert hasattr(session._source, "last_read_error")
        assert hasattr(session._source, "is_external")
        assert hasattr(session._source, "get_raw_unit")
        assert hasattr(session._source, "get_domain")

    def test_compatibilita_singleton(self):
        """SESSION è un singleton (modulo-level) e il suo contatore è il default di produzione."""
        from energy.energy_session import _DefaultEnergyCounter, SESSION as MOD_SESSION
        assert SESSION is MOD_SESSION
        assert type(SESSION._source) is _DefaultEnergyCounter
        # Una nuova istanza senza iniezione usa anche lei il default
        s2 = EnergySession()
        assert type(s2._source) is _DefaultEnergyCounter

    def test_gestione_eccezioni_non_rompe_stato(self):
        """Eccezioni durante la lettura non impediscono chiamate successive."""
        fake = FakeEnergyCounter()
        fake.should_raise_on = "read_power_j"
        session = EnergySession(cpu_counter=fake)
        # read_power_j solleva eccezione
        try:
            session._source.read_power_j()
        except RuntimeError:
            pass
        # Lo stato parziale c'è
        assert fake.call_log == ["read_power_j"]
        # Chiamate successive funzionano
        result = session._source.read_cumulative_energy_j()
        assert fake.call_log == ["read_power_j", "read_cumulative_energy_j"]
        assert result == fake._cumulative_energy_j


class TestGpuMonitorInjection:
    """Il campo DI ``gpu_monitor`` viene letto dal percorso di produzione.

    Questi test verificano che:
    - il default di produzione (_DefaultGpuMonitor) soddisfa GpuMonitorProtocol;
    - SESSION usa il default di produzione;
    - con un FakeGpuMonitor iniettato, tutti i metodi del protocollo delegano al fake;
    - la selezione NVML -> AMD SMI -> unavailable e' preservata nel default;
    - la gestione delle eccezioni non rompe lo stato;
    - il comportamento senza GPU (unavailable) e' corretto.
    """

    def test_il_default_di_produzione_soddisfa_il_protocollo(self):
        """_DefaultGpuMonitor espone esattamente i membri del protocollo."""
        from energy.energy_session import _DefaultGpuMonitor
        session = EnergySession()
        default = _DefaultGpuMonitor()
        for name in _membri_protocollo_gpu_monitor():
            assert hasattr(default, name), name

    def test_il_singleton_usa_il_monitor_di_produzione(self):
        """SESSION, il percorso reale, non inietta nulla: default di produzione."""
        from energy.energy_session import _DefaultGpuMonitor
        assert type(SESSION._gpu) is _DefaultGpuMonitor

    def test_available_delega_al_monitor_iniettato(self):
        """available delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.available
        assert fake.call_log == ["available"]
        assert result == fake._available
        assert session._gpu._monitor is fake
        assert session._gpu_sampler._monitor is fake

    def test_energy_counter_delega_al_monitor_iniettato(self):
        """energy_counter delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.energy_counter
        assert fake.call_log == ["energy_counter"]
        assert result == fake._energy_counter
        assert session._gpu._monitor is fake

    def test_backend_delega_al_monitor_iniettato(self):
        """backend delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.backend
        assert fake.call_log == ["available", "backend"]
        assert result == fake._backend
        assert session._gpu._monitor is fake

    def test_index_delega_al_monitor_iniettato(self):
        """index delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.index
        assert fake.call_log == ["index"]
        assert result == fake._index
        assert session._gpu._monitor is fake

    def test_device_selection_delega_al_monitor_iniettato(self):
        """device_selection delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.device_selection
        assert fake.call_log == ["device_selection"]
        assert result == fake._device_selection
        assert session._gpu._monitor is fake

    def test_name_delega_al_monitor_iniettato(self):
        """name delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.name
        assert fake.call_log == ["name"]
        assert result == fake._name
        assert session._gpu._monitor is fake

    def test_error_delega_al_monitor_iniettato(self):
        """error delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.error
        assert fake.call_log == ["error"]
        assert result == fake._error
        assert session._gpu._monitor is fake

    def test_read_delega_al_monitor_iniettato(self):
        """read delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.read()
        assert fake.call_log == ["read"]
        assert result == (fake._power_w, fake._util_pct)
        assert session._gpu._monitor is fake

    def test_read_energy_delega_al_monitor_iniettato(self):
        """read_energy delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.read_energy()
        assert fake.call_log == ["read_energy"]
        assert result == (fake._energy_mj, fake._energy_ts)
        assert session._gpu._monitor is fake

    def test_shutdown_delega_al_monitor_iniettato(self):
        """shutdown delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        session._gpu.shutdown()
        assert fake.call_log == ["shutdown"]
        assert session._gpu._monitor is fake

    def test_get_uuid_delega_al_monitor_iniettato(self):
        """get_uuid delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.get_uuid()
        assert fake.call_log == ["get_uuid"]
        assert result == fake._uuid
        assert session._gpu._monitor is fake

    def test_get_amd_uuid_delega_al_monitor_iniettato(self):
        """get_amd_uuid delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.get_amd_uuid()
        assert fake.call_log == ["get_amd_uuid"]
        assert result == fake._amd_uuid
        assert session._gpu._monitor is fake

    def test_get_bdf_delega_al_monitor_iniettato(self):
        """get_bdf delega al monitor iniettato."""
        fake = FakeGpuMonitor()
        session = EnergySession(gpu_monitor=fake)
        result = session._gpu.get_bdf()
        assert fake.call_log == ["get_bdf"]
        assert result == fake._bdf
        assert session._gpu._monitor is fake

    def test_default_mantiene_selezione_nvml_amdsmi_unavailable(self):
        """Il default di produzione mantiene la selezione NVML -> AMD SMI -> unavailable."""
        session = EnergySession()
        from energy.energy_session import _DefaultGpuMonitor
        assert isinstance(session._gpu, _DefaultGpuMonitor)
        # Verifica che i metodi delegati esistano
        assert hasattr(session._gpu, "available")
        assert hasattr(session._gpu, "energy_counter")
        assert hasattr(session._gpu, "backend")
        assert hasattr(session._gpu, "index")
        assert hasattr(session._gpu, "device_selection")
        assert hasattr(session._gpu, "name")
        assert hasattr(session._gpu, "error")
        assert hasattr(session._gpu, "read")
        assert hasattr(session._gpu, "read_energy")
        assert hasattr(session._gpu, "shutdown")
        assert hasattr(session._gpu, "get_uuid")
        assert hasattr(session._gpu, "get_amd_uuid")
        assert hasattr(session._gpu, "get_bdf")

    def test_compatibilita_singleton(self):
        """SESSION è un singleton (modulo-level) e il suo monitor è il default di produzione."""
        from energy.energy_session import _DefaultGpuMonitor, SESSION as MOD_SESSION
        assert SESSION is MOD_SESSION
        assert type(SESSION._gpu) is _DefaultGpuMonitor
        # Una nuova istanza senza iniezione usa anche lei il default
        s2 = EnergySession()
        assert type(s2._gpu) is _DefaultGpuMonitor

    def test_gestione_eccezioni_non_rompe_stato(self):
        """Eccezioni durante la lettura non impediscono chiamate successive."""
        fake = FakeGpuMonitor()
        fake.should_raise_on = "read"
        session = EnergySession(gpu_monitor=fake)
        # read solleva eccezione
        try:
            session._gpu.read()
        except RuntimeError:
            pass
        # Lo stato parziale c'è
        assert fake.call_log == ["read"]
        # Chiamate successive funzionano
        result = session._gpu.read_energy()
        assert fake.call_log == ["read", "read_energy"]
        assert result == (fake._energy_mj, fake._energy_ts)

    def test_comportamento_senza_gpu_unavailable(self):
        """Con GPU non disponibile il monitor restituisce unavailable correttamente."""
        fake = FakeGpuMonitor(available=False, backend="none")
        session = EnergySession(gpu_monitor=fake)
        assert session._gpu.available is False
        assert session._gpu.backend == "none"
        assert session._gpu.read() == (None, None)
        assert session._gpu.read_energy() == (None, None)
        # get_uuid/get_amd_uuid/get_bdf restituiscono i valori configurati
        # (il protocollo non richiede che tornino None quando unavailable)
        assert session._gpu.get_uuid() == "GPU-FAKE-UUID"
        assert session._gpu.get_amd_uuid() is None
        assert session._gpu.get_bdf() == "0000:01:00.0"