"""Nucleo inferenziale testabile dei materiali MUDILAB del docente."""

from .inference import counterfactual_inference, load_dataset, parse_feature_spec

__all__ = ["counterfactual_inference", "load_dataset", "parse_feature_spec"]