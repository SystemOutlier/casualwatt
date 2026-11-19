"""Test del valutatore numerico: precisione Decimal, tolleranze e dimensioni.

Questi test verificano che robust_evaluator.py usi il modulo condiviso
numeric_answers.py senza introdurre parsing ibrido, che il confronto
numerico non perda precisione convertendo Decimal a float, e che la
compatibilità dimensionale sia stretta.
"""
import pytest

from robust_evaluator import evaluate, validate_contract


class TestDecimalPrecision:
    """Precisione e confronto senza conversione float."""

    def test_large_integers_distinct_with_zero_tolerance(self):
        """9007199254740992 e 9007199254740993 sono diversi con tolleranze nulle.

        Questi due numeri sono consecutivi oltre il limite float (2^53).
        Se il confronto passasse per float, diventerebbero uguali.
        """
        result = evaluate(
            "9007199254740993",
            {
                "answer_type": "number",
                "accepted_answers": ["9007199254740992"],
                "absolute_tolerance": 0,
                "relative_tolerance": 0,
            },
        )
        assert result.verdict == "incorrect"
        assert result.answer_type == "number"

    def test_large_integers_equal_with_zero_tolerance(self):
        """Stesso numero grande è corretto con tolleranze nulle."""
        result = evaluate(
            "9007199254740992",
            {
                "answer_type": "number",
                "accepted_answers": ["9007199254740992"],
                "absolute_tolerance": 0,
                "relative_tolerance": 0,
            },
        )
        assert result.verdict == "correct"

    def test_close_decimals_distinct_with_zero_tolerance(self):
        """Decimali molto vicini ma distinti sono diversi con tolleranze nulle."""
        result = evaluate(
            "0.10000000000000001",
            {
                "answer_type": "number",
                "accepted_answers": ["0.1"],
                "absolute_tolerance": 0,
                "relative_tolerance": 0,
            },
        )
        assert result.verdict == "incorrect"

    def test_unit_conversion_exact_with_zero_tolerance(self):
        """3000 mJ = 3 J esatto con tolleranze nulle."""
        result = evaluate(
            "3000 mJ",
            {
                "answer_type": "number",
                "accepted_answers": ["3 J"],
                "absolute_tolerance": 0,
                "relative_tolerance": 0,
            },
        )
        assert result.verdict == "correct"

    def test_absolute_tolerance_boundary_exact(self):
        """Esattamente sulla soglia assoluta: dentro."""
        result = evaluate(
            "0.213",
            {
                "answer_type": "number",
                "accepted_answers": ["0.212"],
                "absolute_tolerance": 0.001,
                "relative_tolerance": 0,
            },
        )
        assert result.verdict == "correct"

    def test_absolute_tolerance_boundary_outside(self):
        """Appena fuori dalla soglia assoluta: fuori."""
        result = evaluate(
            "0.2130001",
            {
                "answer_type": "number",
                "accepted_answers": ["0.212"],
                "absolute_tolerance": 0.001,
                "relative_tolerance": 0,
            },
        )
        assert result.verdict == "incorrect"

    def test_relative_tolerance_boundary_exact(self):
        """Esattamente sulla soglia relativa: dentro."""
        # 1.000001 vs 1.0 con relativa 1e-6: distanza 1e-6, scala 1.0
        result = evaluate(
            "1.000001",
            {
                "answer_type": "number",
                "accepted_answers": ["1"],
                "absolute_tolerance": 0,
                "relative_tolerance": 0.000001,
            },
        )
        assert result.verdict == "correct"

    def test_relative_tolerance_boundary_outside(self):
        """Appena fuori dalla soglia relativa: fuori."""
        result = evaluate(
            "1.0000011",
            {
                "answer_type": "number",
                "accepted_answers": ["1"],
                "absolute_tolerance": 0,
                "relative_tolerance": 0.000001,
            },
        )
        assert result.verdict == "incorrect"


