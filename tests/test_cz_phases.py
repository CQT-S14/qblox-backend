"""The CZ check measures phase errors that a cut on H - CZ - H outcomes accepts."""

import math

import numpy as np
import pytest
import q1sim

from fixtures import backend
from qblox_backend.calibration.cz import (
    SCAN_PHASES,
    assess_direction,
    assess_pair,
    fit_phase,
    phase_infidelity,
    ramsey_circuit,
)

SHOTS = 1000
PAIR = ("q3", "q4")


@pytest.fixture(scope="module")
def programs():
    """Uploaded programs of all the scans of a pair."""
    instance = backend(PAIR)
    out = {}
    for target in (0, 1):
        for use_cz in (False, True):
            for excited in (False, True):
                out[target, use_cz, excited] = [
                    instance.prepare_circuit(
                        ramsey_circuit(2, 1 - target, target, excited=excited,
                                       use_cz=use_cz, phase=phase),
                        nshots=SHOTS, preflight=False,
                    ).compiled
                    for phase in SCAN_PHASES
                ]
    return out, instance.configuration.cz_for(*PAIR).phase_corrections


def measure(programs, monkeypatch, *, offsets=(0.0, 0.0), conditional=0.0, seed=0):
    """Scan a device whose CZ phases moved since the calibration, with noisy readout."""
    programs, corrections = programs
    original = q1sim._flux_gates
    moved = dict(zip(PAIR, offsets))
    monkeypatch.setattr(q1sim, "_flux_gates", lambda lines: [
        (pair, {q: c + moved[q] for q, c in phases.items()})
        for pair, phases in original(lines)
    ])
    monkeypatch.setattr(
        q1sim, "CZ", np.diag([1, 1, 1, -np.exp(1j * conditional)]).astype(complex)
    )
    rng = np.random.default_rng(seed)
    directions = {}
    for target in (0, 1):
        scans = {False: {}, True: {}}
        for use_cz in (False, True):
            for excited in (False, True):
                ones = []
                for compiled in programs[target, use_cz, excited]:
                    target_event = next(
                        e.id for e in compiled.schedule.events if e.qubit == PAIR[target]
                    )
                    p = sum(
                        q1sim.run(compiled, PAIR, outcomes)
                        for outcomes in ((0, 1), (1, 0), (1, 1))
                        if outcomes[target_event]
                    )
                    ones.append(int(rng.binomial(SHOTS, 0.04 + 0.88 * p)))
                scans[use_cz][excited] = ones
        directions[PAIR[target]] = assess_direction(scans, SHOTS)
    return assess_pair(PAIR, directions, corrections), scans


def test_calibrated_gate_passes(programs, monkeypatch):
    report, _ = measure(programs, monkeypatch)
    assert report["passed"], report
    assert report["phase_infidelity"] < 0.005
    for direction in report["directions"].values():
        assert direction["conditional_phase_sigma_degrees"] < 2


@pytest.mark.parametrize("offsets", [(45, 0), (0, -45), (30, 20)])
def test_wrong_phase_corrections(programs, monkeypatch, offsets):
    """The error is attributed to its qubit, with sign, and the correction is found."""
    offsets = [math.radians(v) for v in offsets]
    report, scans = measure(programs, monkeypatch, offsets=offsets)
    assert not report["passed"]
    for qubit, offset in zip(PAIR, offsets):
        direction = report["directions"][qubit]
        assert direction["target_phase_error_degrees"] == pytest.approx(
            math.degrees(offset), abs=5
        )
        assert direction["passed"] == (offset == 0)
        expected = programs[1][qubit] + offset
        error = report["suggested_phase_corrections"][qubit] - expected
        assert abs(math.remainder(error, 2 * math.pi)) < math.radians(5)
    # the former criterion, on the scan point without additional phase
    assert scans[True][False][0] / SHOTS < 0.30
    assert scans[True][True][0] / SHOTS > 0.60


def test_wrong_conditional_phase(programs, monkeypatch):
    report, scans = measure(programs, monkeypatch, conditional=math.radians(40))
    assert report["conditional_phase_error_degrees"] == pytest.approx(40, abs=4)
    for direction in report["directions"].values():
        assert direction["failures"] == ["the conditional phase is wrong"]
    assert scans[True][True][0] / SHOTS > 0.60  # formerly accepted


def test_lost_contrast_is_reported():
    wave = np.cos(SCAN_PHASES)
    scans = {
        False: {x: list(np.round(SHOTS * (0.5 - 0.45 * wave)).astype(int)) for x in (False, True)},
        True: {
            False: list(np.round(SHOTS * (0.5 - 0.45 * wave)).astype(int)),
            True: list(np.round(SHOTS * (0.5 + 0.30 * wave)).astype(int)),
        },
    }
    report = assess_direction(scans, SHOTS)
    assert report["failures"] == ["the CZ reduces the contrast (leakage or dephasing)"]


def test_no_oscillation_never_passes():
    flat = {x: [SHOTS // 2] * len(SCAN_PHASES) for x in (False, True)}
    report = assess_direction({False: flat, True: flat}, SHOTS)
    assert not report["passed"]
    assert any("not determined" in failure for failure in report["failures"])


@pytest.mark.parametrize("angle", np.linspace(-3, 3, 7))
def test_fit_and_uncertainty(angle):
    rng = np.random.default_rng(5)
    p = 0.48 - 0.4 * np.cos(np.array(SCAN_PHASES) + angle)
    fits = [fit_phase(SCAN_PHASES, rng.binomial(SHOTS, p), SHOTS) for _ in range(300)]
    errors = [math.remainder(f["angle"] - angle, 2 * math.pi) for f in fits]
    assert np.mean(errors) == pytest.approx(0, abs=0.005)
    assert np.std(errors) == pytest.approx(np.mean([f["sigma"] for f in fits]), rel=0.2)


def test_fit_validation():
    with pytest.raises(ValueError, match="at least 4"):
        fit_phase([0, 1, 2], [1, 2, 3], 10)
    with pytest.raises(ValueError, match="determine"):
        fit_phase([0, math.pi] * 2, [1, 2, 3, 4], 10)
    with pytest.raises(ValueError, match="Counts"):
        fit_phase(SCAN_PHASES, [11] * 8, 10)


def test_phase_infidelity():
    assert phase_infidelity(0, 0, 0) == pytest.approx(0)
    assert phase_infidelity(0, 0, 10) == pytest.approx(0.0046, abs=1e-4)
    assert phase_infidelity(0, 0, 180) == pytest.approx(0.6)
