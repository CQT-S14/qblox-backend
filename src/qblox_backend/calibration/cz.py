"""Phases of a CZ from Ramsey scans: is the calibrated gate really a CZ?

``H - CZ - H`` on the target gives ``P(1) = (1 - cos(phase)) / 2``, which is flat around
the ideal phases 0 and pi: a cut on ``P(1)`` accepts errors of tens of degrees. Here the
phase of the second pulse is scanned instead, and the phase of the oscillation is fitted.

The control starts in a superposition and is measured directly, so every circuit probes
both of its states, told apart by its outcome. In the shots with the control in 0 the
target phase should be 0 (otherwise the virtual-Z correction of the target is wrong), and
with the control in 1 it should increase by pi (otherwise the flux pulse is). A scan has
three phases, the minimum that determines offset, contrast and phase: a pair takes six
circuits, three per direction.

Readout errors of the target reduce the contrast, not the phase. Those of the control mix
oscillations that are almost opposite, with the same effect. The contrast expected from
the fresh readout calibration replaces a reference without CZ.
"""

import math

import numpy as np
from qibo import Circuit, gates

SCAN_PHASES = tuple(2 * math.pi * k / 3 for k in range(3))
TOLERANCE_DEGREES = 10.0
"""Largest accepted error of each phase. An error of 10 degrees on the conditional phase
alone is an average gate infidelity of 0.5%, on all the three phases of a CZ of 3%."""
MAX_UNCERTAINTY_DEGREES = 3.0
MIN_CONTRAST_RATIO = 0.85
"""Measured contrast over the one expected from readout errors only."""


def _wrap(angle: float) -> float:
    return math.remainder(angle, 2 * math.pi)


def ramsey_circuit(nqubits, control, target, phase):
    """Measure the phase of ``target`` after a CZ, for both states of ``control``."""
    circuit = Circuit(nqubits)
    circuit.add(gates.H(control))
    circuit.add(gates.H(target))
    circuit.add(gates.CZ(control, target))
    circuit.add(gates.RZ(target, phase))
    circuit.add(gates.H(target))
    circuit.add(gates.M(control, register_name="control"))
    circuit.add(gates.M(target, register_name="target"))
    return circuit


def fit_phase(phases, ones, shots):
    """Fit ``P(1) = offset - contrast / 2 * cos(phase + angle)`` to a scan.

    ``ones`` are the counts of 1 at every phase, out of ``shots`` (a number, or one per
    phase). Returns the angle and its statistical uncertainty in radians, and the contrast.
    """
    phases, ones = np.asarray(phases, float), np.asarray(ones, float)
    shots = np.broadcast_to(np.asarray(shots, float), phases.shape)
    if phases.shape != ones.shape or len(phases) < 3 or np.any(shots <= 0):
        raise ValueError("A phase scan needs at least 3 points, with their counts")
    if np.any(ones < 0) or np.any(ones > shots):
        raise ValueError("Counts must be between 0 and the number of shots")
    design = np.column_stack([np.ones_like(phases), np.cos(phases), np.sin(phases)])
    if np.linalg.matrix_rank(design, tol=1e-6) < 3:
        raise ValueError("The scanned phases do not determine the oscillation")
    # binomial errors, regularized for points with no 0 or no 1
    p = (ones + 1) / (shots + 2)
    weights = shots / (p * (1 - p))
    covariance = np.linalg.inv(design.T @ (weights[:, None] * design))
    _, a, b = covariance @ design.T @ (weights * ones / shots)
    amplitude = math.hypot(a, b)
    if amplitude < 1e-9:
        angle, sigma = 0.0, math.inf
    else:
        angle = math.atan2(b, -a)
        gradient = np.array([0.0, -b, a]) / amplitude**2
        sigma = math.sqrt(gradient @ covariance @ gradient)
    return {"angle": angle, "sigma": sigma, "contrast": 2 * amplitude}


def expected_contrast(control, target):
    """Contrast left by readout errors, for the control read in 0 and in 1.

    ``control`` and ``target`` are the fractions ``(zero, one)`` of correct outcomes of
    each qubit, prepared in 0 and in 1.
    """
    zero, one = control
    visibility = sum(target) - 1
    return [
        visibility * (1 - 2 * wrong / (right + wrong))
        for right, wrong in ((zero, 1 - one), (one, 1 - zero))
    ]


def assess_direction(counts, contrast, phases=SCAN_PHASES, tolerance=TOLERANCE_DEGREES):
    """Phases of a CZ seen by one of its qubits (the target).

    ``counts`` has the joint counts at every phase, ``{"0 0": ..., "0 1": ...}`` with
    the control first; ``contrast`` the output of :func:`expected_contrast`.
    """
    off, on = (
        fit_phase(
            phases,
            [c.get(f"{x} 1", 0) for c in counts],
            [c.get(f"{x} 0", 0) + c.get(f"{x} 1", 0) for c in counts],
        )
        for x in (0, 1)
    )
    report = {
        "target_phase_error_degrees": math.degrees(_wrap(off["angle"])),
        "target_phase_sigma_degrees": math.degrees(off["sigma"]),
        "conditional_phase_error_degrees": math.degrees(
            _wrap(on["angle"] - off["angle"] - math.pi)
        ),
        "conditional_phase_sigma_degrees": math.degrees(
            math.hypot(on["sigma"], off["sigma"])
        ),
        "contrast": [off["contrast"], on["contrast"]],
        "expected_contrast": list(contrast),
    }
    failures = []
    if any(
        not measured >= MIN_CONTRAST_RATIO * expected
        for measured, expected in zip(report["contrast"], contrast)
    ):
        failures.append("the contrast is low (leakage, dephasing or single-qubit gates)")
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
