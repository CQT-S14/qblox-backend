"""Qibo discovery entry point for the Qblox QRC route (bundled compiler)."""

from .backend import QbloxBackend

__all__ = ["MetaBackend", "QbloxBackend"]

__version__ = "0.0.1.dev0"


class MetaBackend:
    """Load only our QRC backend; no QiboLab platform backend is exposed."""

    @staticmethod
    def load(*, physical_qubits, platform=None, configuration_path=None,
             target="emulator", output_dir=None, seed=None, cluster=None):
        return QbloxBackend(
            platform=platform,
            configuration_path=configuration_path,
            physical_qubits=physical_qubits,
            target=target,
            output_dir=output_dir,
            seed=seed,
            cluster=cluster,
        )

    @staticmethod
    def list_available():
        """Report the implementation, not cluster availability or readiness."""
        return {"qblox-backend": True}
