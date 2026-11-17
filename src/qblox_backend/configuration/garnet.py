"""Read Carlo's source files as data; no QiboLab or calibration script execution."""

import json
import math
import re
from pathlib import Path

import yaml

from qblox_compiler.configuration import PlatformConfig

DUT_FILE = "dut_config_garnet.yaml"
HARDWARE_FILE = "hw_config_garnet.json"
_PORT = re.compile(r"cluster\.module(\d+)\.(complex_output|complex_input|real_output)_(\d+)$")


class _DataLoader(yaml.SafeLoader):
    pass


def _tag(loader, tag, node):
    if tag not in {"QuantumDevice", "FluxTunableTransmonElement", "QbloxHardwareCompilationConfig", "numpy.ndarray"}:
        raise ValueError(f"Unsupported configuration YAML tag: !{tag}")
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)


_DataLoader.add_multi_constructor("!", _tag)


def _number(value, label):
    try:
        result = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"Missing or nonnumeric Garnet value: {label}") from error
    if not math.isfinite(result):
        raise ValueError(f"Non-finite Garnet value: {label}")
    return result


def _ns(value, label, *, on_grid=True):
    duration = _number(value, label) * 1e9
    nearest = round(duration)
    if not math.isclose(duration, nearest, rel_tol=0, abs_tol=1e-6):
        raise ValueError(f"{label} must convert to a whole number of ns; got {duration} ns")
    if on_grid and nearest % 4:
        raise ValueError(f"{label} must convert to a whole number of 4 ns steps; got {duration} ns")
    return nearest


def _signature(hardware):
    cluster = hardware["hardware_description"]["cluster"]
    options = hardware["hardware_options"]
    return {
        "address": cluster["ip"],
        "reference": cluster["ref"],
        "modules": {int(k): v["instrument_type"] for k, v in cluster["modules"].items()},
        "connections": {tuple(sorted(edge)) for edge in hardware["connectivity"]["graph"]},
        "lo": {k: _number(v["lo_freq"], k) for k, v in options["modulation_frequencies"].items()},
        "output_att": {k: _number(v, k) for k, v in options["output_att"].items()},
        "input_att": {k: _number(v, k) for k, v in options["input_att"].items()},
    }


def load_garnet(directory: Path) -> PlatformConfig:
    directory = Path(directory)
    with (directory / DUT_FILE).open() as handle:
        dut = yaml.load(handle, Loader=_DataLoader)
    hardware = json.loads((directory / HARDWARE_FILE).read_text())
    try:
        embedded, standalone = _signature(dut["hardware_config"]), _signature(hardware)
        differences = [name for name in embedded if embedded[name] != standalone[name]]
        if differences:
            raise ValueError("Garnet YAML/JSON hardware definitions disagree: " + ", ".join(differences))
        return _convert(directory, dut, hardware)
    except KeyError as error:
        raise ValueError(f"Missing required Garnet configuration field: {error}") from error


