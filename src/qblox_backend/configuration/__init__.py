"""Load a QRC platform configuration and create clusters only when asked to."""

import os
from pathlib import Path

from qblox_compiler.configuration import PlatformConfig

PLATFORMS_VARIABLE = "QBLOX_BACKEND_PLATFORMS"
"""Environment variable naming the parent directory of the platform configurations."""
PLATFORM_FILE = "platform.json"
"""File of a configuration directory describing the cluster, qubits and calibration."""


def resolve_configuration_path(*, platform=None, configuration_path=None):
    """Resolve a named QRC configuration directory; this never loads a QiboLab Platform."""
    if (platform is None) == (configuration_path is None):
        raise ValueError("Supply exactly one of platform or configuration_path")
    if configuration_path is not None:
        return Path(configuration_path).expanduser().resolve()
    if not isinstance(platform, str):
        raise TypeError("platform must be a string naming a QRC configuration")
    if not platform.strip() or platform in {".", ".."} or "/" in platform or "\\" in platform:
        raise ValueError("platform must be a single configuration-folder name, such as 'carlo_config_files'")
    root = os.environ.get(PLATFORMS_VARIABLE)
    if root is None or not root.strip():
        raise RuntimeError(
            f"{PLATFORMS_VARIABLE} is not set; set it to the parent directory of "
            "your QRC configurations, or provide configuration_path instead"
        )
    path = (Path(root).expanduser() / platform).resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"QRC platform {platform!r} was not found at {path}")
    return path


def load_platform(configuration_path: Path) -> PlatformConfig:
    """Read either the internal model or Carlo's source pair without modifying files."""
    from .garnet import DUT_FILE, HARDWARE_FILE, load_garnet

    path = Path(configuration_path) / PLATFORM_FILE
    garnet = [Path(configuration_path) / name for name in (DUT_FILE, HARDWARE_FILE)]
    if path.is_file() and any(p.exists() for p in garnet):
        raise ValueError("Choose a configuration directory with platform.json OR the Garnet source pair, not both")
    if any(p.exists() for p in garnet):
        for source in garnet:
            if not source.is_file():
                raise FileNotFoundError(f"Required Garnet source file is missing: {source}")
        return load_garnet(Path(configuration_path))
    if not path.is_file():
        raise FileNotFoundError(f"Required QRC configuration file is missing: {path}")
    return PlatformConfig.load(path)


