"""Caricamento dei dati e inferenza controfattuale senza dipendenze dell'agente."""

import ast
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd
import pyagrum as gum

if __package__:
    from .funtions import cobound
else:
    from funtions import cobound


DEFAULT_DATA_PATH = Path(__file__).with_name("dati.csv")
DEFAULT_GRAPH_PATH = Path(__file__).with_name("insurance_grafo.bif")


def parse_feature_spec(features: str | Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Interpreta in sicurezza il dizionario ``input``/``output`` del tool."""
    if isinstance(features, str):
        try:
            features = ast.literal_eval(features)
        except (SyntaxError, ValueError) as exc:
            raise ValueError("features deve contenere un dizionario letterale valido.") from exc

    if not isinstance(features, Mapping):
        raise TypeError("features deve essere una stringa-dizionario o una mappatura.")

    input_ = features.get("input")
    output = features.get("output")
    if not isinstance(input_, Mapping) or not isinstance(output, Mapping):
        raise ValueError("features deve contenere le mappature 'input' e 'output'.")
    if len(output) != 1:
        raise ValueError("Il dizionario 'output' deve contenere esattamente una variabile.")

    return {"input": dict(input_), "output": dict(output)}


def load_dataset(path: str | Path | None = None) -> pd.DataFrame:
    """Legge il CSV senza confondere lo stato ``None`` con un valore mancante."""
    data_path = Path(path) if path is not None else DEFAULT_DATA_PATH
    if not data_path.is_file():
        raise FileNotFoundError(f"Dataset MUDILAB non trovato: {data_path}")
    return pd.read_csv(data_path, keep_default_na=False, na_values=["?", ""])


def counterfactual_inference(
    features: str | Mapping[str, Any],
    graph_path: str | Path | None = None,
    data_path: str | Path | None = None,
) -> str:
    """Esegue ``cobound`` per una sola variabile d'intervento dichiarata."""
    specification = parse_feature_spec(features)
    input_ = specification["input"]
    output = specification["output"]
    if len(input_) != 1:
        raise ValueError("Il controfattuale richiede esattamente una variabile d'intervento.")

    x, x_value = next(iter(input_.items()))
    y, y_value = next(iter(output.items()))
    if x == y:
        raise ValueError("La variabile di intervento e quella di esito devono essere distinte.")

    resolved_graph_path = Path(graph_path) if graph_path is not None else DEFAULT_GRAPH_PATH
    if not resolved_graph_path.is_file():
        raise FileNotFoundError(f"Grafo causale non trovato: {resolved_graph_path}")

    graph = gum.loadBN(str(resolved_graph_path))
    data = load_dataset(data_path)
    return cobound(y, y_value, x, x_value, data, graph)