"""Hardware and schedule emulation share configuration, placement and compilation."""
from dataclasses import asdict
from unittest.mock import patch
import pytest
from fixtures import backend
from circuits import CASES


@pytest.mark.parametrize("name", CASES)
def test_same_compilation_or_same_missing_gate_in_both_modes(name):
    case = CASES[name]
    emulator = backend(case.physical_qubits, target="emulator", seed=42)
    hardware = backend(case.physical_qubits, target="cluster")
    assert emulator.configuration == hardware.configuration
    try:
        e = emulator.prepare_circuit(case.builder(), nshots=100, preflight=False)
    except ValueError as error:
        if "No CZ calibrated" not in str(error):
            raise
        with pytest.raises(ValueError, match="No CZ calibrated"):
            hardware.prepare_circuit(case.builder(), nshots=100, preflight=False)
        return
    h = hardware.prepare_circuit(case.builder(), nshots=100, preflight=False)
    assert e.qasm3 == h.qasm3
    assert asdict(e.compiled) == asdict(h.compiled)


def test_hardware_failure_never_falls_back_to_emulation():
    instance = backend(("q2",), target="cluster", cluster=object())
    instance.mark_readout_verified("q2")
    with patch.object(instance._runner, "execute", side_effect=ConnectionError("unavailable")), \
         patch("qblox_backend.emulator.simulate", side_effect=AssertionError("fallback")) as emulate:
        with pytest.raises(ConnectionError, match="unavailable"):
            instance.execute_circuit(CASES["fast_reset"].builder(), nshots=10)
    emulate.assert_not_called()
