"""The CZ check measures phase errors that a cut on H - CZ - H outcomes accepts."""

import json
import math
import sys
from contextlib import nullcontext
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import q1sim

from fixtures import backend
from qblox_backend import QbloxBackend
from qblox_backend.calibration.cz import (
    SCAN_PHASES,
    assess_direction,
    assess_pair,
    expected_contrast,
    fit_phase,
    phase_infidelity,
    ramsey_circuit,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import validate_sinq9_conditional as conditional_script  # noqa: E402
import validate_sinq9_pairs as script  # noqa: E402

SHOTS = script.SHOTS
PAIR = ("q3", "q4")
READOUT = (0.98, 0.94)
"""Fractions of correct outcomes in 0 and in 1."""


def sample(compiled, qubits, pair, rng):
    """Joint counts of ``pair`` (control, target) with readout errors on both."""
    events = compiled.schedule.events
    read = np.array([[READOUT[0], 1 - READOUT[1]], [1 - READOUT[0], READOUT[1]]])
    p = np.zeros((2, 2))
    for outcomes in product((0, 1), repeat=2):
        by_qubit = {e.qubit: outcomes[e.id] for e in events}
        p[by_qubit[pair[0]], by_qubit[pair[1]]] = q1sim.run(compiled, qubits, outcomes)
    p = read @ p @ read.T
    counts = rng.multinomial(SHOTS, p.ravel() / p.sum())
    return {f"{k >> 1} {k & 1}": int(n) for k, n in enumerate(counts)}


def detune(monkeypatch, offsets, conditional):
    """Move the phases of the physical CZ away from the calibrated ones."""
    original = q1sim._flux_gates
    monkeypatch.setattr(q1sim, "_flux_gates", lambda lines: [
        (pair, {q: c + offsets.get(q, 0.0) for q, c in phases.items()})
        for pair, phases in original(lines)
    ])
    monkeypatch.setattr(
        q1sim, "CZ", np.diag([1, 1, 1, -np.exp(1j * conditional)]).astype(complex)
    )


@pytest.fixture(scope="module")
def programs():
    """Uploaded programs of the two scans of a pair."""
    instance = backend(PAIR)
    return {
        target: [
            instance.prepare_circuit(
                ramsey_circuit(2, 1 - target, target, phase), nshots=SHOTS, preflight=False
            ).compiled
            for phase in SCAN_PHASES
        ]
        for target in (0, 1)
    }, instance.configuration.cz_for(*PAIR).phase_corrections


def measure(programs, monkeypatch, offsets=(0.0, 0.0), conditional=0.0):
    programs, corrections = programs
    detune(monkeypatch, dict(zip(PAIR, offsets)), conditional)
    rng = np.random.default_rng(0)
    contrast = expected_contrast(READOUT, READOUT)
    counts = {
        PAIR[target]: [sample(c, PAIR, (PAIR[1 - target], PAIR[target]), rng) for c in scan]
        for target, scan in programs.items()
    }
    directions = {q: assess_direction(c, contrast) for q, c in counts.items()}
    return assess_pair(PAIR, directions, corrections), counts


def excited_fraction(counts, control):
    ones = counts[f"{control} 1"]
    return ones / (ones + counts[f"{control} 0"])


def test_calibrated_gate_passes(programs, monkeypatch):
    report, _ = measure(programs, monkeypatch)
    assert report["passed"], report
    assert report["phase_infidelity"] < 0.005
    for direction in report["directions"].values():
        assert direction["conditional_phase_sigma_degrees"] < 2.5
        assert direction["contrast"] == pytest.approx(direction["expected_contrast"], abs=0.05)


@pytest.mark.parametrize("offsets", [(45, 0), (0, -45), (30, 20)])
def test_wrong_phase_corrections(programs, monkeypatch, offsets):
    """The error is attributed to its qubit, with sign, and the correction is found."""
    offsets = [math.radians(v) for v in offsets]
    report, counts = measure(programs, monkeypatch, offsets=offsets)
    assert not report["passed"]
    for qubit, offset in zip(PAIR, offsets):
        direction = report["directions"][qubit]
        assert direction["target_phase_error_degrees"] == pytest.approx(
            math.degrees(offset), abs=6
        )
        assert direction["passed"] == (offset == 0)
        error = report["suggested_phase_corrections"][qubit] - (programs[1][qubit] + offset)
        assert abs(math.remainder(error, 2 * math.pi)) < math.radians(6)
        # the former criterion accepted it
        assert excited_fraction(counts[qubit][0], 0) < 0.30
        assert excited_fraction(counts[qubit][0], 1) > 0.60


@pytest.mark.parametrize("error", [-40, 40, 90])
def test_wrong_conditional_phase(programs, monkeypatch, error):
    """Readout errors of the control do not bias it, even far from the ideal phase."""
    report, _ = measure(programs, monkeypatch, conditional=math.radians(error))
    assert report["conditional_phase_error_degrees"] == pytest.approx(error, abs=8)
    for direction in report["directions"].values():
        assert "the conditional phase is wrong" in direction["failures"]


def _counts(amplitudes):
    return [
        {f"{x} {bit}": round(SHOTS / 2 * (0.5 + (bit - 0.5) * (2 * x - 1) * a * math.cos(phase)))
         for x, a in enumerate(amplitudes) for bit in (0, 1)}
        for phase in SCAN_PHASES
    ]


def test_lost_contrast_is_reported():
    assert assess_direction(_counts((0.9, 0.9)), (0.9, 0.9))["passed"]
    report = assess_direction(_counts((0.9, 0.7)), (0.9, 0.9))
    assert [f.split(" (")[0] for f in report["failures"]] == ["the contrast is low"]


def test_no_oscillation_never_passes():
    report = assess_direction(_counts((0, 0)), (0.9, 0.9))
    assert not report["passed"]
    assert any("not determined" in failure for failure in report["failures"])


def test_script_measures_every_pair(tmp_path, monkeypatch, capsys):
    """The hardware mode of the script, on a simulated device with a wrong q4-q9."""
    detune(monkeypatch, {"q9": math.radians(35)}, 0.0)
    rng = np.random.default_rng(1)
    executed = []

    def execute(circuit, nshots):
        compiled = instance.prepare_circuit(circuit, nshots=nshots, preflight=False).compiled
        names = {g.register_name: script.PLACEMENT[g.qubits[0]] for g in circuit.measurements}
        pair = names["control"], names["target"]
        executed.append(pair)
        counts = sample(compiled, script.PLACEMENT, pair, rng)

        def joint_frequencies(registers):
            assert registers == ("control", "target")
            return counts
        return SimpleNamespace(joint_frequencies=joint_frequencies)

    instance = QbloxBackend(configuration_path=script.CONFIG,
                            physical_qubits=script.PLACEMENT)
    verification = {"passed": True, "ground_reference_zero_fraction": READOUT[0],
                    "x_reference_one_fraction": READOUT[1]}
    root = tmp_path / "repository"
    for module in (script, conditional_script):
        monkeypatch.setattr(module, "ROOT", root)
    monkeypatch.setattr(script, "branch_guard", lambda: None)
    monkeypatch.setattr(script, "slurm_guard", lambda: ("7", "test"))
    monkeypatch.setattr(script.subprocess, "check_output", lambda *a, **k: "commit\n")
    monkeypatch.setattr(script.qibo, "set_backend", lambda *a, **k: None)
    monkeypatch.setattr(script.qibo, "get_backend", lambda: instance)
    monkeypatch.setattr(script, "stable_readout_session", nullcontext)
    monkeypatch.setattr(script, "calibrate_readout", lambda b: {
        q: {"verification": verification} for q in script.PLACEMENT})
    monkeypatch.setattr("qibo.Circuit.__call__", lambda self, nshots: execute(self, nshots))
    monkeypatch.setattr(instance, "prepare_circuit", _without_preflight(instance))
    monkeypatch.setattr(sys, "argv", ["validate_sinq9_pairs.py", "--run"])
    root.mkdir()
    with pytest.raises(RuntimeError, match="out of tolerance: q4-q9$"):
        script.main()
    assert len(executed) == 12
    record = json.loads((tmp_path / "offline_checks/sinq9_pair_validation_7.json").read_text())
    assert record["pairs"]["q3-q4"]["passed"]
    report = record["pairs"]["q4-q9"]["directions"]["q9"]
    assert report["target_phase_error_degrees"] == pytest.approx(35, abs=6)
    conditional_script.check_pair_record(7, "tgate")
    with pytest.raises(RuntimeError, match="Pair screen failed: q4-q9"):
        conditional_script.check_pair_record(7, "quantum")


def _without_preflight(instance):
    prepare = instance.prepare_circuit
    return lambda circuit, nshots, preflight: prepare(circuit, nshots=nshots, preflight=False)


@pytest.mark.parametrize("angle", np.linspace(-3, 3, 7))
def test_fit_and_uncertainty(angle):
    rng = np.random.default_rng(5)
    p = 0.48 - 0.4 * np.cos(np.array(SCAN_PHASES) + angle)
    fits = [fit_phase(SCAN_PHASES, rng.binomial(SHOTS, p), SHOTS) for _ in range(300)]
    errors = [math.remainder(f["angle"] - angle, 2 * math.pi) for f in fits]
    assert np.mean(errors) == pytest.approx(0, abs=0.005)
    assert np.std(errors) == pytest.approx(np.mean([f["sigma"] for f in fits]), rel=0.2)


def test_fit_validation():
    with pytest.raises(ValueError, match="at least 3"):
        fit_phase([0, 1], [1, 2], 10)
    with pytest.raises(ValueError, match="determine"):
        fit_phase([0, math.pi] * 2, [1, 2, 3, 4], 10)
    with pytest.raises(ValueError, match="Counts"):
        fit_phase(SCAN_PHASES, [11] * 3, 10)


def test_phase_infidelity():
    assert phase_infidelity(0, 0, 0) == pytest.approx(0)
    assert phase_infidelity(0, 0, 10) == pytest.approx(0.0046, abs=1e-4)
    assert phase_infidelity(0, 0, 180) == pytest.approx(0.6)
