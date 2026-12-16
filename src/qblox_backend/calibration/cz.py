"""Phases of a CZ from Ramsey scans: is the calibrated gate really a CZ?

``H - CZ - H`` on the target gives ``P(1) = (1 - cos(phase)) / 2``, which is flat around
the ideal phases 0 and pi: a cut on ``P(1)`` accepts errors of tens of degrees. Here the
phase of the second pulse is scanned instead, and the phase is fitted, for both states of
the control qubit. With the control in 0 the target phase should be 0 (otherwise the
virtual-Z correction of the target is wrong), and with the control in 1 it should
increase by pi (otherwise the flux pulse is).

Readout and preparation errors reduce the contrast of the scans, not their phase. The
same scans without CZ tell apart the errors that are not due to it.
"""

import math

import numpy as np
from qibo import Circuit, gates

SCAN_PHASES = tuple(2 * math.pi * k / 8 for k in range(8))
TOLERANCE_DEGREES = 10.0
"""Largest accepted error of each phase. An error of 10 degrees on the conditional phase
alone is an average gate infidelity of 0.5%, on all the three phases of a CZ of 3%."""
MAX_UNCERTAINTY_DEGREES = 3.0
MIN_REFERENCE_CONTRAST = 0.6
MIN_CONTRAST_RATIO = 0.85
"""Contrast with CZ over the one without: leakage and dephasing during the gate."""


def _wrap(angle: float) -> float:
    return math.remainder(angle, 2 * math.pi)


def ramsey_circuit(nqubits, control, target, *, excited, use_cz, phase):
    """Measure the phase of ``target``, with ``control`` prepared in 0 or 1."""
    circuit = Circuit(nqubits)
    if excited:
        circuit.add(gates.X(control))
    circuit.add(gates.H(target))
    if use_cz:
        circuit.add(gates.CZ(control, target))
    circuit.add(gates.RZ(target, phase))
    circuit.add(gates.H(target))
    circuit.add(gates.M(control, register_name="control"))
    circuit.add(gates.M(target, register_name="target"))
    return circuit


def fit_phase(phases, ones, shots):
    """Fit ``P(1) = offset - contrast / 2 * cos(phase + angle)`` to a scan.

    ``ones`` are the counts of 1 at every phase, out of ``shots``. Returns the angle and
    its statistical uncertainty in radians, the contrast and the reduced chi square.
    """
    phases, ones = np.asarray(phases, float), np.asarray(ones, float)
    if phases.shape != ones.shape or len(phases) < 4 or shots <= 0:
        raise ValueError("A phase scan needs at least 4 points, with their counts")
    if np.any(ones < 0) or np.any(ones > shots):
        raise ValueError("Counts must be between 0 and the number of shots")
    design = np.column_stack([np.ones_like(phases), np.cos(phases), np.sin(phases)])
    if np.linalg.matrix_rank(design, tol=1e-6) < 3:
        raise ValueError("The scanned phases do not determine the oscillation")
    # binomial errors, regularized for points with no 0 or no 1
    p = (ones + 1) / (shots + 2)
    weights = shots / (p * (1 - p))
    covariance = np.linalg.inv(design.T @ (weights[:, None] * design))
    offset, a, b = covariance @ design.T @ (weights * ones / shots)
    amplitude = math.hypot(a, b)
    if amplitude < 1e-9:
        angle, sigma = 0.0, math.inf
    else:
        angle = math.atan2(b, -a)
        gradient = np.array([0.0, -b, a]) / amplitude**2
        sigma = math.sqrt(gradient @ covariance @ gradient)
    residuals = ones / shots - design @ [offset, a, b]
    return {
        "angle": angle,
        "sigma": sigma,
        "contrast": 2 * amplitude,
        "offset": float(offset),
        "reduced_chi2": float(np.sum(weights * residuals**2) / max(len(phases) - 3, 1)),
    }


def assess_direction(scans, shots, phases=SCAN_PHASES, tolerance=TOLERANCE_DEGREES):
    """Phases of a CZ seen by one of its qubits (the target).

    ``scans[use_cz][excited]`` are the counts of the target in 1 at every phase.
    """
    fits = {
        (cz, x): fit_phase(phases, scans[cz][x], shots)
        for cz in (False, True)
        for x in (False, True)
    }
    off, on = fits[True, False], fits[True, True]
    target = _wrap(off["angle"])
    conditional = _wrap(on["angle"] - off["angle"] - math.pi)
    report = {
        "target_phase_error_degrees": math.degrees(target),
        "target_phase_sigma_degrees": math.degrees(off["sigma"]),
        "conditional_phase_error_degrees": math.degrees(conditional),
        "conditional_phase_sigma_degrees": math.degrees(
            math.hypot(on["sigma"], off["sigma"])
        ),
        "reference_phase_degrees": [
            math.degrees(_wrap(fits[False, x]["angle"])) for x in (False, True)
        ],
        "reference_contrast": [fits[False, x]["contrast"] for x in (False, True)],
        "contrast": [off["contrast"], on["contrast"]],
        "reduced_chi2": [fit["reduced_chi2"] for fit in fits.values()],
    }
    failures = []
    if min(report["reference_contrast"]) < MIN_REFERENCE_CONTRAST:
        failures.append("the scans without CZ have a low contrast")
    if max(abs(v) for v in report["reference_phase_degrees"]) > tolerance:
        failures.append("the scans without CZ are already out of phase")
    for cz, reference in zip(report["contrast"], report["reference_contrast"]):
        if cz < MIN_CONTRAST_RATIO * reference:
            failures.append("the CZ reduces the contrast (leakage or dephasing)")
            break
    for name in ("target", "conditional"):
        if not report[f"{name}_phase_sigma_degrees"] <= MAX_UNCERTAINTY_DEGREES:
            failures.append(f"the {name} phase is not determined accurately")
        elif abs(report[f"{name}_phase_error_degrees"]) > tolerance:
            failures.append(f"the {name} phase is wrong")
    report["failures"] = failures
    report["passed"] = not failures
    return report


def phase_infidelity(first, second, conditional):
    """Average gate infidelity of a CZ with these phase errors (degrees) and no other."""
    a, b, c = (math.radians(v) for v in (first, second, conditional))
    trace = 1 + np.exp(1j * a) + np.exp(1j * b) + np.exp(1j * (a + b + c))
    return float(1 - (4 + abs(trace) ** 2) / 20)


def assess_pair(pair, directions, corrections):
    """Combine both directions, ``{target name: report}``, into a verdict on the pair.

    ``suggested_phase_corrections`` are the values of the ``virtualz`` phases of the CZ
    (rad) cancelling the measured target errors. They are a proposal: nothing is applied.
    A wrong conditional phase needs a new calibration of the flux pulse instead.
    """
    errors = {q: directions[q]["target_phase_error_degrees"] for q in pair}
    conditional = [directions[q]["conditional_phase_error_degrees"] for q in pair]
    mean = math.degrees(
        np.angle(sum(np.exp(1j * math.radians(value)) for value in conditional))
    )
    return {
        "passed": all(directions[q]["passed"] for q in pair),
        "phase_infidelity": phase_infidelity(*(errors[q] for q in pair), mean),
        "conditional_phase_error_degrees": mean,
        "suggested_phase_corrections": {
            q: (corrections.get(q, 0.0) + math.radians(errors[q])) % (2 * math.pi)
            for q in pair
        },
        "directions": directions,
    }
