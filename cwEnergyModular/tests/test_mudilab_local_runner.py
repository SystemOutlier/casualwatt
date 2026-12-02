"""Test del runner MUDILAB locale senza dipendere da un server Ollama."""

import json

import pyagrum as gum
import pytest

from cwEnergyModular.correctness import evaluate_case, load_case
from cwEnergyModular.correctness.mudilab.inference import DEFAULT_DATA_PATH, DEFAULT_GRAPH_PATH
from cwEnergyModular.correctness.mudilab.local_runner import (
    DEFAULT_MODEL,
    MudilabLocalRunner,
    OllamaChatClient,
    _json_schema_for_graph,
    _execute_inference,
)


class FakeOllama:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def chat(self, model, messages, response_schema=None):
        self.calls.append({"model": model, "messages": messages, "schema": response_schema})
        return next(self.responses)


def test_local_runner_translates_executes_and_scores_a_graph_query():
    """Il caso verifica label, traduzione, argomenti registrati e numero del tool."""
    translation = {"input": {"DrivQuality": "Poor"}, "output": {"Accident": "Severe"}}
    client = FakeOllama([
        json.dumps({"label": "backward_reasoning", "translation": translation}),
        "The probability that Accident is Severe is 0.303.",
    ])
    runner = MudilabLocalRunner(client, "fake-local-model", DEFAULT_GRAPH_PATH, DEFAULT_DATA_PATH)

    record = runner.run_question(
        "INSURANCE-COND-001",
        "Given DrivQuality is Poor, what is the probability that Accident is Severe?",
    )
    case = load_case({
        "task_id": "INSURANCE-COND-001",
        "task_type": "cond_prob",
        "expected_probability": "0.3028224805159034",
        "target_variable": "Accident",
        "target_state": "Severe",
        "evidence_json": json.dumps(translation["input"]),
    })
    result = evaluate_case(
        case,
        label=record["label"],
        translation=record["translation"],
        output=record["output"],
        tool_calls=record["tool_calls"],
    )

    assert record["tool_result"].endswith("0.303")
    assert record["tool_calls"][0]["args"]["features"] == translation
    assert result.label.verdict == "correct"
    assert result.translation.verdict == "correct"
    assert result.output.verdict == "correct"
    assert result.tool_arguments_status == "verified"
    assert result.tool_call_status == "success"
    assert result.end_to_end == "indeterminate"
    assert "no output provenance" in result.notes[0]
    assert len(client.calls) == 2
    assert record["dataset_audit"]["schema_valid"] is True
    assert record["dataset_audit"]["missing_cells"]["Accident"] == 0


def test_requested_qwen3_model_is_the_default_and_schema_uses_bif_states():
    """Il default è il modello richiesto e lo schema esclude nomi/stati inventati."""
    assert DEFAULT_MODEL == "hf.co/lmstudio-community/Qwen3-0.6B-GGUF:Q6_K"
    graph = gum.loadBN(str(DEFAULT_GRAPH_PATH))

    schema = _json_schema_for_graph(graph)
    input_schema = schema["properties"]["translation"]["properties"]["input"]
    output_schema = schema["properties"]["translation"]["properties"]["output"]

    assert "probability" not in output_schema["properties"]
    assert input_schema["properties"]["DrivQuality"]["enum"] == ["Poor", "Normal", "Excellent"]
    assert output_schema["additionalProperties"] is False


def test_coherence_result_preserves_four_decimal_precision():
    """Il ramo coherence deve rispettare la precisione usata dal valutatore."""
    graph = gum.loadBN(str(DEFAULT_GRAPH_PATH))

    result = _execute_inference(
        "coherence",
        {"input": {"DrivQuality": "Poor"}, "output": {"Accident": "Severe"}},
        graph,
        DEFAULT_GRAPH_PATH,
        DEFAULT_DATA_PATH,
    )

    assert result.endswith("probability of 0.3028")


def test_local_ollama_client_rejects_non_loopback_endpoints():
    """Le domande e i dati non devono essere inoltrati a un server remoto."""
    with pytest.raises(ValueError, match="in loopback"):
        OllamaChatClient("https://example.com")


def test_local_runner_marks_invalid_model_translation_as_failed_tool_call():
    """Uno stato non presente nel BIF viene registrato come errore, non corretto in silenzio."""
    client = FakeOllama([
        json.dumps({
            "label": "backward_reasoning",
            "translation": {"input": {"DrivQuality": "unknown"}, "output": {"Accident": "Severe"}},
        }),
    ])
    runner = MudilabLocalRunner(client, "fake-local-model", DEFAULT_GRAPH_PATH, DEFAULT_DATA_PATH)

    record = runner.run_question("INVALID-001", "A deliberately invalid state")

    assert record["tool_calls"][0]["success"] is False
    assert "Stato 'unknown' non valido" in record["tool_error"]
    assert record["output"] == "The analysis tool failed; no result is available."