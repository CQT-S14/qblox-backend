"""Offline acceptance against the pinned sinq9 source and exact Qblox notebooks."""

import json
import math
from pathlib import Path
from unittest.mock import patch

import pytest
from qibo import Circuit, gates

from qblox_backend import QbloxBackend
from qblox_backend.calibration.readout import reference_circuit
from qblox_backend.calibration.readout import calibrate_readout
from qblox_backend.configuration import load_platform
from qblox_compiler.schedule import DrivePulse, FluxPulse


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/qibolab"
NOTEBOOKS = ROOT.parent / "CQT-conditional-operations/notebooks/qblox-backend_path"


def notebook_circuit(filename, label):
    book = json.loads((NOTEBOOKS / filename).read_text())
    for cell in book["cells"]:
        source = "".join(cell["source"])
        if source.startswith(f"%%circuit_code {label}\n"):
            namespace = {}
            code = "\n".join(source.splitlines()[1:])
            code = code.replace("c.draw()", "pass")
            for name in ("c_tgate", "c_quantum", "c_repetition", "c_surface"):
                code = code.replace(f"{name}.draw()", "pass")
            exec(code, namespace)
            return next(value for value in namespace.values() if isinstance(value, Circuit))
    raise AssertionError(f"Notebook circuit {label} not found")


def test_source_mapping_and_enabled_pairs():
    source = json.loads((CONFIG / "source/parameters.json").read_text())
    platform = load_platform(CONFIG)
    assert set(platform.qubits) == {"q1", "q2", "q3", "q4", "q5", "q6", "q7", "q9"}
    assert source["native_gates"]["single_qubit"]["q10"]["RX90"] is None
    for name in platform.qubits:
        assert platform.qubits[name].readout.time_of_flight == max(
            int(source["configs"][f"{name}/acquisition"]["delay"]), 4)
    assert {frozenset(cz.qubits) for cz in platform.cz} == {
        frozenset(pair) for pair in (("q3", "q4"), ("q4", "q5"),
                                     ("q5", "q6"), ("q6", "q7"), ("q4", "q9"))}
    for cz in platform.cz:
        pair = "-".join(cz.qubits)
        events = source["native_gates"]["two_qubit"][pair]["CZ"]
        for component in cz.components:
            raw = [e for channel, e in events if channel == component.flux_line + "/flux"]
            assert [e["kind"] for e in raw] == ["delay", "pulse", "delay"]
            assert [component.leading_idle, component.pulse_duration, component.trailing_idle] == [
                int(e["duration"]) for e in raw]
            assert component.amplitude == pytest.approx(raw[1]["amplitude"])
        for qubit, phase in cz.phase_corrections.items():
            assert phase == next(e["phase"] for channel, e in events
                                 if channel == qubit + "/drive" and e["kind"] == "virtualz")


def test_sinq9_runtime_qrc_drive_timing_and_q4_flux_operating_point():
    """Match the settings that restored 0/1/2-X contrast on reserved hardware."""
    platform = load_platform(CONFIG)
    q4_flux = platform.qubits["q4"].flux
    q6_flux = platform.qubits["q6"].flux
    assert platform.modules[q4_flux.slot].offsets[q4_flux.port] == pytest.approx(0.15)
    source = json.loads((CONFIG / "source/parameters.json").read_text())
    assert platform.modules[q6_flux.slot].offsets[q6_flux.port] == pytest.approx(
        source["configs"]["q6/flux"]["offset"] * 2.5)
    assert all(not module.delay_compensation_ports
               for module in platform.modules.values() if module.kind == "qrc")
    assert platform.modules[q4_flux.slot].output_filters[q4_flux.port]
    for name in ("q2", "q3", "q4"):
        backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=(name,))
        circuit = Circuit(1)
        circuit.add(gates.X(0))
        circuit.add(gates.M(0))
        compiled = backend.prepare_circuit(circuit, nshots=10).compiled
        assert all(not any(key.endswith("_fir_config") or "_exp" in key and key.endswith("_config")
                           for key in settings)
                   for slot, settings in compiled.modules.items()
                   if platform.modules[slot].kind == "qrc")


