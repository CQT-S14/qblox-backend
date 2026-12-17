"""User-facing sinq9 example circuits and placements."""

import importlib.util
from pathlib import Path

import pytest
from circuits import CASES

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", CASES)
def test_example_circuit_matches_regression_fixture(name):
    path = ROOT / "examples" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"sinq9_example_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert getattr(module, name)().to_qasm3() == CASES[name].builder().to_qasm3()
    if name == "repetition_code":
        with pytest.raises(RuntimeError, match="five-qubit chain"):
            module.main()
    else:
        source = path.read_text()
        assert 'configs" / "qibolab' in source
        assert all(f'"{qubit}"' in source for qubit in CASES[name].physical_qubits)
        assert 'calibrate_readout(backend)' in source
