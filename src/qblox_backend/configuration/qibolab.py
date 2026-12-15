"""Convert the pinned sinq9 QiboLab data to this branch's QRC configuration.

The source platform.py is parsed as data, never imported or executed. Only the two
Two candidate CZ pairs are enabled; the other entries in the source
file are retained for provenance, not treated as validated gates.
"""

import ast
import hashlib
import json
import math
import os
from pathlib import Path

from qblox_compiler.configuration import PlatformConfig

SOURCE = "source"
SOURCE_HASHES = {
    "platform.py": "cc61d67225944da343dc8203afa14956ea094e1a381bc3e57f69985e63c7ebdd",
    "parameters.json": "e003a0eb49475aad793292b0ac1dcc16c0b2029af20ac98a6c2562626de3522e",
    "calibration.json": "383b8fbe587365902c1764bd0fc8b01298fb10d4818223e4c7fc5aef8d4ced3c",
}
ENABLED_CZ_PAIRS = ("q3-q4", "q4-q5", "q5-q6", "q6-q7", "q4-q9")
QCM_OFFSET_SCALE = 2.5  # Source QiboLab QCM_NORMALIZED_DC_OFFSET_TO_VOLTS
# QRC probe outputs bypass predistortion delay compensation. Installed QiboLab
# passes QRC channels as uncompensated to qblox.utils.time_of_flights. The
# source acquisition delay is therefore the complete QRC time of flight.
FILTER_DELAY_NS = 0


def _literal_assignments(path: Path) -> dict:
    tree = ast.parse(path.read_text(), filename=str(path))
    wanted = {"FLUX_LINES", "QRC", "channel_delays", "DEFAULT_ADDRESS"}
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name) and target.id in wanted:
            out[target.id] = ast.literal_eval(node.value)
    if set(out) != wanted:
        raise ValueError(f"Pinned platform.py is missing literal mappings: {wanted - set(out)}")
    return out


def _pulse(gate, channel, kind="pulse"):
    if len(gate) != 1 or gate[0][0] != channel or gate[0][1].get("kind") != kind:
        raise ValueError(f"Expected exactly one {kind} on {channel}")
    return gate[0][1]


def _integer_ns(value, label):
    number = float(value)
    rounded = round(number)
    if not math.isfinite(number) or abs(number - rounded) > 1e-8 or rounded < 0:
        raise ValueError(f"{label} must be a nonnegative integer number of ns: {value}")
    return rounded


def _cz_sequence(pair, operations):
    if operations is None:
        raise ValueError(f"{pair}: CZ sequence is absent")
    channels = {}
    for channel, event in operations:
        channels.setdefault(channel, []).append(event)
    a, b = pair.split("-")
    # The flux leg is specified by each calibrated sequence. Keep the mapping
    # explicit: pair order alone would misroute q4-q9 and q5-q6.
    qubit_flux_leg = {
        "q3-q4": "q4", "q4-q5": "q4", "q5-q6": "q6",
        "q6-q7": "q6", "q4-q9": "q4",
    }[pair]
    flux_channels = [f"{qubit_flux_leg}/flux", f"coupler_tc{a[1:]}_{b[1:]}/flux"]
    drive_channels = [f"{a}/drive", f"{b}/drive"]
    if set(channels) != set(flux_channels + drive_channels):
        raise ValueError(f"{pair}: CZ channels differ from the pinned qubit/coupler layout")
    components = []
    for channel in flux_channels:
        events = channels[channel]
        if [e.get("kind") for e in events] != ["delay", "pulse", "delay"]:
            raise ValueError(f"{pair}: unsupported flux sequence on {channel}")
        pulse = events[1]
        if pulse.get("envelope") != {"kind": "rectangular"} or pulse.get("chirp") is not None or pulse.get("relative_phase") != 0:
            raise ValueError(f"{pair}: unsupported flux pulse shape on {channel}")
        components.append({
            "flux_line": channel.removesuffix("/flux"),
            "amplitude": pulse["amplitude"],
            "leading_idle": _integer_ns(events[0]["duration"], channel),
            "pulse_duration": _integer_ns(pulse["duration"], channel),
            "trailing_idle": _integer_ns(events[2]["duration"], channel),
        })
    total = sum(components[0][k] for k in ("leading_idle", "pulse_duration", "trailing_idle"))
    corrections = {}
    for channel in drive_channels:
        events = channels[channel]
        if [e.get("kind") for e in events] != ["virtualz", "delay"]:
            raise ValueError(f"{pair}: unsupported drive correction on {channel}")
        if _integer_ns(events[1]["duration"], channel) != total:
            raise ValueError(f"{pair}: drive idle and flux sequence durations differ")
        corrections[channel.split("/")[0]] = events[0]["phase"]
    return {"qubits": (a, b), "components": components, "phase_corrections": corrections}


