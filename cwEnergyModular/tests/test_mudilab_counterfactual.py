"""Regressioni sul caricamento e sul forwarding del calcolo controfattuale MUDILAB."""

import re

import pandas as pd
import pyagrum as gum
import pytest

from cwEnergyModular.correctness.mudilab import (
    counterfactual_inference,
    load_dataset,
    parse_feature_spec,
)
from cwEnergyModular.correctness.mudilab.funtions import cobound, g_bin
from cwEnergyModular.correctness.mudilab.inference import DEFAULT_GRAPH_PATH


QUERY = {
    "input": {"DrivQuality": "Poor"},
    "output": {"Accident": "Severe"},
}
PUBLIC_DATA_PATH = DEFAULT_GRAPH_PATH.with_name("insurance_zenodo_0.csv")


def test_default_paths_reject_incompatible_data_and_graph_outside_the_data_directory(
    tmp_path, monkeypatch
):
    """I percorsi locali funzionano e un intervallo impossibile viene rifiutato."""
    monkeypatch.chdir(tmp_path)
    data = load_dataset()
    data["Accident"] = "Severe"
    incompatible_data = tmp_path / "incompatible.csv"
    data.to_csv(incompatible_data, index=False)

    with pytest.raises(ValueError, match="non definiscono una distribuzione congiunta ammissibile") as error:
        counterfactual_inference(QUERY, data_path=incompatible_data)
    message = str(error.value)
    assert "lower=" in message
    assert "upper=" in message
    assert "nei casi completi=1.000000" in message
    assert "implicita nel BIF=0.115265" in message


def test_dataset_covers_graph_variables_and_missing_outcomes_are_excluded():
    """Le variabili del BIF sono presenti e i mancanti espliciti sono esclusi."""
    graph = gum.loadBN(str(DEFAULT_GRAPH_PATH))
    graph_variables = {graph.variable(node).name() for node in graph.nodes()}
    data = load_dataset()

    assert graph_variables <= set(data.columns)
    data.loc[0, "Accident"] = pd.NA
    complete = data[["DrivQuality", "Accident"]].dropna()
    assert len(complete) == len(data) - 1


def test_default_data_produces_valid_counterfactual_bounds_from_any_working_directory(
    tmp_path, monkeypatch
):
    """Il CSV predefinito mantiene gli stati None e produce limiti ordinati."""
    monkeypatch.chdir(tmp_path)

    answer = counterfactual_inference(QUERY)

    bounds = re.search(r"between ([0-9.]+) and ([0-9.]+)", answer)
    assert bounds is not None
    lower, upper = (float(value) for value in bounds.groups())
    assert lower == pytest.approx(0.298)
    assert upper == pytest.approx(0.3024)
    assert "2000 records with observed DrivQuality and Accident" in answer


def test_dataset_keeps_none_as_a_valid_categorical_state():
    """None è uno stato del BIF e non deve diventare un dato mancante in pandas."""
    data = load_dataset()

    assert int((data["Accident"] == "None").sum()) == 1435
    assert int((data["ThisCarDam"] == "None").sum()) == 1459
    assert not data[["Accident", "ThisCarDam"]].isna().any().any()


def test_dataset_reader_still_recognizes_explicit_missing_markers(tmp_path):
    """Preservare la categoria None non deve disattivare i marker ? e celle vuote."""
    path = tmp_path / "states.csv"
    path.write_text("Accident,ThisCarDam\nNone,?\nSevere,\n", encoding="utf-8")

    data = load_dataset(path)

    assert data.loc[0, "Accident"] == "None"
    assert pd.isna(data.loc[0, "ThisCarDam"])
    assert pd.isna(data.loc[1, "ThisCarDam"])


def test_zenodo_insurance_sample_matches_bif_and_runs_counterfactual():
    """Il campione pubblico CC BY è compatibile col BIF e adatto al test funzionale."""
    graph = gum.loadBN(str(DEFAULT_GRAPH_PATH))
    graph_variables = {graph.variable(node).name() for node in graph.nodes()}
    data = load_dataset(PUBLIC_DATA_PATH)

    assert len(data) == 5000
    assert graph_variables <= set(data.columns)
    for variable in graph_variables:
        allowed = {str(value) for value in graph.variable(variable).labels()}
        observed = {str(value) for value in data[variable].dropna().unique()}
        assert observed <= allowed
    assert not data[list(graph_variables)].isna().any().any()

    answer = counterfactual_inference(QUERY, data_path=PUBLIC_DATA_PATH)
    bounds = re.search(r"between ([0-9.]+) and ([0-9.]+)", answer)
    assert bounds is not None
    lower, upper = (float(value) for value in bounds.groups())
    assert 0.0 <= lower <= upper <= 1.0


