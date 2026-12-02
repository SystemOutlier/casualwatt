"""Esecuzione locale del flusso MUDILAB con Ollama e valutazione CasualWatt."""

from __future__ import annotations

import argparse
import csv
import json
import math
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

import pyagrum as gum

if __package__:
    from ...evaluation_runner import summarize_records, write_jsonl
    from ...mudilab_adapter import evaluate_case, load_case
    from .inference import DEFAULT_DATA_PATH, DEFAULT_GRAPH_PATH, counterfactual_inference, load_dataset
else:
    from evaluation_runner import summarize_records, write_jsonl
    from mudilab_adapter import evaluate_case, load_case
    from inference import DEFAULT_DATA_PATH, DEFAULT_GRAPH_PATH, counterfactual_inference, load_dataset


_LABELS = ("backward_reasoning", "intervention", "coherence", "influence", "counterfactual")
DEFAULT_MODEL = "hf.co/lmstudio-community/Qwen3-0.6B-GGUF:Q6_K"


def _json_schema_for_graph(graph: Any) -> dict[str, Any]:
    variable_properties = {}
    for node in graph.nodes():
        variable = graph.variable(node)
        variable_properties[variable.name()] = {
            "type": "string",
            "enum": [str(label) for label in variable.labels()],
        }
    return {
        "type": "object",
        "properties": {
            "label": {"type": "string", "enum": list(_LABELS)},
            "translation": {
                "type": "object",
                "properties": {
                    "input": {
                        "type": "object",
                        "properties": variable_properties,
                        "additionalProperties": False,
                    },
                    "output": {
                        "type": "object",
                        "properties": variable_properties,
                        "additionalProperties": False,
                    },
                },
                "required": ["input", "output"],
                "additionalProperties": False,
            },
        },
        "required": ["label", "translation"],
        "additionalProperties": False,
    }


class OllamaChatClient:
    """Client minimo per l'API chat locale di Ollama, senza SDK aggiuntivi."""

    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout_s: float = 120.0):
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in {
            "127.0.0.1", "localhost", "::1"
        }:
            raise ValueError("Per proteggere i dati MUDILAB, Ollama deve essere raggiunto in loopback.")
        if timeout_s <= 0 or not math.isfinite(timeout_s):
            raise ValueError("timeout_s deve essere un numero finito e positivo.")
        self.endpoint = f"{base_url.rstrip('/')}/api/chat"
        self.timeout_s = timeout_s

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        response_schema: Mapping[str, Any] | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"temperature": 0},
        }
        if response_schema is not None:
            payload["format"] = dict(response_schema)
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                body = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Chiamata al modello Ollama {model!r} non riuscita: {exc}") from exc
        content = body.get("message", {}).get("content")
        if not isinstance(content, str):
            raise RuntimeError("Ollama non ha restituito message.content testuale.")
        return content


def _dataset_audit(data: Any, graph: Any) -> dict[str, Any]:
    graph_variables = {graph.variable(node).name() for node in graph.nodes()}
    missing_columns = sorted(graph_variables - set(data.columns))
    invalid_values: dict[str, list[str]] = {}
    missing_cells: dict[str, int] = {}
    for variable in sorted(graph_variables & set(data.columns)):
        allowed = {str(value) for value in graph.variable(variable).labels()}
        observed = {str(value) for value in data[variable].dropna().unique()}
        invalid = sorted(observed - allowed)
        if invalid:
            invalid_values[variable] = invalid
        missing_cells[variable] = int(data[variable].isna().sum())
    return {
        "rows": int(len(data)),
        "graph_variables": len(graph_variables),
        "missing_columns": missing_columns,
        "invalid_values": invalid_values,
        "missing_cells": missing_cells,
        "schema_valid": not missing_columns and not invalid_values,
    }


