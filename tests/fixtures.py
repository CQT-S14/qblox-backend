"""Shared test helpers: Carlo configuration and Qibo global-state restoration."""

from collections import Counter
from pathlib import Path
import os

from qibo.backends import _Global

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = Path(os.environ.get("QBLOX_TEST_CONFIG", ROOT / "tmp_config_sources/carlo_config_files")).resolve()
PLATFORMS = PLATFORM.parent


def backend(physical_qubits=("q2",), **kwargs):
    from qblox_backend import QbloxBackend

    return QbloxBackend(configuration_path=PLATFORM, physical_qubits=physical_qubits, **kwargs)


class RestoreGlobal:
    """Mixin restoring Qibo's global backend and transpiler after each test."""

    def setUp(self):
        self.previous = _Global._backend, _Global._transpiler

    def tearDown(self):
        _Global._backend, _Global._transpiler = self.previous


def total_variation(a: Counter, b: Counter) -> float:
    na, nb = sum(a.values()), sum(b.values())
    return 0.5 * sum(abs(a[k] / na - b[k] / nb) for k in set(a) | set(b))
