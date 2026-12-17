"""Fresh per-qubit single-shot readout calibration before circuit execution.

Two labelled reference acquisitions use the backend's actual sinq9-calibrated
drive/readout path. Actual clouds are fitted because X preparation can fail.
Source JSON files are never rewritten and no boundary is hard-coded.
"""
import json
import numpy as np
from scipy.special import logsumexp
from scipy.stats import multivariate_normal
from qibo import Circuit, gates
from .acquisition import capture_circuit as run


def reference_circuit(nqubits, logical_qubit, excited=False):
    circuit = Circuit(nqubits)
    if excited:
        circuit.add(gates.X(logical_qubit))
    circuit.add(gates.M(logical_qubit, register_name="measurement"))
    return circuit


def iq_from(payload):
    bins = payload['acquisitions']['e0']['bins']
    iq = np.column_stack([bins['integration']['path0'], bins['integration']['path1']]).astype(float)
    if not np.isfinite(iq).all():
        raise RuntimeError('Nonfinite reference I/Q; calibration aborted')
    return iq, np.asarray(bins['threshold'], dtype=int)


def fit_discriminator(ground, x_reference):
    ground, x_reference = np.asarray(ground, float), np.asarray(x_reference, float)
    data = np.concatenate([ground, x_reference])
    if min(len(ground), len(x_reference)) < 100 or data.shape[1:] != (2,) or not np.isfinite(data).all():
        raise ValueError('Need at least 100 finite I/Q shots in each reference')
    gmean = ground.mean(axis=0)
    gcov = np.cov(ground, rowvar=False) + np.eye(2)*1e-6
    _, vectors = np.linalg.eigh(np.cov(data, rowvar=False))
    direction = vectors[:, -1]
    if (x_reference.mean(0)-gmean)@direction < 0:
        direction = -direction
    projection = x_reference@direction
    far = x_reference[projection >= np.quantile(projection, .75)].mean(0)
    means = np.array([gmean, far])
    covariance = np.array([gcov.copy(), gcov.copy()])
    weights = np.array([.75, .25])
    for _ in range(250):
        lp = np.column_stack([np.log(weights[k])+multivariate_normal.logpdf(data, means[k], covariance[k]) for k in range(2)])
        responsibilities = np.exp(lp-logsumexp(lp, axis=1)[:, None])
        counts = responsibilities.sum(0)
        updated = responsibilities.T@data/counts[:, None]
        for k in range(2):
            delta = data-updated[k]
            covariance[k] = (delta.T@(delta*responsibilities[:, k, None]))/counts[k] + np.eye(2)*1e-6
        change = np.max(np.abs(updated-means))
        means, weights = updated, counts/len(data)
        if change < 1e-7:
            break
    # Anchor label 0 to the cloud dominating the passive-relaxation reference.
    score = [multivariate_normal.logpdf(ground, means[k], covariance[k]).mean() for k in range(2)]
    order = [int(np.argmax(score)), int(np.argmin(score))]
    if order[0] == order[1]:
        raise RuntimeError('Could not label distinct reference clouds')
    means, covariance, weights = means[order], covariance[order], weights[order]
    def excited_fraction(iq):
        likelihood = np.column_stack([
            multivariate_normal.logpdf(iq, means[k], covariance[k])
            for k in range(2)
        ])
        return float(np.mean(np.argmax(likelihood, axis=1) == 1))
    ground_excited = excited_fraction(ground)
    x_excited = excited_fraction(x_reference)
    if x_excited < .15 or x_excited - ground_excited < .10:
        raise RuntimeError(
            'X reference does not populate the excited I/Q cloud above the relaxed '
            f'reference: ground={ground_excited:.3f}, X={x_excited:.3f}'
        )
    delta = means[1]-means[0]
    magnitude = np.linalg.norm(delta)
    if magnitude < 1e-8:
        raise RuntimeError('Reference clouds are not distinguishable')
    axis = delta/magnitude
    separation = magnitude/np.sqrt(sum(axis@c@axis for c in covariance)/2)
    if separation < 3.5:
        raise RuntimeError(f'Reference-cloud separation is insufficient: {separation:.3f} sigma')
    rotation = float((-np.degrees(np.arctan2(delta[1],delta[0])))%360)
    # Use actual cloud centers for the boundary rather than
    # mistaking an impure X-prepared ensemble mean for a pure excited centroid.
    threshold = float(axis@(means[0]+means[1])/2)
    return {'rotation_degrees':rotation, 'integrated_threshold':threshold,
            'centers':means.tolist(), 'covariances':covariance.tolist(),
            'separation_sigma':float(separation), 'pooled_cloud_weights':weights.tolist(),
            'ground_excited_cloud_fraction':ground_excited,
            'x_excited_cloud_fraction':x_excited,
            'method':'two Gaussian clouds; relaxed reference anchors 0; midpoint boundary',
            'interpretation':'cloud discrimination estimates, not independently measured state-preparation/readout fidelity'}


