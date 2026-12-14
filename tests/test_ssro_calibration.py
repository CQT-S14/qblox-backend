"""Statistical unit checks; synthetic I/Q only, no alternate hardware configuration."""
import numpy as np
import pytest
from qblox_backend.calibration.readout import fit_discriminator,assess_verification


def references():
    rng=np.random.default_rng(13)
    ground=rng.normal([-6,-13],2,size=(3000,2))
    x=np.concatenate([rng.normal([-6,-13],2,size=(1800,2)),rng.normal([-4,5],2,size=(1200,2))])
    return ground,x


def test_impure_x_reference_does_not_bias_excited_cloud_center():
    ground,x=references()
    calibration=fit_discriminator(ground,x)
    np.testing.assert_allclose(calibration['centers'],[[-6,-13],[-4,5]],atol=.3)
    assert calibration['separation_sigma']>7


def test_overlapping_references_are_rejected():
    rng=np.random.default_rng(2)
    with pytest.raises(RuntimeError):
        fit_discriminator(rng.normal(size=(1000,2)),rng.normal(size=(1000,2)))


def test_rare_excited_outliers_cannot_define_x_reference():
    rng=np.random.default_rng(21)
    ground=np.concatenate([rng.normal([0,0],1,size=(4988,2)),
                           rng.normal([20,0],1,size=(12,2))])
    x=np.concatenate([rng.normal([0,0],1,size=(4985,2)),
                      rng.normal([20,0],1,size=(15,2))])
    with pytest.raises(RuntimeError,match='X reference does not populate'):
        fit_discriminator(ground,x)


def test_independent_verification_reports_preparation_separately():
    ground,x=references();calibration=fit_discriminator(ground,x)
    angle=np.deg2rad(calibration['rotation_degrees']);axis=np.array([np.cos(angle),-np.sin(angle)])
    def record(iq):
        return {'acquisitions':{'e0':{'bins':{'integration':{'path0':iq[:,0].tolist(),'path1':iq[:,1].tolist()},'threshold':(iq@axis>calibration['integrated_threshold']).astype(int).tolist()}}}}
    p0,p1=record(ground),record(x)
    report=assess_verification(p0,p1,calibration)
    assert report['passed'] and report['preparation_warning']
    assert report['x_reference_one_fraction']==pytest.approx(.4,abs=.02)
    p0['acquisitions']['e0']['bins']['threshold']=[1]*len(ground)
    assert not assess_verification(p0,p1,calibration)['passed']