class TestToleranceValidation:
    """Tolleranze patologiche e valori non finiti."""

    def test_negative_absolute_tolerance_is_invalid(self):
        """Tolleranza assoluta negativa: contratto invalido."""
        result = evaluate(
            "21",
            {
                "answer_type": "number",
                "accepted_answers": ["21"],
                "absolute_tolerance": -1,
            },
        )
        assert result.verdict == "indeterminate"
        assert result.method == "invalid_reference_contract"

    def test_negative_relative_tolerance_is_invalid(self):
        """Tolleranza relativa negativa: contratto invalido."""
        result = evaluate(
            "21",
            {
                "answer_type": "number",
                "accepted_answers": ["21"],
                "relative_tolerance": -0.5,
            },
        )
        assert result.verdict == "indeterminate"
        assert result.method == "invalid_reference_contract"

    def test_nan_tolerance_is_invalid(self):
        """Tolleranza NaN: contratto invalido."""
        result = evaluate(
            "21",
            {
                "answer_type": "number",
                "accepted_answers": ["21"],
                "absolute_tolerance": float("nan"),
            },
        )
        assert result.verdict == "indeterminate"
        assert result.method == "invalid_reference_contract"

    def test_infinity_tolerance_is_invalid(self):
        """Tolleranza infinita: contratto invalido."""
        result = evaluate(
            "21",
            {
                "answer_type": "number",
                "accepted_answers": ["21"],
                "absolute_tolerance": float("inf"),
            },
        )
        assert result.verdict == "indeterminate"
        assert result.method == "invalid_reference_contract"

    def test_string_tolerance_is_invalid(self):
        """Tolleranza stringa non numerica: contratto invalido."""
        result = evaluate(
            "21",
            {
                "answer_type": "number",
                "accepted_answers": ["21"],
                "absolute_tolerance": "non_numerico",
            },
        )
        assert result.verdict == "indeterminate"
        assert result.method == "invalid_reference_contract"

    def test_zero_tolerance_is_valid(self):
        """Tolleranze nulle sono valide: confronto esatto."""
        result = evaluate(
            "21",
            {
                "answer_type": "number",
                "accepted_answers": ["21"],
                "absolute_tolerance": 0,
                "relative_tolerance": 0,
            },
        )
        assert result.verdict == "correct"

    def test_integer_tolerance_is_exact(self):
        """Tolleranza intera è trattata come Decimal esatto."""
        result = evaluate(
            "22",
            {
                "answer_type": "number",
                "accepted_answers": ["21"],
                "absolute_tolerance": 1,
                "relative_tolerance": 0,
            },
        )
        assert result.verdict == "correct"

    def test_string_tolerance_is_exact(self):
        """Tolleranza stringa numerica è trattata come Decimal esatto."""
        result = evaluate(
            "22",
            {
                "answer_type": "number",
                "accepted_answers": ["21"],
                "absolute_tolerance": "1",
                "relative_tolerance": "0",
            },
        )
        assert result.verdict == "correct"


class TestStrictDimensionalCompatibility:
    """Compatibilità dimensionale stretta: dimensione assente non è wildcard."""

    @pytest.mark.parametrize("answer,reference", [
        ("3", "3 J"),
        ("3 J", "3"),
        ("0.5 J", "50%"),
    ])
    def test_dimension_mismatch_is_incorrect(self, answer, reference):
        """Dimensione diversa o assente non è corretta."""
        result = evaluate(
            answer,
            {"answer_type": "number", "accepted_answers": [reference]},
        )
        assert result.verdict == "incorrect"

    @pytest.mark.parametrize("answer,reference", [
        ("50%", "0.5"),
        ("0.5", "50%"),
        ("3000 mJ", "3 J"),
    ])
    def test_same_dimension_is_correct(self, answer, reference):
        """Stessa dimensione (inclusa adimensionale) è corretta."""
        result = evaluate(
            answer,
            {"answer_type": "number", "accepted_answers": [reference]},
        )
        assert result.verdict == "correct"

    @pytest.mark.parametrize("answer,reference", [
        ("3 W", "3 J"),
        ("3 s", "3 J"),
        ("3 mJ", "3 J"),
    ])
    def test_different_physical_dimension_is_incorrect(self, answer, reference):
        """Dimensioni fisiche diverse sono scorrette anche con stesso valore."""
        result = evaluate(
            answer,
            {"answer_type": "number", "accepted_answers": [reference]},
        )
        assert result.verdict == "incorrect"


class TestContractInference:
    """Inferenza del tipo di contratto."""

    def test_validate_contract_infers_number_for_plain_integer(self):
        """validate_contract riconosce '42' come number, non free_text."""
        errors = validate_contract({"accepted_answers": ["42"]})
        assert not errors, f"Contratto valido ha errori: {errors}"

    def test_validate_contract_infers_number_for_unit(self):
        """validate_contract riconosce '3 J' come number."""
        errors = validate_contract({"accepted_answers": ["3 J"]})
        assert not errors, f"Contratto valido ha errori: {errors}"

    def test_validate_contract_rejects_nan_reference(self):
        """Riferimento NaN è rifiutato come numero non finito."""
        errors = validate_contract({
            "answer_type": "number",
            "accepted_answers": ["NaN"],
        })
        assert any("finite" in err.lower() for err in errors)

    def test_evaluate_auto_infers_number_for_42(self):
        """evaluate con auto inferisce number per '42'."""
        result = evaluate("42", {"accepted_answers": ["42"]})
        assert result.answer_type == "number"
        assert result.verdict == "correct"
