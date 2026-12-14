"""Qibo circuit execution through the bundled compiler on a Qblox QRC cluster."""

from collections.abc import Sequence
from numbers import Integral
from pathlib import Path
import sys
import warnings

from qibo.backends import NumpyBackend

from .configuration import load_platform, resolve_configuration_path

TARGETS = ("emulator", "cluster")


class QbloxBackend(NumpyBackend):
    """Configure the QRC route without opening a cluster connection.

    NumPy supplies classical array helpers; circuit execution delegates to the bundled compiler.

    Args:
        platform: Configuration-folder name under QBLOX_BACKEND_PLATFORMS.
        configuration_path: Explicit directory, as an alternative to platform.
        physical_qubits: Physical names in logical-wire order, e.g. ("q1", "q2").
        target: ``"emulator"`` (default: nothing leaves the computer) or
            ``"cluster"`` (the cluster at the platform address).
        output_dir: If given, every execution writes there the files the cluster
            receives (Q1ASM, sequences, settings, readable schedule, OpenQASM 3).
        seed: Seed of the emulator.
        cluster: An existing ``qblox_instruments.Cluster``, for ``target="cluster"``.
    """

    def __init__(self, *, physical_qubits, platform=None, configuration_path=None,
                 target="emulator", output_dir=None, seed=None, cluster=None):
        if Path(sys.prefix).name != ".venv_2qgates":
            raise RuntimeError(
                "sinq9 calibration branch requires its dedicated .venv_2qgates environment"
            )
        if isinstance(physical_qubits, (str, bytes)) or not isinstance(
            physical_qubits, Sequence
        ):
            raise TypeError("physical_qubits must be a sequence of physical qubit names")
        names = tuple(physical_qubits)
        if not names or any(not isinstance(name, str) or not name.strip() for name in names):
            raise ValueError("physical_qubits must contain nonempty physical qubit names")
        if len(set(names)) != len(names):
            raise ValueError("physical_qubits must not contain duplicate names")
        if target not in TARGETS:
            raise ValueError(f"target must be one of {TARGETS}, not {target!r}")

        super().__init__()
        if not hasattr(self, "supports_circuit_control_flow"):
            warnings.warn(
                "This Qibo has no circuit-level backend dispatch (CQT-qibo branch "
                "eo-qm-backend): it rejects IfElse/Switch circuits on this backend.",
                stacklevel=2,
            )
        self.name = "qblox-backend"
        self.supports_circuit_control_flow = True
        self.handles_circuit_transpilation = True
        self.configuration_path = resolve_configuration_path(
            platform=platform, configuration_path=configuration_path,
        )
        self.platform = platform
        self.configuration = load_platform(self.configuration_path)
        missing = [name for name in names if name not in self.configuration.qubits]
        if missing:
            raise ValueError(f"Physical qubits absent from the QRC platform: {missing}")
        if target == "cluster" and self.configuration.address is None and cluster is None:
            raise ValueError("target='cluster' needs a platform address or a cluster")
        self.target = target
        self.output_dir = None if output_dir is None else Path(output_dir)
        self.seed = seed
        self._physical_qubits = names
        self._verified_readout: set[str] = set()
        self._ssro_capture = False
        from .hardware import HardwareRunner

        # connects lazily, at the first execution on the cluster
        self._runner = HardwareRunner(self.configuration, cluster)

    @property
    def physical_qubits(self):
        """User-supplied names; position i specifies logical qubit i."""
        return self._physical_qubits

    @property
    def qubits(self):
        """All physical qubit names of the platform."""
        return list(self.configuration.qubits)

    def prepare_circuit(self, circuit, *, nshots=1000, preflight=True):
        """Return inspectable conversion/scheduling/Q1ASM stages without execution.

        ``nshots`` is part of the programs (shot loop, acquisition bins).
        ``preflight`` assembles and runs the programs on a dummy cluster.
        """
        from .pipeline import prepare_circuit

        return prepare_circuit(self, circuit, nshots=nshots, preflight=preflight)

    def set_readout_discriminator(self, qubit, *, rotation_degrees, integrated_threshold):
        """Apply measured readout settings in memory for subsequent compilations.

        ``integrated_threshold`` uses the SDK-returned integrated I/Q units,
        before division by integration length. No YAML files are modified.
        The updated model is also used when hardware execution resets/configures
        the Cluster, so the override is not lost at the next execution.
        """
        import math

        if qubit not in self.configuration.qubits:
            raise ValueError(f"Unknown physical qubit: {qubit}")
        rotation = float(rotation_degrees)
        threshold = float(integrated_threshold)
        if not math.isfinite(rotation) or not math.isfinite(threshold):
            raise ValueError("Readout rotation and threshold must be finite")
        payload = self.configuration.model_dump()
        readout = payload["qubits"][qubit]["readout"]
        readout["rotation"] = math.radians(rotation % 360)
        readout["threshold"] = threshold / readout["integration_length"]
        updated = type(self.configuration).model_validate(payload)
        self.configuration = updated
        self._runner.config = updated
        self._verified_readout.discard(qubit)

    def mark_readout_verified(self, qubit):
        """Permit circuit execution after fresh hardware verification of this qubit."""
        if qubit not in self.physical_qubits:
            raise ValueError(f"Qubit {qubit} is outside the current placement")
        self._verified_readout.add(qubit)

    def execute_circuit(self, circuit, initial_state=None, nshots=1000):
        """Prepare and execute one circuit, retaining final and feedback outcomes."""
        if self.target == "cluster" and not self._ssro_capture:
            from qibo import gates

            measured = {self.physical_qubits[q] for gate in circuit.queue
                        if isinstance(gate, gates.M) for q in gate.target_qubits}
            missing = measured - self._verified_readout
            if missing:
                raise RuntimeError(
                    "Fresh SSRO verification is required before hardware execution for "
                    + ", ".join(sorted(missing))
                )
        if initial_state is not None:
            raise ValueError("QRC execution does not accept simulator initial_state; prepare it with gates")
        if isinstance(nshots, bool) or not isinstance(nshots, Integral) or nshots <= 0:
            raise ValueError("nshots must be a positive integer")
        if getattr(circuit, "compiled", None):
            raise ValueError("QRC execution requires an uncompiled Qibo circuit")
        prepared = self.prepare_circuit(circuit, nshots=int(nshots))
        result = self._execute_prepared(prepared)
        circuit._final_state = result
        return result

    def _execute_prepared(self, prepared):
        from .emulator import simulate

        from .results import decode_result

        files = prepared.write(self.output_dir) if self.output_dir is not None else []
        if self.target == "emulator":
            events = simulate(
                prepared.schedule, self.configuration, nshots=prepared.nshots, seed=self.seed
            ).events
        else:
            events = self._runner.execute(prepared.compiled).events
        return decode_result(prepared, events, backend=self, target=self.target, files=files)

    def execute_circuits(self, circuits, initial_states=None, nshots=1000):
        raise NotImplementedError("Batch QRC circuit execution is not implemented yet")

    def execute_circuit_repeated(self, circuit, initial_state=None, nshots=1000):
        raise NotImplementedError("Repeated QRC circuit execution is not implemented yet")
