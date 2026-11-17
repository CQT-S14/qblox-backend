"""Use the supplied pi/2 amplitude in emitted pulses, without altering pi pulses."""
import math
from copy import deepcopy

import numpy as np
import pytest
import yaml
from qibo import Circuit, gates

from fixtures import PLATFORM, backend
from qblox_backend.configuration.garnet import _DataLoader, _convert
from qblox_compiler.q1 import drag


def source_values():
    with (PLATFORM / 'dut_config_garnet.yaml').open() as handle:
        return yaml.load(handle, Loader=_DataLoader)


def waveform_amplitude(prepared, drive):
    seq = next(s for s in prepared.compiled.sequencers if s.resource[0] == 'drive')
    wave = np.asarray(seq.waveforms['w0_I']['data']) + 1j*np.asarray(seq.waveforms['w1_Q']['data'])
    envelope = drag(drive.duration, drive.rel_sigma, drive.drag_beta, drive.waveform)
    assert len(wave) == drive.duration
    return np.linalg.norm(wave) / np.linalg.norm(envelope)


@pytest.mark.parametrize('kind', ['H', 'SX', 'RX+', 'RX-', 'RY+', 'RY-'])
def test_half_turn_gates_use_separate_calibration(kind):
    b = backend()
    expected = float(source_values()['elements']['q2']['pi_half']['amp90'])
    assert b.configuration.qubits['q2'].drive.pi_half_amplitude == expected
    circuit = Circuit(1)
    gate = {
        'H': lambda: gates.H(0), 'SX': lambda: gates.SX(0),
        'RX+': lambda: gates.RX(0, theta=math.pi/2),
        'RX-': lambda: gates.RX(0, theta=-math.pi/2),
        'RY+': lambda: gates.RY(0, theta=math.pi/2),
        'RY-': lambda: gates.RY(0, theta=-math.pi/2),
    }[kind]()
    circuit.add(gate)
    circuit.add(gates.M(0))
    prepared = b.prepare_circuit(circuit, preflight=False)
    assert waveform_amplitude(prepared, b.configuration.qubits['q2'].drive) == pytest.approx(abs(expected), abs=1e-14)


@pytest.mark.parametrize('angle', [math.pi, math.pi/3])
def test_other_rotation_amplitudes_unchanged(angle):
    b = backend()
    circuit = Circuit(1)
    circuit.add(gates.RX(0, theta=angle))
    circuit.add(gates.M(0))
    prepared = b.prepare_circuit(circuit, preflight=False)
    drive = b.configuration.qubits['q2'].drive
    assert waveform_amplitude(prepared, drive) == pytest.approx(abs(drive.pi_amplitude*angle/math.pi), abs=1e-14)


def test_missing_half_calibration_keeps_legacy_scaling():
    b = backend()
    values = b.configuration.model_dump()
    values['qubits']['q2']['drive'].pop('pi_half_amplitude')
    b.configuration = type(b.configuration).model_validate(values)
    b._runner.config = b.configuration
    circuit = Circuit(1)
    circuit.add(gates.H(0)); circuit.add(gates.M(0))
    prepared = b.prepare_circuit(circuit, preflight=False)
    drive = b.configuration.qubits['q2'].drive
    assert drive.pi_half_amplitude is None
    assert waveform_amplitude(prepared, drive) == pytest.approx(abs(drive.pi_amplitude/2), abs=1e-14)


def test_invalid_supplied_half_amplitude_is_not_silently_ignored():
    import json
    values = deepcopy(source_values())
    values['elements']['q2']['pi_half']['amp90'] = float('nan')
    hardware = json.loads((PLATFORM/'hw_config_garnet.json').read_text())
    with pytest.raises(ValueError, match='q2.pi_half.amp90'):
        _convert(PLATFORM, values, hardware)


def test_fast_reset_waveforms_keep_calibrated_half_and_full_pulses():
    b = backend(target='cluster')
    circuit = Circuit(1)
    circuit.add(gates.H(0))
    for name in ('before_reset', 'before_reset2'):
        bit = circuit.add(gates.M(0, collapse=True, register_name=name))
        circuit.add(gates.IfElse(bit.is_one(), then_do=gates.X(0)))
    circuit.add(gates.M(0, register_name='after_reset'))
    prepared = b.prepare_circuit(circuit, nshots=10)
    seq = next(s for s in prepared.compiled.sequencers if s.resource[0]=='drive')
    drive = b.configuration.qubits['q2'].drive
    envelope_norm = np.linalg.norm(drag(drive.duration, drive.rel_sigma, drive.drag_beta, drive.waveform))
    amplitudes = [np.linalg.norm(np.asarray(seq.waveforms[f'w{i}_I']['data']) + 1j*np.asarray(seq.waveforms[f'w{i+1}_Q']['data'])) / envelope_norm for i in (0, 2)]
    np.testing.assert_allclose(amplitudes, [abs(drive.pi_half_amplitude), abs(drive.pi_amplitude)], rtol=0, atol=1e-14)
    assert len(prepared.schedule.blocks)==2