@pytest.mark.parametrize("filename,label,placement,events", [
    ("Qblox-backend_FastReset.ipynb", "fast_reset_circuit_source", ("q2",), 3),
    ("Qblox-backend_Conditional_Ops.ipynb", "t_gate_circuit_source", ("q3", "q4", "q9"), 3),
    ("Qblox-backend_Conditional_Ops.ipynb", "quantum_circuit_source", ("q3", "q4", "q9"), 3),
    ("Qblox-backend_Conditional_Ops.ipynb", "repetition_circuit_source", ("q3", "q4", "q5", "q6", "q7"), 5),
])
def test_exact_notebook_circuit_dummy_assembles(filename, label, placement, events):
    if not NOTEBOOKS.is_dir():
        pytest.skip("Sibling conditional-operations checkout is unavailable")
    backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=placement)
    prepared = backend.prepare_circuit(notebook_circuit(filename, label), nshots=100)
    assert prepared.preflight is not None
    assert len(prepared.schedule.events) == events
    assert len(prepared.preflight.acquisitions) == events
    assert all("OKAY" in value for value in prepared.preflight.statuses.values())


def test_dual_flux_waveforms_match_source():
    pairs = (("q3", "q4"), ("q4", "q5"), ("q5", "q6"), ("q6", "q7"), ("q4", "q9"))
    for pair in pairs:
        backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=pair)
        circuit = Circuit(2)
        circuit.add(gates.CZ(0, 1))
        circuit.add(gates.M(0, 1))
        prepared = backend.prepare_circuit(circuit, nshots=10)
        cz = backend.configuration.cz_for(*pair)
        for component in cz.components:
            sequencer = next(s for s in prepared.compiled.sequencers
                             if s.resource[:2] == ("flux", component.flux_line))
            expected = [0.0] * component.leading_idle + [component.amplitude] * component.pulse_duration + [0.0] * component.trailing_idle
            assert any(waveform["data"] == pytest.approx(expected)
                       for waveform in sequencer.waveforms.values())


def test_qrc_qcm_output_alignment_for_sinq9_cz_only():
    """A CZ must wait for QCM flux latency; q2-only readout needs no shift."""
    backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=("q3", "q4"))
    assert backend.configuration.timing.qrc_qcm_output_alignment == 280
    circuit = Circuit(2)
    circuit.add(gates.H(1))
    circuit.add(gates.CZ(0, 1))
    circuit.add(gates.H(1))
    circuit.add(gates.M(0, 1))
    prepared = backend.prepare_circuit(circuit, nshots=10)
    assert prepared.preflight is not None
    for seq in prepared.compiled.sequencers:
        if seq.resource[0] == "flux":
            assert "wait 280" in seq.program
            assert "match aligned QRC shot period" in seq.program
        else:
            assert "wait 280" in seq.program
            assert "align QRC output with QCM flux" in seq.program
    single = QbloxBackend(configuration_path=CONFIG, physical_qubits=("q2",))
    reference = single.prepare_circuit(reference_circuit(1, 0), nshots=10)
    assert all("align QRC output with QCM flux" not in seq.program
               for seq in reference.compiled.sequencers)


def test_conditional_cz_waits_for_feedback_at_flux_sequencers():
    backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=("q3", "q4", "q9"))
    circuit = Circuit(3)
    circuit.add(gates.H(2))
    feedback = circuit.add(gates.M(2, collapse=True, register_name="feedback"))
    circuit.add(gates.IfElse(feedback.is_one(), then_do=gates.CZ(0, 1)))
    circuit.add(gates.M(0, 1))
    prepared = backend.prepare_circuit(circuit, nshots=10)
    assert prepared.preflight is not None
    assert len(prepared.schedule.blocks) == 1
    block = prepared.schedule.blocks[0]
    assert sum(isinstance(op.op, FluxPulse) for op in block.ops) == 2
    assert block.start >= prepared.schedule.events[0].ready + 280


@pytest.mark.parametrize("pair", (("q3", "q4"), ("q4", "q5"),
                                   ("q5", "q6"), ("q6", "q7")))
def test_cz_virtual_z_advances_post_gate_drive_phase_like_qibolab(pair):
    backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=pair)
    circuit = Circuit(2)
    circuit.add(gates.CZ(0, 1))
    circuit.add(gates.X(0))
    circuit.add(gates.X(1))
    circuit.add(gates.M(0, 1))
    prepared = backend.prepare_circuit(circuit, nshots=10)
    phases = {op.resource[1]: op.op.phi for op in prepared.schedule.ops
              if isinstance(op.op, DrivePulse)}
    correction = backend.configuration.cz_for(*pair).phase_corrections
    for qubit in pair:
        assert math.cos(phases[qubit]) == pytest.approx(math.cos(correction[qubit]))
        assert math.sin(phases[qubit]) == pytest.approx(math.sin(correction[qubit]))


