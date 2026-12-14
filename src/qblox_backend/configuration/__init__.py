"""Load the pinned Paul sinq9 QRC configuration without importing QiboLab."""

import os
from pathlib import Path

PLATFORMS_VARIABLE = "QBLOX_BACKEND_PLATFORMS"
"""Environment variable naming the parent directory of the platform configurations."""


def resolve_configuration_path(*, platform=None, configuration_path=None):
    """Resolve the Paul sinq9 source directory explicitly."""
    if (platform is None) == (configuration_path is None):
        raise ValueError("Supply exactly one of platform or configuration_path")
    if configuration_path is not None:
        return Path(configuration_path).expanduser().resolve()
    if not isinstance(platform, str):
        raise TypeError("platform must be a string naming a QRC configuration")
    if not platform.strip() or platform in {".", ".."} or "/" in platform or "\\" in platform:
        raise ValueError("platform must be a single configuration-folder name, such as 'qibolab'")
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


def load_platform(configuration_path: Path):
    """Convert the pinned QiboLab source data without executing its Python module."""
    from .qibolab import load_qibolab

    directory = Path(configuration_path)
    required = [directory / "source" / name for name in
                ("platform.py", "parameters.json", "calibration.json")]
    if not all(path.is_file() for path in required):
        raise FileNotFoundError(f"Expected Paul sinq9 source files under {directory / 'source'}")
    return load_qibolab(directory)


