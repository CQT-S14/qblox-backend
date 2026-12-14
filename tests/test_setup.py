"""Configuration lookup and backend construction; nothing connects to a cluster."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import qibo

from fixtures import PLATFORM, PLATFORMS, RestoreGlobal, backend
from qblox_backend import MetaBackend, QbloxBackend
from qblox_backend.configuration import PLATFORMS_VARIABLE, load_platform, resolve_configuration_path


class ConfigurationTests(unittest.TestCase):
    def test_exactly_one_source(self):
        for kwargs in ({}, {"platform": PLATFORM.name, "configuration_path": PLATFORM}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                resolve_configuration_path(**kwargs)

    def test_named_platform_needs_the_variable(self):
        with patch.dict(os.environ, {PLATFORMS_VARIABLE: ""}), self.assertRaises(RuntimeError):
            resolve_configuration_path(platform=PLATFORM.name)

    def test_named_platform(self):
        with patch.dict(os.environ, {PLATFORMS_VARIABLE: str(PLATFORMS)}):
            self.assertEqual(resolve_configuration_path(platform=PLATFORM.name), PLATFORM.resolve())
            with self.assertRaises(FileNotFoundError):
                resolve_configuration_path(platform="absent")
        for name in ("", ".", "..", "a/b", "a\\b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                resolve_configuration_path(platform=name)
        with self.assertRaises(TypeError):
            resolve_configuration_path(platform=3)

    def test_missing_platform_file(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(FileNotFoundError):
            load_platform(Path(folder))

    def test_platform_file_is_read_only(self):
        names = ("platform.py", "parameters.json", "calibration.json")
        before = {name: (PLATFORM / "source" / name).read_bytes() for name in names}
        backend(("q2", "q1"))
        self.assertEqual({name: (PLATFORM / "source" / name).read_bytes() for name in names}, before)


class ConstructionTests(RestoreGlobal, unittest.TestCase):
    def test_physical_qubits_validation(self):
        for value, error in (("q2", TypeError), (5, TypeError), ((), ValueError),
                             (("q2", " "), ValueError), (("q2", "q2"), ValueError),
                             (("q2", "q999"), ValueError)):
            with self.subTest(value=value), self.assertRaises(error):
                backend(value)

    def test_target_validation(self):
        with self.assertRaises(ValueError):
            backend(target="hardware")
        self.assertIsNone(backend(target="cluster")._runner._cluster)

    def test_construction_opens_no_connection(self):
        """Even for the cluster target, constructing the backend does not connect."""
        with patch("qblox_instruments.Cluster", side_effect=AssertionError("connected")):
            instance = QbloxBackend(configuration_path=PLATFORM, physical_qubits=("q2",), target="cluster")
        self.assertEqual(instance.configuration.address, "192.168.0.80")
        self.assertIsNone(instance._runner._cluster)

    def test_attributes_and_capabilities(self):
        instance = backend(("q1", "q2"))
        self.assertEqual(instance.name, "qblox-backend")
        self.assertEqual(instance.physical_qubits, ("q1", "q2"))
        self.assertEqual(set(instance.qubits), {"q1", "q2", "q3", "q4", "q5", "q6", "q7", "q9"})
        self.assertTrue(instance.supports_circuit_control_flow)
        self.assertTrue(instance.handles_circuit_transpilation)
        self.assertEqual(instance.target, "emulator")

    def test_qibo_entry_point(self):
        with patch.dict(os.environ, {PLATFORMS_VARIABLE: str(PLATFORMS)}):
            qibo.set_backend("qblox-backend", platform=PLATFORM.name, physical_qubits=("q5",))
        selected = qibo.get_backend()
        self.assertIsInstance(selected, QbloxBackend)
        self.assertEqual(selected.physical_qubits, ("q5",))
        self.assertEqual(MetaBackend.list_available(), {"qblox-backend": True})


if __name__ == "__main__":
    unittest.main()