@pytest.mark.parametrize("placement", (("q3", "q4", "q9"), ("q3", "q4", "q5", "q6", "q7")))
def test_reference_circuits_dummy_assemble_and_verification_is_required(placement):
    backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=placement, target="cluster")
    for logical in range(len(placement)):
        for excited in (False, True):
            prepared = backend.prepare_circuit(reference_circuit(len(placement), logical, excited), nshots=100)
            assert len(prepared.preflight.acquisitions) == 1
    circuit = Circuit(len(placement))
    circuit.add(gates.M(*range(len(placement))))
    with pytest.raises(RuntimeError, match="Fresh SSRO verification"):
        backend.execute_circuit(circuit, nshots=10)


def test_fresh_ssro_runs_independently_for_each_placed_qubit():
    backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=("q3", "q4", "q9"), target="cluster")
    observed = []

    def capture(circuit, name, *, backend, shots, logical_qubit):
        measured = [gate.target_qubits for gate in circuit.queue if isinstance(gate, gates.M)]
        assert circuit.nqubits == 3 and measured == [(logical_qubit,)]
        observed.append((name, logical_qubit, shots))
        return {"acquisitions": {"e0": {"bins": {"integration": {
            "path0": [0.0] * shots, "path1": [0.0] * shots},
            "threshold": [0] * shots}}}}

    fit = {"rotation_degrees": 13.0, "integrated_threshold": 2.0}
    with patch("qblox_backend.calibration.readout.run", side_effect=capture), \
         patch("qblox_backend.calibration.readout.fit_discriminator", return_value=fit), \
         patch("qblox_backend.calibration.readout.assess_verification", return_value={"passed": True, "preparation_warning": False}):
        reports = calibrate_readout(backend, reference_shots=100, verification_shots=50)
    assert set(reports) == {"q3", "q4", "q9"}
    assert backend._verified_readout == set(reports)
    assert len(observed) == 12
    assert [logical for _, logical, _ in observed] == [0] * 4 + [1] * 4 + [2] * 4
    assert [shots for _, _, shots in observed] == [100, 100, 50, 50] * 3


@pytest.mark.parametrize("filename,label,placement", [
    ("Qblox-backend_SurfaceCode_Prototype.ipynb", "surface_circuit_source", ("q1", "q2", "q3", "q4", "q5", "q6", "q9")),
])
def test_unavailable_cz_graph_stops_before_execution(filename, label, placement):
    if not NOTEBOOKS.is_dir():
        pytest.skip("Sibling conditional-operations checkout is unavailable")
    backend = QbloxBackend(configuration_path=CONFIG, physical_qubits=placement)
    with pytest.raises(ValueError, match="No CZ calibrated"):
        backend.prepare_circuit(notebook_circuit(filename, label), nshots=10)


def test_only_sinq9_runtime_can_be_submitted_from_qblox_notebooks():
    if not NOTEBOOKS.is_dir():
        pytest.skip("Sibling conditional-operations checkout is unavailable")
    for filename in ("Qblox-backend_FastReset.ipynb", "Qblox-backend_Conditional_Ops.ipynb",
                     "Qblox-backend_SurfaceCode_Prototype.ipynb"):
        book = json.loads((NOTEBOOKS / filename).read_text())
        sources = ["".join(cell["source"]) for cell in book["cells"]]
        transport = next(source for source in sources if source.startswith("# SSH / Slurm transport."))
        if filename == "Qblox-backend_Conditional_Ops.ipynb":
            assert 'SINQ9_RUNNABLE_EXPERIMENTS = frozenset(("t-gate-teleportation", "quantum-teleportation", "repetition"))' in transport
            assert 'if log_name not in SINQ9_RUNNABLE_EXPERIMENTS:' in transport
            for label in ("t_gate_execution_source", "quantum_execution_source",
                          "repetition_execution_source"):
                execution = next(source for source in sources if source.startswith(f"%%server_code {label}"))
                assert 'with stable_readout_session(backend):' in execution
                assert 'SINQ9_NOTEBOOK_SSRO_RECHECK=' in execution
        else:
            expected = 'True' if filename == "Qblox-backend_FastReset.ipynb" else 'False'
            assert f'SINQ9_HARDWARE_VALIDATED = {expected}' in transport
            assert 'if not SINQ9_HARDWARE_VALIDATED:' in transport
        assert 'branch --show-current' in transport
        assert 'branch != "eo-2qgates-paul-calibration"' in transport
        assert 'qblox-backend/.venv_2qgates/bin/python' in transport
        assert all('configs/garnet' not in source for source in sources)
        assert any('configs/qibolab' in source for source in sources)
