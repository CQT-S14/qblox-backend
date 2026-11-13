"""Initialization order, connection ownership, failures and successive experiments."""

from unittest.mock import Mock, patch

import pytest
from qblox_instruments import Cluster, ClusterType

from qblox_backend import QbloxBackend
from qblox_backend.hardware import HardwareRunner
from test_garnet import write_pair, reset_circuit


def test_qrc_inputs_precede_los_and_exact_attenuation_is_restored():
    from fixtures import PLATFORM
    from qblox_backend.configuration import load_platform
    from qblox_compiler.q1 import _module_settings
    settings = _module_settings(load_platform(PLATFORM), {5})[5]
    records = []
    module = Mock()
    names = set(settings) | {"in0_att", "in1_att"}
    module.parameters = {name: Mock(set=Mock(side_effect=lambda value, name=name: records.append((name, value)))) for name in names}
    HardwareRunner._apply_settings(module, settings)
    assert records.index(("in0_att", 20)) < records.index(("out0_in0_lo_freq", settings["out0_in0_lo_freq"]))
    assert records.index(("out0_in0_lo_freq", settings["out0_in0_lo_freq"])) < records.index(("in0_att", settings["in0_att"]))
    assert records.index(("in1_att", 20)) < records.index(("out1_in1_lo_freq", settings["out1_in1_lo_freq"]))


def make_dummy(name):
    from fixtures import PLATFORM
    from qblox_backend.configuration import load_platform
    config = load_platform(PLATFORM)
    types = {"qrc": ClusterType.CLUSTER_QRC, "qcm": ClusterType.CLUSTER_QCM}
    return Cluster(name, dummy_cfg={slot: types[module.kind] for slot, module in config.modules.items()})


def test_owned_connection_closes_after_success_and_failure_then_reconnects(tmp_path):
    write_pair(tmp_path)
    b = QbloxBackend(configuration_path=tmp_path, physical_qubits=("q2",), target="cluster")
    c = b.prepare_circuit(reset_circuit(), nshots=2, preflight=False).compiled
    created = []
    def connect(name, identifier):
        assert identifier == "192.168.0.80"
        cluster = make_dummy(f"lifecycle_{len(created)}")
        close = Mock(wraps=cluster.close)
        cluster.close = close
        created.append((cluster, close))
        return cluster
    with patch("qblox_instruments.Cluster", side_effect=connect):
        def assert_biases(cluster, compiled):
            assert cluster.modules[7].out0_offset() == pytest.approx(-0.008477205303094246)
            assert cluster.modules[11].out0_offset() == pytest.approx(0.327)
        b._runner.execute(c, before_start=assert_biases)
        assert b._runner._cluster is None
        created[0][1].assert_called_once()
        with patch.object(b._runner, "_results", side_effect=RuntimeError("read failure")):
            with pytest.raises(RuntimeError, match="read failure"):
                b._runner.execute(c)
        assert b._runner._cluster is None
        created[1][1].assert_called_once()
        b._runner.execute(c)
        assert len(created) == 3
        created[2][1].assert_called_once()


def test_upload_failure_cleans_up_and_external_cluster_is_not_closed(tmp_path):
    write_pair(tmp_path)
    b = QbloxBackend(configuration_path=tmp_path, physical_qubits=("q2",), target="emulator")
    c = b.prepare_circuit(reset_circuit(), nshots=2, preflight=False).compiled
    cluster = make_dummy("external_lifecycle")
    runner = HardwareRunner(b.configuration, cluster)
    try:
        # After first run, corrupt a standing bias; the next reset/config restores it.
        runner.execute(c)
        cluster.modules[11].out0_offset(-0.1)
        def check(cluster, compiled):
            assert cluster.modules[11].out0_offset() == pytest.approx(0.327)
        runner.execute(c, before_start=check)
        # Fail the real sequence upload after configuration has begun.
        drive = next(s for s in c.sequencers if s.resource[0] == "drive")
        sequence = cluster.modules[drive.slot - 1].sequencers[drive.index].sequence
        with patch.object(cluster, "close", wraps=cluster.close) as close, \
             patch.object(sequence, "set", side_effect=RuntimeError("upload failure")), \
             patch.object(cluster, "stop_sequencer", wraps=cluster.stop_sequencer) as stop:
            with pytest.raises(RuntimeError, match="upload failure"):
                runner.execute(c)
            close.assert_not_called()
            assert stop.call_count == 2
    finally:
        cluster.close()


def test_module_mismatch_fails_before_reset_or_stopping_existing_programs(tmp_path):
    write_pair(tmp_path)
    b = QbloxBackend(configuration_path=tmp_path, physical_qubits=("q2",), target="emulator")
    compiled = b.prepare_circuit(reset_circuit(), nshots=2, preflight=False).compiled
    cluster = Cluster("wrong_module_type", dummy_cfg={2: ClusterType.CLUSTER_QRC,
        5: ClusterType.CLUSTER_QCM, **{s: ClusterType.CLUSTER_QCM for s in (8, 10, 12, 14, 16, 18)}})
    try:
        with patch.object(cluster, "reset", wraps=cluster.reset) as reset, \
             patch.object(cluster, "stop_sequencer", wraps=cluster.stop_sequencer) as stop:
            with pytest.raises(RuntimeError, match="Slot 5"):
                HardwareRunner(b.configuration, cluster).execute(compiled)
            reset.assert_not_called()
            stop.assert_not_called()
    finally:
        cluster.close()