def load_qibolab(directory: Path) -> PlatformConfig:
    directory = Path(directory)
    source = directory / SOURCE
    for name, expected in SOURCE_HASHES.items():
        actual = hashlib.sha256((source / name).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Pinned sinq9 snapshot changed: {name}; reconcile and pin a new source commit")
    parameters = json.loads((source / "parameters.json").read_text())
    layout = _literal_assignments(source / "platform.py")
    configs = parameters["configs"]
    native = parameters["native_gates"]
    if layout["channel_delays"] != {"q2/flux": -3}:
        raise ValueError("Unexpected QiboLab channel delays; explicit timing reconciliation required")

    modules = {}
    drive_ports, readout_ports, flux_ports = {}, {}, {}
    for slot, ports in layout["QRC"].items():
        module = modules[int(slot)] = {"kind": "qrc", "outputs": {}, "inputs": {}, "offsets": {},
                                      "output_filters": {}, "delay_compensation_ports": []}
        for port, names in ports.items():
            if port == "io1":
                for name in names:
                    if name in readout_ports:
                        raise ValueError(f"Duplicate readout mapping for {name}")
                    readout_ports[name] = (int(slot), 1)
                lo_key = f"qrc{slot}/out0_in0"
                module["inputs"][1] = {"attenuation": 0.0}
                module["outputs"][1] = {"lo_frequency": configs[lo_key]["frequency"], "attenuation": -configs[lo_key]["power"]}
            else:
                if len(names) != 1 or names[0] in drive_ports:
                    raise ValueError(f"Invalid or duplicate drive mapping in slot {slot}, port {port}")
                name = names[0]
                drive_ports[name] = (int(slot), int(port))
                lo_key = f"qrc{slot}/out{int(port) - 1}"
                module["outputs"][int(port)] = {"lo_frequency": configs[lo_key]["frequency"], "attenuation": -configs[lo_key]["power"]}
                # The source QiboLab setup leaves QRC drive filters bypassed.
                # Enabling all five delay-compensation stages shifts the drive
                # pulse relative to readout and spoils the calibrated X gates.

    for slot, ports in layout["FLUX_LINES"].items():
        module = modules[int(slot)] = {"kind": "qcm", "outputs": {}, "inputs": {}, "offsets": {},
                                      "output_filters": {}, "delay_compensation_ports": []}
        for port, element in ports.items():
            name = f"coupler_{element}" if element.startswith("tc") else element
            key = f"{name}/flux"
            dc = configs[key]
            if dc.get("kind") != "dc":
                raise ValueError(f"Expected DC configuration for {key}")
            flux_ports[name] = (int(slot), int(port))
            module["offsets"][int(port)] = dc["offset"] * QCM_OFFSET_SCALE
            module["output_filters"][int(port)] = dc["filters"]
            module["delay_compensation_ports"].append(int(port))

    source_names = set(native["single_qubit"])
    if source_names != set(drive_ports) or source_names != set(readout_ports):
        raise ValueError("QiboLab source has incomplete qubit drive/readout mapping")
    # q10 has a wired channel but no calibrated RX90 in the pinned source.
    # Do not invent a half-pi pulse or expose q10 as a runnable qubit.
    incomplete = {name for name in source_names
                  if any(native["single_qubit"][name].get(gate) is None
                         for gate in ("RX", "RX90", "MZ"))}
    if incomplete != {"q10"}:
        raise ValueError(f"Unexpected incomplete single-qubit calibrations: {sorted(incomplete)}")
    names = source_names - incomplete
    qubits = {}
    for name in sorted(names):
        gates = native["single_qubit"][name]
        pi = _pulse(gates["RX"], f"{name}/drive")
        half = _pulse(gates["RX90"], f"{name}/drive")
        for label, pulse in (("RX", pi), ("RX90", half)):
            if pulse.get("envelope", {}).get("kind") != "drag" or pulse.get("chirp") is not None or pulse.get("relative_phase") != 0:
                raise ValueError(f"{name} {label}: unsupported drive pulse")
        readout = gates["MZ"]
        if len(readout) != 1 or readout[0][0] != f"{name}/acquisition" or readout[0][1].get("kind") != "readout":
            raise ValueError(f"{name}: unsupported MZ operation")
        mz = readout[0][1]
        probe = mz["probe"]
        acq = mz["acquisition"]
        if probe.get("envelope") != {"kind": "rectangular"} or probe.get("chirp") is not None or probe.get("relative_phase") != 0:
            raise ValueError(f"{name}: unsupported readout probe")
        if _integer_ns(probe["duration"], name) != _integer_ns(acq["duration"], name):
            raise ValueError(f"{name}: readout and acquisition durations differ")
        dslot, dport = drive_ports[name]
        rslot, rport = readout_ports[name]
        acfg = configs[f"{name}/acquisition"]
        qubits[name] = {
            "drive": {"slot": dslot, "port": dport, "frequency": configs[f"{name}/drive"]["frequency"],
                      "pi_amplitude": pi["amplitude"], "duration": _integer_ns(pi["duration"], name),
                      "rel_sigma": pi["envelope"]["rel_sigma"], "drag_beta": pi["envelope"]["beta"],
                      "pi_half_amplitude": half["amplitude"], "pi_half_duration": _integer_ns(half["duration"], name),
                      "pi_half_rel_sigma": half["envelope"]["rel_sigma"], "pi_half_drag_beta": half["envelope"]["beta"],
                      "waveform": "qibolab_drag"},
            "readout": {"slot": rslot, "port": rport, "frequency": configs[f"{name}/probe"]["frequency"],
                        "amplitude": probe["amplitude"], "duration": _integer_ns(probe["duration"], name),
                        "integration_length": _integer_ns(acq["duration"], name),
                        "time_of_flight": _integer_ns(max(acfg["delay"], 4) + FILTER_DELAY_NS, name),
                        "threshold": acfg["threshold"], "rotation": acfg["iq_angle"]},
            "flux": {"slot": flux_ports[name][0], "port": flux_ports[name][1]} if name in flux_ports else None,
        }

    cz = []
    for pair in ENABLED_CZ_PAIRS:
        cz.append(_cz_sequence(pair, native["two_qubit"][pair]["CZ"]))
    return PlatformConfig.model_validate({
        "name": "cluster0", "address": os.environ.get("QRC_CLUSTER_IP", layout["DEFAULT_ADDRESS"]),
        "modules": modules, "qubits": qubits,
        "flux_lines": {name: {"slot": slot, "port": port} for name, (slot, port) in flux_ports.items()},
        "cz": cz, "timing": {
            "relaxation_time": _integer_ns(parameters["settings"]["relaxation_time"], "relaxation_time"),
            # Installed QiboLab aligns QRC (170 ns output latency) with QCM
            # flux (110 ns path plus 340 ns filter delay): 450 - 170 = 280 ns.
            "qrc_qcm_output_alignment": 280,
        },
    })
