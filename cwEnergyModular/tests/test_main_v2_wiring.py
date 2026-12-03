"""Tests for the --v2-slice production wiring in main.py (Fase B.2).

Verifies that ``--v2-slice`` delegates the remaining arguments to the v2 CLI,
without hardware (the v2 CLI entry point is mocked).
"""
import unittest
from unittest.mock import patch

import main as legacy_main


class V2SliceWiringTests(unittest.TestCase):
    def test_v2_slice_delegates_remaining_args(self):
        with patch("cwEnergyModular.architecture_v2.cli.main", return_value=0) as mock_v2:
            code = legacy_main.main(["--v2-slice", "--model", "m", "--prompt", "p"])
        self.assertEqual(code, 0)
        mock_v2.assert_called_once_with(["--model", "m", "--prompt", "p"])

    def test_v2_slice_with_no_args_delegates_empty(self):
        with patch("cwEnergyModular.architecture_v2.cli.main", return_value=2) as mock_v2:
            code = legacy_main.main(["--v2-slice"])
        self.assertEqual(code, 2)
        mock_v2.assert_called_once_with([])

    def test_without_v2_slice_legacy_path_unchanged(self):
        # --selftest does not touch the v2 path; it must still run legacy logic.
        with patch("cwEnergyModular.architecture_v2.cli.main") as mock_v2:
            with patch.object(legacy_main, "_selftest", return_value=0):
                code = legacy_main.main(["--selftest"])
        self.assertEqual(code, 0)
        mock_v2.assert_not_called()


if __name__ == "__main__":
    unittest.main()