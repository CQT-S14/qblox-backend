"""Actual Carlo configuration for all compiler execution/emulation tests."""
import pytest
from fixtures import PLATFORM
from qblox_backend.configuration import load_platform
from qblox_compiler import schedule

PLACEMENT = ("q1", "q2", "q5", "q6", "q7")  # Explicit test placement on the wired chain.
QRC_SLOT = 5
QRC_SLOTS = {2, 5}


def lab_config():
    if not (PLATFORM / "dut_config_garnet.yaml").is_file():
        pytest.skip("Supply Carlo's configuration pair (or QBLOX_TEST_CONFIG); no placeholder fallback")
    return load_platform(PLATFORM)


def placed_schedule(config, program):
    try:
        return schedule.schedule(config, program, list(PLACEMENT[:program.nqubits]))
    except ValueError as error:
        if "No CZ calibrated" in str(error):
            pytest.skip(f"Pending real two-qubit calibration: {error}")
        raise
