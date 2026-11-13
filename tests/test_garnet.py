"""Source ingestion and compilation, without executing Carlo's calibration script."""

import ast
from copy import deepcopy
import importlib.util
import json
import math
import warnings
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import yaml
from qibo import Circuit, gates

from qblox_backend import QbloxBackend
from qblox_backend.configuration import load_platform
from qblox_compiler import q1

from fixtures import PLATFORM as REAL


def write_pair(folder):
    import shutil
    if not (REAL / "dut_config_garnet.yaml").is_file():
        pytest.skip("Carlo configuration required; no placeholder fallback")
    for name in ("dut_config_garnet.yaml", "hw_config_garnet.json"):
        shutil.copy2(REAL / name, folder / name)
    return load_platform(folder)


def reset_circuit():
    c = Circuit(1)
    c.add(gates.H(0))
    for name in ("before_reset", "before_reset2"):
        result = c.add(gates.M(0, collapse=True, register_name=name))
        c.add(gates.IfElse(result.is_one(), then_do=gates.X(0)))
    c.add(gates.M(0, register_name="after_reset"))
    return c


def test_ingestion_converts_units_ports_and_biases(tmp_path):
    write_pair(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    config = load_platform(tmp_path)
    q = config.qubits["q2"]
    assert (q.drive.slot, q.drive.port) == (5, 6)
    assert q.drive.duration == 200
    assert q.drive.drag_beta == pytest.approx(-0.0936718083189766)
    assert q.drive.rel_sigma == 0.125
    assert q.drive.waveform == "carlo_drag"
    assert q.readout.rotation == pytest.approx(math.radians(186.83573849706224))
    assert q.readout.threshold == -0.002971879194073203
    assert q.readout.time_of_flight == 324
    assert config.modules[12].offsets[1] == pytest.approx(0.327)
    assert config.qubits["q1"].flux is None  # no invented qubit-flux wiring
    assert "q2" in config.flux_lines and "c1to2" in config.flux_lines
    assert config.cz == []
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_ambiguous_conflicting_or_incomplete_sources_rejected(tmp_path):
    write_pair(tmp_path)
    path = tmp_path / "hw_config_garnet.json"
    payload = json.loads(path.read_text())
    payload["hardware_description"]["cluster"]["ip"] = "192.0.2.81"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="disagree: address"):
        load_platform(tmp_path)
    path.unlink()
    with pytest.raises(FileNotFoundError, match="hw_config_garnet"):
        load_platform(tmp_path)
    (tmp_path / "platform.json").write_text("{}")
    with pytest.raises(ValueError, match="not both"):
        load_platform(tmp_path)


def test_yaml_does_not_construct_arbitrary_objects(tmp_path):
    write_pair(tmp_path)
    (tmp_path / "dut_config_garnet.yaml").write_text("!UnexpectedTag {}")
    with pytest.raises(ValueError, match="Unsupported configuration YAML tag"):
        load_platform(tmp_path)


def test_generated_settings_keep_documented_threshold_and_all_biases(tmp_path):
    write_pair(tmp_path)
    b = QbloxBackend(configuration_path=tmp_path, physical_qubits=("q2",), target="emulator")
    compiled = b.prepare_circuit(reset_circuit(), nshots=10, preflight=False).compiled
    assert compiled.modules[8]["out0_offset"] == pytest.approx(-0.008477205303094246)
    assert compiled.modules[12]["out0_offset"] == pytest.approx(0.327)
    assert not any(s.slot in (8, 12) for s in compiled.sequencers)
    readout = next(s for s in compiled.sequencers if s.resource[0] == "readout")
    assert readout.settings["thresholded_acq_threshold"] == pytest.approx(-2.971879194073203)
    assert readout.settings["thresholded_acq_rotation"] == pytest.approx(186.83573849706224)
    assert readout.settings["nco_prop_delay_comp"] == 57
    assert readout.settings["nco_prop_delay_comp_en"] is True
    drive = next(s for s in compiled.sequencers if s.resource[0] == "drive")
    assert drive.connection == "out5"


def test_missing_real_calibration_is_not_filled_with_placeholder_gates(tmp_path):
    write_pair(tmp_path)
    if load_platform(tmp_path).cz:
        pytest.skip("Real CZ calibration is now present; target-parity tests exercise it")
    c = Circuit(2)
    c.add(gates.CZ(0, 1))
    c.add(gates.M(0, 1))
    for target in ("emulator", "cluster"):
        b = QbloxBackend(configuration_path=tmp_path, physical_qubits=("q1", "q2"), target=target)
        with pytest.raises(ValueError, match="No CZ calibrated"):
            b.prepare_circuit(c, preflight=False)


@pytest.mark.skipif(not (REAL / "dut_config_garnet.yaml").exists(), reason="Requires supplied lab files")
def test_actual_garnet_sources_and_carlo_waveform():
    config = load_platform(REAL)
    assert set(config.qubits) == {"q1", "q2", "q3", "q4", "q5", "q6", "q7", "q9", "q10"}
    assert len(config.flux_lines) == 21
    assert config.address == "192.168.0.80"
    # Compile ONLY the pure helper function, not the calibration script or its imports.
    reference = Path(__file__).resolve().parents[1] / "EO_tmp_config_sources/carlo_config_files/real_time_qubit_cal_mux.py"
    if not reference.is_file():
        pytest.skip("Optional Carlo waveform reference script is not supplied")
    source = reference.read_text()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        function = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "drag_waveform")
    namespace = {"np": np}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "Carlo's pure waveform helper", "exec"), namespace)
    for q in config.qubits.values():
        d = q.drive
        real, imag = namespace["drag_waveform"](d.duration, d.pi_amplitude, d.drag_beta * 1e-9)
        got = d.pi_amplitude * q1.drag(d.duration, d.rel_sigma, d.drag_beta, d.waveform)
        np.testing.assert_allclose(got, np.array(real) + 1j * np.array(imag), atol=1e-15)