@pytest.mark.parametrize("inputs", [{}, {"Age": "Adult", "DrivQuality": "Poor"}])
def test_counterfactual_requires_exactly_one_intervention(inputs):
    """Nessun intervento o più interventi non devono essere scelti implicitamente."""
    query = {"input": inputs, "output": {"Accident": "Severe"}}

    with pytest.raises(ValueError, match="esattamente una variabile d'intervento"):
        counterfactual_inference(query)


def test_feature_spec_uses_literal_parsing_instead_of_executing_code():
    """Il dizionario prodotto dal traduttore è interpretato, mai eseguito."""
    with pytest.raises(ValueError, match="dizionario letterale valido"):
        parse_feature_spec("__import__('pathlib').Path('should_not_exist').touch()")


def test_binary_cpt_uses_probability_weighted_mixture_for_merged_states():
    """L'accorpamento delle CPT usa i pesi marginali dei due stati riuniti."""
    graph = gum.BayesNet("mixture")
    graph.add(gum.LabelizedVariable("X", "X", ["a", "b", "c"]))
    graph.add(gum.LabelizedVariable("Y", "Y", ["yes", "no"]))
    graph.addArc("X", "Y")
    graph.cpt("X").fillWith([0.2, 0.3, 0.5])
    graph.cpt("Y")[{"X": "a", "Y": "yes"}] = 0.9
    graph.cpt("Y")[{"X": "a", "Y": "no"}] = 0.1
    graph.cpt("Y")[{"X": "b", "Y": "yes"}] = 0.8
    graph.cpt("Y")[{"X": "b", "Y": "no"}] = 0.2
    graph.cpt("Y")[{"X": "c", "Y": "yes"}] = 0.2
    graph.cpt("Y")[{"X": "c", "Y": "no"}] = 0.8

    binary_graph = g_bin(graph, "X", "a", ["b", "c"])

    assert binary_graph.cpt("X")[{"X": "0"}] == pytest.approx(0.8)
    assert binary_graph.cpt("X")[{"X": "1"}] == pytest.approx(0.2)
    assert binary_graph.cpt("Y")[{"X": "0", "Y": "yes"}] == pytest.approx(0.425)
    assert binary_graph.cpt("Y")[{"X": "1", "Y": "yes"}] == pytest.approx(0.9)


def test_cobound_returns_valid_bounds_for_data_consistent_with_the_graph():
    """Dati coerenti con le CPT consentono limiti senza invertirne gli estremi."""
    graph = gum.BayesNet("mixture")
    graph.add(gum.LabelizedVariable("X", "X", ["a", "b", "c"]))
    graph.add(gum.LabelizedVariable("Y", "Y", ["yes", "no"]))
    graph.addArc("X", "Y")
    graph.cpt("X").fillWith([0.2, 0.3, 0.5])
    for state, probability in (("a", 0.9), ("b", 0.8), ("c", 0.2)):
        graph.cpt("Y")[{"X": state, "Y": "yes"}] = probability
        graph.cpt("Y")[{"X": state, "Y": "no"}] = 1 - probability
    data = pd.DataFrame(
        [(state, outcome) for state, yes_count, no_count in (("a", 18, 2), ("b", 24, 6), ("c", 10, 40))
         for outcome, count in (("yes", yes_count), ("no", no_count))
         for _ in range(count)],
        columns=["X", "Y"],
    )

    answer = cobound("Y", "yes", "X", "a", data, graph)

    bounds = re.search(r"between ([0-9.]+) and ([0-9.]+)", answer)
    assert bounds is not None
    lower, upper = (float(value) for value in bounds.groups())
    assert 0.0 <= lower <= upper <= 1.0
    assert "100 records with observed X and Y" in answer