"""Measured overrides persist through compilation without changing source files."""
import pytest
from qibo import Circuit,gates
from fixtures import backend


def test_measured_discriminator_updates_compilation_and_runner():
    b=backend(target='cluster')
    before=b.configuration.model_dump()
    source={p:p.read_bytes() for p in b.configuration_path.glob('*') if p.is_file()}
    b.set_readout_discriminator('q2',rotation_degrees=278.5,integrated_threshold=-4.9)
    assert b._runner.config is b.configuration
    assert b.configuration.qubits['q2'].readout.threshold==-4.9/b.configuration.qubits['q2'].readout.integration_length
    c=Circuit(1);c.add(gates.M(0))
    prepared=b.prepare_circuit(c,nshots=10,preflight=False)
    ro=next(s for s in prepared.compiled.sequencers if s.resource[0]=='readout')
    assert ro.settings['thresholded_acq_rotation']==pytest.approx(278.5)
    assert ro.settings['thresholded_acq_threshold']==pytest.approx(-4.9)
    assert b._runner._cluster is None
    assert b.configuration.qubits['q2'].drive.model_dump()==before['qubits']['q2']['drive']
    assert all(p.read_bytes()==data for p,data in source.items())


def test_invalid_discriminator_does_not_change_configuration():
    b=backend();before=b.configuration
    with pytest.raises(ValueError,match='finite'):
        b.set_readout_discriminator('q2',rotation_degrees=float('nan'),integrated_threshold=0)
    with pytest.raises(ValueError,match='Unknown'):
        b.set_readout_discriminator('missing',rotation_degrees=0,integrated_threshold=0)
    assert b.configuration is before and b._runner.config is before