@pytest.mark.skipif(not (REAL / "dut_config_garnet.yaml").exists(), reason="Requires supplied lab files")
def test_real_fast_reset_and_runner_hardware_delegation():
    path = Path(__file__).parents[1] / "examples/fast_reset.py"
    spec = importlib.util.spec_from_file_location("garnet_runner", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # main is guarded; no connection or job submission
    b = QbloxBackend(configuration_path=REAL, physical_qubits=("q2",), target="emulator", seed=42)
    r = b.execute_circuit(module.fast_reset(), nshots=1000)
    assert r.frequencies() == {"0": 1000}
    assert set(r.joint_frequencies()) == {"0 0 0", "1 0 0"}
    assert set(r.prepared.compiled.modules) == {2, 5, 8, 10, 12, 14, 16, 18}
    # Same native upload/retrieval code on vendor dummy instruments; inject bins only.
    from qblox_backend.hardware import HardwareRunner
    from qblox_backend.hardware.dummy import dummy_cluster
    from qblox_instruments.ieee488_2.dummy_transport import DummyBinnedAcquisitionData
    from qblox_backend.results import decode_result
    cluster = dummy_cluster(b.configuration)
    def inject(cluster, compiled):
        for event in compiled.schedule.events:
            slot, index = compiled.readout[event.emitter]
            cluster.set_dummy_binned_acquisition_data(slot, index, f"e{event.id}",
                [DummyBinnedAcquisitionData((0.0, 0.0), int(event.id == 0 and shot % 2), 1)
                 for shot in range(compiled.nshots)])
    try:
        raw = HardwareRunner(b.configuration, cluster).execute(r.prepared.compiled, before_start=inject)
        hardware_result = decode_result(r.prepared, raw.events, backend=b, target="cluster")
        assert hardware_result.frequencies() == {"0": 1000}
        assert hardware_result.joint_frequencies() == {"0 0 0": 500, "1 0 0": 500}
    finally:
        cluster.close()


@pytest.mark.skipif(not (REAL / "dut_config_garnet.yaml").exists(), reason="Requires supplied lab files")
@pytest.mark.parametrize("target", ["emulator", "cluster"])
def test_hardware_runner_main_with_vendor_dummy_only(target):
    """Run the unchanged main/cluster path, replacing connection and acquired data only."""
    import qibo
    from qibo.backends import _Global
    from qblox_instruments import Cluster, ClusterType
    from qblox_instruments.ieee488_2.dummy_transport import DummyBinnedAcquisitionData
    from qblox_backend.hardware import HardwareRunner

    path = Path(__file__).parents[1] / "examples/fast_reset.py"
    import types
    module = types.ModuleType("garnet_main_test")
    module.__file__ = str(path)
    source = path.read_text().replace('target="cluster"', f'target="{target}"')
    exec(compile(source, str(path), "exec"), module.__dict__)
    config = load_platform(REAL)
    types = {"qrc": ClusterType.CLUSTER_QRC, "qcm": ClusterType.CLUSTER_QCM}
    connections = []
    def connect(name, identifier=None, dummy_cfg=None):
        if dummy_cfg is None:
            assert identifier == "192.168.0.80"
            connections.append(identifier)
            dummy_cfg = {slot: types[m.kind] for slot, m in config.modules.items()}
        return Cluster(name, dummy_cfg=dummy_cfg)
    execute = HardwareRunner._execute
    def run(self, compiled, timeout=None, before_start=None):
        def inject(cluster, compiled):
            for e in compiled.schedule.events:
                slot, seq = compiled.readout[e.emitter]
                cluster.set_dummy_binned_acquisition_data(slot, seq, f"e{e.id}",
                    [DummyBinnedAcquisitionData((0.0, 0.0), int(e.id == 0 and shot % 2), 1)
                     for shot in range(compiled.nshots)])
        return execute(self, compiled, timeout, inject if self._owns_cluster else before_start)
    previous = _Global._backend, _Global._transpiler
    try:
        # SSRO fitting has separate integration coverage; this checks that the
        # example explicitly requests calibration before hardware circuit execution.
        with patch.object(module, "calibrate_readout") as calibration, \
             patch("qblox_instruments.Cluster", side_effect=connect), \
             patch.object(HardwareRunner, "_execute", run), patch("builtins.print") as output:
            module.main()
        assert calibration.call_count == (1 if target == "cluster" else 0)
        assert connections == (["192.168.0.80"] if target == "cluster" else [])
        assert qibo.get_backend().target == target
        assert qibo.get_backend()._runner._cluster is None
        final = next(call.args[1] for call in output.call_args_list if call.args[0] == "\nFinal counts:")
        assert final == {"0": 1000}
    finally:
        _Global._backend, _Global._transpiler = previous


@pytest.mark.skipif(not (REAL / "dut_config_garnet.yaml").exists(), reason="Requires supplied lab files")
@pytest.mark.parametrize("qubit", ["q1", "q2", "q3", "q4", "q5", "q6", "q7", "q9", "q10"])
def test_all_supplied_qubit_routes_compile_assemble_and_emulate(qubit):
    b = QbloxBackend(configuration_path=REAL, physical_qubits=(qubit,), target="emulator", seed=42)
    result = b.execute_circuit(reset_circuit(), nshots=16)
    assert result.frequencies() == {"0": 16}
    assert result.prepared.preflight is not None
    assert {s.slot for s in result.prepared.compiled.sequencers} <= {2, 5}