def _prompt_for_translation(question: str, graph: Any) -> list[dict[str, str]]:
    variables = []
    for node in graph.nodes():
        variable = graph.variable(node)
        variables.append(f"{variable.name()}: {', '.join(variable.labels())}")
    system = (
        "Sei il classificatore e traduttore di query causali MUDILAB. "
        "Rispondi esclusivamente con l'oggetto JSON richiesto. "
        "Le label sono backward_reasoning (probabilità condizionata), "
        "intervention (intervento do), coherence (compatibilità delle evidenze), "
        "influence (domanda sulla struttura causale) e counterfactual "
        "(esito controfattuale). Nella traduzione usa solo nomi e stati del grafo. "
        "Regola fondamentale: input contiene soltanto le evidenze o gli interventi "
        "dichiarati dall'utente, mai la variabile richiesta; output contiene soltanto "
        "la variabile e lo stato richiesti, mai chiavi come probability o answer. "
        "Esempio: 'Given Age is Adult, what is the probability that GoodStudent is False?' "
        "diventa label backward_reasoning, input {'Age':'Adult'}, "
        "output {'GoodStudent':'False'}. Non inventare variabili o valori."
    )
    user = (
        f"Variabili e stati ammessi:\n{chr(10).join(variables)}\n\n"
        f"Query dell'utente:\n{question}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _validate_translation(label: str, translation: Mapping[str, Any], graph: Any) -> None:
    if label not in _LABELS:
        raise ValueError(f"Label MUDILAB non supportata: {label!r}.")
    inputs = translation["input"]
    outputs = translation["output"]
    if len(outputs) != 1:
        raise ValueError("La traduzione deve contenere esattamente una variabile in output.")
    if not inputs:
        raise ValueError("La traduzione deve contenere almeno una condizione/intervento in input.")
    graph_variables = {graph.variable(node).name() for node in graph.nodes()}
    for variable, value in [*inputs.items(), *outputs.items()]:
        if variable not in graph_variables:
            raise ValueError(f"Variabile assente dal grafo: {variable!r}.")
        if label == "intervention" and variable in outputs and value == "Not necessary":
            continue
        if not isinstance(value, str) or value not in graph.variable(variable).labels():
            raise ValueError(f"Stato {value!r} non valido per la variabile {variable!r}.")


def _execute_inference(
    label: str,
    translation: Mapping[str, Any],
    graph: Any,
    graph_path: Path,
    data_path: Path,
) -> str:
    inputs = dict(translation["input"])
    target, target_state = next(iter(translation["output"].items()))
    if label == "counterfactual":
        return counterfactual_inference(translation, graph_path=graph_path, data_path=data_path)

    if label == "backward_reasoning":
        inference = gum.LazyPropagation(graph)
        inference.setEvidence(inputs)
        inference.makeInference()
        probability = inference.posterior(target)[list(graph.variable(target).labels()).index(target_state)]
        return (
            f"The probability of {target} is {target_state} given the provided conditions is "
            f"{round(float(probability), 3)}"
        )

    if label == "intervention":
        import pyagrum.causal as csl

        if len(inputs) not in (1, 2):
            raise ValueError("Il ramo intervention MUDILAB supporta uno o due interventi.")
        causal_model = csl.CausalModel(gum.BayesNet(graph))
        doing: str | list[str] = next(iter(inputs)) if len(inputs) == 1 else list(inputs)
        formula, impact, explanation = csl.causalImpact(
            causal_model, on=target, doing=doing, values=inputs
        )
        if formula is None:
            return f"Non identifiable Query! Explanation: {explanation}"
        if target_state == "Not necessary":
            return f"The probability of {target} given the current intervention is {round(float(impact), 3)}"
        probability = impact[list(graph.variable(target).labels()).index(target_state)]
        return (
            f"The probability of {target} equal to {target_state} given the current intervention is "
            f"{round(float(probability), 3)}"
        )

    if label == "coherence":
        inference = gum.LazyPropagation(graph)
        inference.setEvidence(inputs)
        inference.makeInference()
        probability = float(
            inference.posterior(target)[list(graph.variable(target).labels()).index(target_state)]
        )
        if probability >= 0.60:
            return (
                f"Evidences are compatible with a single {target} of {target_state} "
                f"with a probability of {round(probability, 4)}"
            )
        return (
            f"Evidences are NOT strongly compatible with a single {target} of {target_state} "
            f"with a probability of {round(probability, 4)}"
        )

    raise ValueError("Il ramo influence del materiale originale richiede un valutatore dedicato.")


class MudilabLocalRunner:
    """Orchestra SLM locale, tool MUDILAB e scoring sul riferimento fornito."""

    def __init__(
        self,
        client: Any,
        model: str,
        graph_path: str | Path | None = None,
        data_path: str | Path | None = None,
    ):
        self.client = client
        self.model = model
        self.graph_path = Path(graph_path) if graph_path is not None else DEFAULT_GRAPH_PATH
        self.data_path = Path(data_path) if data_path is not None else DEFAULT_DATA_PATH
        if not self.graph_path.is_file():
            raise FileNotFoundError(f"Grafo causale non trovato: {self.graph_path}")
        if not self.data_path.is_file():
            raise FileNotFoundError(f"Dataset MUDILAB non trovato: {self.data_path}")
        self.graph = gum.loadBN(str(self.graph_path))
        self.dataset_audit = _dataset_audit(load_dataset(self.data_path), self.graph)

    def run_question(self, task_id: str, question: str) -> dict[str, Any]:
        if not question.strip():
            raise ValueError(f"La query {task_id!r} è vuota.")
        raw_plan = self.client.chat(
            self.model,
            _prompt_for_translation(question, self.graph),
            _json_schema_for_graph(self.graph),
        )
        label = ""
        translation: Any = raw_plan
        call_id = uuid.uuid4().hex
        call: dict[str, Any] | None = None
        try:
            plan = json.loads(raw_plan)
            label = str(plan["label"]).strip().lower()
            translation = plan["translation"]
            if not isinstance(translation, Mapping):
                raise ValueError("Il campo translation deve essere un oggetto JSON.")
            translation = {"input": dict(translation["input"]), "output": dict(translation["output"])}
            _validate_translation(label, translation, self.graph)
            call = {
                "name": "cau_inference",
                "call_id": call_id,
                "args": {
                    "label": label,
                    "features": translation,
                    "path": str(self.graph_path),
                    "data_path": str(self.data_path),
                },
            }
            tool_text = _execute_inference(
                label, translation, self.graph, self.graph_path, self.data_path
            )
            call.update({"success": True, "text": tool_text, "result": tool_text})
        except Exception as exc:
            tool_text = ""
            if call is None:
                call = {
                    "name": "cau_inference",
                    "call_id": call_id,
                    "args": {"label": label, "features": translation},
                }
            call.update({"success": False, "error": f"{type(exc).__name__}: {exc}"})

        answer_error = ""
        if tool_text:
            try:
                output = self.client.chat(
                    self.model,
                    [
                        {
                            "role": "system",
                            "content": (
                                "Rispondi brevemente nella lingua della domanda. Usa il risultato del tool "
                                "come unica fonte; conserva esattamente ogni numero e non aggiungere "
                                "probabilità o limiti non presenti nel risultato."
                            ),
                        },
                        {"role": "user", "content": f"Domanda: {question}\nRisultato tool: {tool_text}"},
                    ],
                )
            except Exception as exc:
                output = ""
                answer_error = f"{type(exc).__name__}: {exc}"
        else:
            output = "The analysis tool failed; no result is available."

        return {
            "task_id": task_id,
            "question": question,
            "model": self.model,
            "label": label,
            "translation": translation,
            "output": output,
            "tool_calls": [call],
            "tool_result": tool_text,
            "tool_error": call.get("error", ""),
            "answer_generation_error": answer_error,
            "dataset_audit": self.dataset_audit,
        }


def _read_cases(path: Path) -> list[tuple[Any, str]]:
    allowed_types = {"cond_prob", "inter", "coherence", "counterfactual", "influence"}
    cases: list[tuple[Any, str]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for line_number, row in enumerate(csv.DictReader(handle), 2):
            case = load_case(row)
            question = str(row.get("question", "")).strip()
            if not case.task_id.strip() or case.task_id in seen:
                raise ValueError(f"Riga {line_number}: task_id assente o duplicato.")
            if not question:
                raise ValueError(f"Riga {line_number}: manca la colonna question o la query è vuota.")
            if case.task_type not in allowed_types or not case.expected_label.strip():
                raise ValueError(f"Riga {line_number}: tipo o label attesa mancanti/non supportati.")
            if case.task_type == "counterfactual":
                if case.expected_lower is None or case.expected_upper is None or case.expected_lower > case.expected_upper:
                    raise ValueError(f"Riga {line_number}: limiti controfattuali di riferimento non validi.")
            elif case.expected_probability is None:
                raise ValueError(f"Riga {line_number}: expected_probability mancante.")
            seen.add(case.task_id)
            cases.append((case, question))
    if not cases:
        raise ValueError("Il file dei casi non contiene righe.")
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Esegue e valuta casi MUDILAB con un modello Ollama locale."
    )
    parser.add_argument("--ground-truth", required=True, type=Path, help="CSV con question e riferimenti attesi")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH_PATH)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA_PATH)
    parser.add_argument("--runs", required=True, type=Path, help="JSONL delle risposte e delle chiamate ai tool")
    parser.add_argument("--evaluated", required=True, type=Path, help="JSONL dei punteggi per caso")
    parser.add_argument("--summary", required=True, type=Path, help="Riepilogo JSON")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    cases = _read_cases(args.ground_truth)
    client = OllamaChatClient(args.base_url, args.timeout)
    runner = MudilabLocalRunner(client, args.model, args.graph, args.data)
    runs = []
    evaluations = []
    for case, question in cases:
        record = runner.run_question(case.task_id, question)
        runs.append(record)
        result = evaluate_case(
            case,
            label=record["label"],
            translation=record["translation"],
            output=record["output"],
            tool_calls=record["tool_calls"],
        )
        evaluations.append(result.to_dict())

    write_jsonl(runs, args.runs)
    write_jsonl(evaluations, args.evaluated)
    summary = summarize_records(evaluations)
    summary.update({
        "ground_truth": str(args.ground_truth),
        "runs": str(args.runs),
        "model": args.model,
        "dataset_audit": runner.dataset_audit,
    })
    args.summary.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())