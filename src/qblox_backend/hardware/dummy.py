"""Vendor dummy Cluster used only for offline assembly/preflight."""

import uuid

from qblox_compiler.configuration import PlatformConfig

def dummy_cluster(platform: PlatformConfig):
    """A ``qblox-instruments`` dummy cluster with the platform modules, for preflight.

    It assembles programs and validates parameters; it is not connected to hardware.
    Close it after use.
    """
    from qblox_instruments import Cluster, ClusterType

    kinds = {"qrc": ClusterType.CLUSTER_QRC, "qcm": ClusterType.CLUSTER_QCM}
    return Cluster(
        f"qblox_backend_dummy_{uuid.uuid4().hex[:8]}",
        dummy_cfg={slot: kinds[module.kind] for slot, module in platform.modules.items()},
    )
