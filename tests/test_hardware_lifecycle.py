"""Offline QRC initialization and connection checks with the pinned sinq9 platform."""

from unittest.mock import Mock, patch

import pytest
from qblox_instruments import Cluster, ClusterType
from qibo import Circuit, gates

from fixtures import PLATFORM
from qblox_backend import QbloxBackend
from qblox_backend.configuration import load_platform
from qblox_backend.hardware import HardwareRunner
from qblox_compiler.q1 import _module_settings


def reset_circuit():
    circuit = Circuit(1)
    circuit.add(gates.H(0))
    circuit.add(gates.M(0))
    return circuit


def make_dummy(name):
    config = load_platform(PLATFORM)
    types = {"qrc": ClusterType.CLUSTER_QRC, "qcm": ClusterType.CLUSTER_QCM}
    return Cluster(name, dummy_cfg={slot: types[module.kind] for slot, module in config.modules.items()})


def test_qrc_inputs_precede_los_and_attenuation_is_restored():
    settings = _module_settings(load_platform(PLATFORM), {5})[5]
    records = []
    module = Mock()
    names = set(settings) | {"in0_att", "in1_att"}
    module.parameters = {name: Mock(set=Mock(side_effect=lambda value, name=name: records.append((name, value)))) for name in names}
    HardwareRunner._apply_settings(module, settings)
    lo = settings["out0_in0_lo_freq"]
    # A saved input attenuation of 0 dB is raised to 20 dB while changing the LO.
    assert records.index(("in0_att", 20.0)) < records.index(("out0_in0_lo_freq", lo))
    assert records.index(("out0_in0_lo_freq", lo)) < records.index(("in0_att", settings["in0_att"]))


def test_owned_connection_closes_after_success_and_failure_then_reconnects():
    backend = QbloxBackend(configuration_path=PLATFORM, physical_qubits=("q2",), target="cluster")
    compiled = backend.prepare_circuit(reset_circuit(), nshots=2, preflight=False).compiled
    created = []

    def connect(name, identifier):
        assert identifier == backend.configuration.address
        cluster = make_dummy(f"sinq9_lifecycle_{len(created)}")
        close = Mock(wraps=cluster.close)
        cluster.close = close
        created.append((cluster, close))
        return cluster

    with patch("qblox_instruments.Cluster", side_effect=connect):
        backend._runner.execute(compiled)
        assert backend._runner._cluster is None
        created[0][1].assert_called_once()
        with patch.object(backend._runner, "_results", side_effect=RuntimeError("read failure")):
            with pytest.raises(RuntimeError, match="read failure"):
                backend._runner.execute(compiled)
        assert backend._runner._cluster is None
        created[1][1].assert_called_once()
        backend._runner.execute(compiled)
        created[2][1].assert_called_once()


def test_module_mismatch_fails_before_reset_or_stopping_programs():
    backend = QbloxBackend(configuration_path=PLATFORM, physical_qubits=("q2",))
    compiled = backend.prepare_circuit(reset_circuit(), nshots=2, preflight=False).compiled
    cluster = make_dummy("sinq9_wrong_module")
    try:
        # q2 readout uses QRC slot 2; replacing it with QCM must fail before reset.
        wrong = Cluster("sinq9_wrong_slot", dummy_cfg={2: ClusterType.CLUSTER_QCM})
        try:
            with patch.object(wrong, "reset", wraps=wrong.reset) as reset, \
                 patch.object(wrong, "stop_sequencer", wraps=wrong.stop_sequencer) as stop:
                with pytest.raises(RuntimeError):
                    HardwareRunner(backend.configuration, wrong).execute(compiled)
                reset.assert_not_called()
                stop.assert_not_called()
        finally:
            wrong.close()
    finally:
        cluster.close()
