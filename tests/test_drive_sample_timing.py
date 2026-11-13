"""Exact 1 ns drive samples with 4 ns instruction timing; actual Carlo source data."""
from pathlib import Path
import re
import shutil

import numpy as np
import pytest
from qibo import Circuit, gates

from qblox_backend import QbloxBackend
from qblox_backend.configuration.garnet import _ns
from qblox_compiler.q1 import drag

ROOT = Path(__file__).resolve().parents[1]


def test_drive_sample_resolution_does_not_relax_readout_timing():
    assert _ns(66e-9, "drive", on_grid=False) == 66
    assert _ns(99e-9, "drive", on_grid=False) == 99
    with pytest.raises(ValueError, match="4 ns"):
        _ns(66e-9, "readout delay")
    with pytest.raises(ValueError, match="whole number of ns"):
        _ns(66.5e-9, "drive", on_grid=False)


@pytest.mark.parametrize("gate", [None, gates.X, gates.H, "reset"])
def test_carlo_13nov_samples_and_instruction_spacing(tmp_path, gate):
    source = ROOT / "configs/garnet/dut_config_garnet_13Nov.yaml"
    if not source.exists():
        pytest.skip("Requires Carlo's supplied 13 November calibration")
    shutil.copy2(source, tmp_path / "dut_config_garnet.yaml")
    shutil.copy2(ROOT / "configs/garnet/hw_config_garnet.json", tmp_path / "hw_config_garnet.json")
    backend = QbloxBackend(configuration_path=tmp_path, physical_qubits=("q2",), target="cluster")
    circuit = Circuit(1)
    if gate == "reset":
        circuit.add(gates.H(0))
        for register in ("before_reset", "before_reset2"):
            bit = circuit.add(gates.M(0, collapse=True, register_name=register))
            circuit.add(gates.IfElse(bit.is_one(), then_do=gates.X(0)))
    elif gate is not None:
        circuit.add(gate(0))
    circuit.add(gates.M(0, register_name="measurement"))
    prepared = backend.prepare_circuit(circuit, nshots=8)
    drive = backend.configuration.qubits["q2"].drive
    assert drive.duration == 66
    if gate is not None:
        seq = next(s for s in prepared.compiled.sequencers if s.resource[0] == "drive")
        wave = np.array(seq.waveforms['w0_I']['data']) + 1j * np.array(seq.waveforms['w1_Q']['data'])
        op = next(op for op in prepared.schedule.ops if op.resource[0] == "drive")
        expected = drive.pi_amplitude * op.op.theta / np.pi * np.exp(1j*op.op.phi) * drag(66, drive.rel_sigma, drive.drag_beta, drive.waveform)
        np.testing.assert_array_equal(wave, expected)
        assert len(wave) == 66 and op.duration == 68
        assert prepared.schedule.events[0].start == 68
        assert re.search(r"play\s+0,\s*1,\s*68", seq.program)
        if gate == "reset":
            assert len(prepared.schedule.blocks) == 2
            assert all(block.duration == 68 for block in prepared.schedule.blocks)
    else:
        assert not any(s.resource[0] == "drive" for s in prepared.compiled.sequencers)