def assess_verification(ground_payload, x_payload, calibration):
    means = np.array(calibration['centers']); covariance = np.array(calibration['covariances'])
    rotation = np.deg2rad(calibration['rotation_degrees'])
    axis = np.array([np.cos(rotation),-np.sin(rotation)])
    datasets = [iq_from(ground_payload), iq_from(x_payload)]
    agreements, bits_all, clouds_all = [], [], []
    for iq,bits in datasets:
        predicted = (iq@axis > calibration['integrated_threshold']).astype(int)
        agreements.append(float(np.mean(predicted==bits)))
        likelihood = np.column_stack([multivariate_normal.logpdf(iq,means[k],covariance[k]) for k in range(2)])
        clouds_all.extend(np.argmax(likelihood, axis=1).tolist());bits_all.extend(bits.tolist())
    clouds_all, bits_all = np.array(clouds_all), np.array(bits_all)
    cloud_agreement = []
    for k in range(2):
        selected = clouds_all==k
        cloud_agreement.append(float(np.mean(bits_all[selected]==k)) if selected.any() else 0.)
    ground_zero = float(np.mean(datasets[0][1]==0))
    x_one = float(np.mean(datasets[1][1]==1))
    report = {'hardware_classifier_agreement':agreements,
              'ground_reference_zero_fraction':ground_zero,
              'x_reference_one_fraction':x_one,
              'cloud_classification_agreement_estimates':cloud_agreement,
              'cloud_counts':np.bincount(clouds_all,minlength=2).tolist(),
              'preparation_warning':x_one<.90,
              'note':'X-reference one fraction includes preparation errors; it is not readout fidelity'}
    report['passed'] = bool(min(agreements)>=.999 and ground_zero>=.95 and min(cloud_agreement)>=.95 and report['cloud_counts'][1]>=50)
    return report


def calibrate_readout(backend, reference_shots=5000, verification_shots=1000,
                      physical_qubits=None):
    """Fit and verify every requested qubit; default to all placed qubits.

    The caller should pass the measured qubits of its circuit, or omit the argument
    to calibrate the full placement. Any failed qubit stops downstream execution.
    """
    if backend.target != "cluster":
        raise ValueError("Measured SSRO calibration requires explicit target=cluster")
    requested = tuple(backend.physical_qubits if physical_qubits is None else physical_qubits)
    if not requested or len(set(requested)) != len(requested):
        raise ValueError("Provide distinct physical qubits for readout calibration")
    unknown = set(requested) - set(backend.physical_qubits)
    if unknown:
        raise ValueError(f"Readout calibration qubits are outside the placement: {sorted(unknown)}")
    reports = {}
    for physical in requested:
        logical = backend.physical_qubits.index(physical)
        nqubits = len(backend.physical_qubits)
        print(f'\nSSRO calibration of {physical}: passive-relaxation and X references; saved threshold is ignored for fitting.', flush=True)
        ground = run(reference_circuit(nqubits, logical), f'ssro_{physical}_ground_reference',
                     backend=backend, shots=reference_shots, logical_qubit=logical)
        excited = run(reference_circuit(nqubits, logical, True), f'ssro_{physical}_x_reference',
                      backend=backend, shots=reference_shots, logical_qubit=logical)
        calibration = fit_discriminator(iq_from(ground)[0], iq_from(excited)[0])
        backend.set_readout_discriminator(physical,
            rotation_degrees=calibration['rotation_degrees'],
            integrated_threshold=calibration['integrated_threshold'])
        print('\nQBLOX_SSRO_CALIBRATION=' + json.dumps(
            {"physical_qubit": physical, **calibration}, allow_nan=False), flush=True)
        check_ground = run(reference_circuit(nqubits, logical), f'ssro_{physical}_ground_verification',
                           backend=backend, shots=verification_shots, logical_qubit=logical)
        check_x = run(reference_circuit(nqubits, logical, True), f'ssro_{physical}_x_verification',
                      backend=backend, shots=verification_shots, logical_qubit=logical)
        verification = assess_verification(check_ground, check_x, calibration)
        print('\nQBLOX_SSRO_VERIFICATION=' + json.dumps(
            {"physical_qubit": physical, **verification}, allow_nan=False), flush=True)
        if not verification['passed']:
            raise RuntimeError(f'Fresh SSRO verification failed for {physical}; circuit was not run.')
        backend.mark_readout_verified(physical)
        if verification['preparation_warning']:
            print(f'\nWARNING: {physical} classifier passed, but X preparation remains imperfect.', flush=True)
        reports[physical] = {"calibration": calibration, "verification": verification}
    return reports