def _convert(directory, dut, hardware):
    description = hardware["hardware_description"]["cluster"]
    modules = {}
    for slot, definition in description["modules"].items():
        kind = definition["instrument_type"].lower()
        if kind not in {"qrc", "qcm"}:
            raise ValueError(f"Unsupported Garnet module {kind!r} in slot {slot}")
        modules[int(slot)] = {"kind": kind, "outputs": {}, "inputs": {}, "offsets": {}}

    # The connection graph may describe either endpoint first.
    wiring = {}
    for edge in hardware["connectivity"]["graph"]:
        if len(edge) != 2:
            raise ValueError(f"Invalid Garnet connection: {edge}")
        for device, element in (edge, edge[::-1]):
            match = _PORT.fullmatch(device)
            if match:
                slot, role, port = int(match[1]), match[2], int(match[3]) + 1
                key = (element, role)
                if key in wiring and wiring[key] != (slot, port):
                    raise ValueError(f"Ambiguous wiring for {element}: {role}")
                wiring[key] = slot, port
                break
        else:
            raise ValueError(f"Unrecognized Garnet connection: {edge}")

    options = hardware["hardware_options"]
    qubits, flux_lines, relaxation = {}, {}, []

    def assign(slot, role, port, value):
        current = modules[slot][role]
        if port in current and current[port] != value:
            raise ValueError(f"Conflicting shared-port settings: slot {slot}, {role} {port}")
        current[port] = value

    for name, element in dut["elements"].items():
        ports = element["ports"]
        flux = wiring.get((ports["flux"], "real_output"))
        if flux is not None:
            slot, port = flux
            flux_lines[name] = {"slot": slot, "port": port}
            assign(slot, "offsets", port, _number(element["flux_params"]["sweet_spot"], f"{name}.sweet_spot"))
        drive = wiring.get((ports["microwave"], "complex_output"))
        readout = wiring.get((ports["readout"], "complex_output"))
        if drive is None and readout is None:
            continue  # A coupler may have a flux line only, not drive/readout channels.
        if drive is None or readout is None:
            raise ValueError(f"Incomplete drive/readout wiring for {name}")
        if wiring.get((ports["readout"], "complex_input")) != readout:
            raise ValueError(f"Readout input/output pair does not match for {name}")
        drive_key = f"{ports['microwave']}-{name}.01"
        readout_key = f"{ports['readout']}-{name}.ro"
        ds, dp = drive
        rs, rp = readout
        for slot, port, key in ((ds, dp, drive_key), (rs, rp, readout_key)):
            assign(slot, "outputs", port, {
                "lo_frequency": _number(options["modulation_frequencies"][key]["lo_freq"], key),
                "attenuation": _number(options["output_att"][key], key),
            })
        assign(rs, "inputs", rp, {"attenuation": _number(options["input_att"][readout_key], readout_key)})
        rotation, measurement = element["rxy"], element["measure"]
        half_rotation = element.get("pi_half", {})
        half_amplitude = (
            _number(half_rotation["amp90"], f"{name}.pi_half.amp90")
            if "amp90" in half_rotation else None
        )
        if measurement["pulse_type"] != "SquarePulse" or measurement["acq_weight_type"] != "SSB":
            raise ValueError(f"Unsupported measurement waveform or integration weights for {name}")
        if any(measurement[k].get("data") for k in ("acq_weights_a", "acq_weights_b")):
            raise ValueError(f"Weighted integration is not supported for {name}")
        # Waveform samples have 1 ns resolution. Only instruction spacing must
        # follow the sequencer's 4 ns grid; scheduling adds trailing idle time.
        duration = _ns(rotation["duration"], f"{name}.rxy.duration", on_grid=False)
        ro_duration = _ns(measurement["pulse_duration"], f"{name}.measure.pulse_duration")
        integration = _ns(measurement["integration_time"], f"{name}.measure.integration_time")
        tof = _ns(measurement["acq_delay"], f"{name}.acq_delay")
        if min(duration, ro_duration, integration) <= 0:
            raise ValueError(f"Pulse and integration durations must be positive for {name}")
        qubits[name] = {
            "drive": {"slot": ds, "port": dp,
                "frequency": _number(element["clock_freqs"]["f01"], f"{name}.f01"),
                "pi_amplitude": _number(rotation["amp180"], f"{name}.amp180"),
                "pi_half_amplitude": half_amplitude,
                "duration": duration, "rel_sigma": 0.125,
                "drag_beta": _number(rotation["beta"], f"{name}.beta") * 1e9,
                "waveform": "carlo_drag"},
            "readout": {"slot": rs, "port": rp,
                "frequency": _number(element["clock_freqs"]["readout"], f"{name}.readout"),
                "amplitude": _number(measurement["pulse_amp"], f"{name}.pulse_amp"),
                "duration": ro_duration, "integration_length": integration,
                "time_of_flight": tof,
                # qblox-instruments 1.4.1 specifies 267 ns for QRC (146 is QRM).
                "nco_delay_compensation": tof - 267,
                "threshold": _number(measurement["acq_threshold"], f"{name}.acq_threshold"),
                "rotation": math.radians(_number(measurement["acq_rotation"], f"{name}.acq_rotation"))},
            "flux": flux_lines.get(name),
        }
        relaxation.append(_ns(element["reset"]["duration"], f"{name}.reset.duration"))

    if not qubits:
        raise ValueError("No completely wired qubits in Garnet configuration")
    if dut.get("edges"):
        raise ValueError("Garnet edges require explicit conversion; use two_qubit_gates.json for calibrated CZ definitions")
    # Optional future calibration: no gate or phase correction is invented today.
    extra = directory / "two_qubit_gates.json"
    cz = json.loads(extra.read_text())["cz"] if extra.is_file() else []
    return PlatformConfig.model_validate({
        "name": dut["name"], "address": description["ip"],
        "reference_source": description["ref"], "modules": modules,
        "qubits": qubits, "flux_lines": flux_lines, "cz": cz,
        # Defaults for feedback latency/spacing remain explicitly documented assumptions.
        "timing": {"relaxation_time": max(relaxation)},
    })
