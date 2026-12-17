"""Pinned sinq9 configuration for compiler execution/emulation tests."""
import pytest
from fixtures import PLATFORM
from qblox_backend.configuration import load_platform
from qblox_compiler import schedule

PLACEMENT = ("q3", "q4", "q9", "q1", "q2")
QRC_SLOT = 5
QRC_SLOTS = {2, 5}


def lab_config():
    return load_platform(PLATFORM)


def placed_schedule(config, program):
    try:
        return schedule.schedule(config, program, list(PLACEMENT[:program.nqubits]))
    except ValueError as error:
        if "No CZ calibrated" in str(error):
            pytest.skip(f"Pending real two-qubit calibration: {error}")
        raise
