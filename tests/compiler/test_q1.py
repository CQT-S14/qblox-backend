"""Generated Q1ASM: timing invariants, and execution on a qblox-instruments dummy."""

import re

import numpy as np
import pytest
from compiler_cases import qasm_examples
from platforms import QRC_SLOT, QRC_SLOTS, PLACEMENT, lab_config, placed_schedule

from qblox_compiler import q1, qasm, schedule
from qblox_backend.hardware import HardwareRunner

RT = re.compile(r"^\s*(play|acquire|wait|upd_param|latch_rst)\s+([^#]*)")


def shot_durations(program: str) -> tuple[int, list[tuple[int, int]]]:
    """Real-time duration of a shot (with all blocks taken), and, for every
    conditional block, its duration when executed and when skipped."""
    body = program.split("shot:")[1].split("add R1")[0]
    total, blocks = 0, []
    block = None  # [executed, skipped, count]
    state = "plain"
    for line in body.splitlines():
        if line.strip().startswith("set_cond"):
            args = [int(a) for a in line.split("#")[0].split()[1].split(",") if a]
            args = [
                int(x) for x in line.split("#")[0].replace("set_cond", "").split(",")
            ]
            if args[0] == 0:
                executed, skipped = block[0] + 4, block[1]
                blocks.append((executed, skipped))
                total += executed
                state, block = "plain", None
            elif state == "plain":
                state, block = "then", [0, 0]
            else:
                state = "else"
            continue
        m = RT.match(line)
        if not m:
            continue
        duration = int(m.group(2).split(",")[-1])
        if state == "plain":
            total += duration
        elif state == "then":
            block[0] += duration
            block[1] += 4
        else:  # the filler
            block[1] += duration
    return total, blocks


def compile_(source, nshots=10):
    platform = lab_config()
    sched = placed_schedule(platform, qasm.parse(source))
    return q1.generate(platform, sched, nshots)


SOURCES = qasm_examples() | {
    "reset": 'OPENQASM 3.0; include "stdgates.inc"; qubit q; bit c; h q; reset q; c = measure q;',
    "lanes": """OPENQASM 3.0; include "stdgates.inc";
        qubit[3] q; bit[2] b; bit[1] out; h q[0]; h q[1];
        b[0] = measure q[0]; b[1] = measure q[1];
        if (b == 1) { x q[2]; } if (b == 3) { x q[2]; } out[0] = measure q[2];""",
    "cz_in_branch": """OPENQASM 3.0; include "stdgates.inc";
        qubit[3] q; bit m; bit[3] out; h q[0]; m = measure q[0];
        if (m) { h q[1]; cx q[1], q[2]; } else { sx q[2]; }
        out[0] = measure q[0]; out[1] = measure q[1]; out[2] = measure q[2];""",
}


@pytest.mark.parametrize("name", sorted(SOURCES))
def test_deterministic_timing(name):
    compiled = compile_(SOURCES[name])
    for seq in compiled.sequencers:
        total, blocks = shot_durations(seq.program)
        assert total == compiled.shot_duration, seq.resource
        for executed, skipped in blocks:
            assert executed == skipped, (seq.resource, executed, skipped)


def test_allocation_respects_qrc_channel_map():
    compiled = compile_(SOURCES["lanes"])
    for seq in compiled.sequencers:
        if seq.slot in QRC_SLOTS:
            assert seq.connection in q1.QRC_CONNECTIONS[seq.index]
    indices = [(s.slot, s.index) for s in compiled.sequencers]
    assert len(indices) == len(set(indices))


def test_lane_shares_output_and_frequency():
    compiled = compile_(SOURCES["lanes"])
    by = compiled.by_resource()
    lane0, lane1 = by[("drive", PLACEMENT[2], 0)], by[("drive", PLACEMENT[2], 1)]
    assert lane0.connection == lane1.connection
    assert lane0.settings["nco_freq"] == lane1.settings["nco_freq"]
    inv0 = {k: v for k, v in lane0.settings.items() if "invert" in k}
    inv1 = {k: v for k, v in lane1.settings.items() if "invert" in k}
    assert inv0 != inv1


def test_lo_validation():
    platform = lab_config()
    bad = platform.model_copy(deep=True)
    outputs = dict(bad.modules[QRC_SLOT].outputs)
    outputs[2] = outputs[2].model_copy(update={"lo_frequency": 4.35e9})
    modules = dict(bad.modules)
    modules[QRC_SLOT] = bad.modules[QRC_SLOT].model_copy(update={"outputs": outputs})
    bad = bad.model_copy(update={"modules": modules})
    sched = placed_schedule(bad, qasm.parse(SOURCES["reset"]))
    with pytest.raises(q1.CodegenError, match="100 MHz grid"):
        q1.generate(bad, sched, 10)


# --- dummy cluster ------------------------------------------------------------------


@pytest.fixture
def platform():
    from qblox_instruments import Cluster, ClusterType

    from qblox_backend.hardware.dummy import dummy_cluster
    config = lab_config()
    cluster = dummy_cluster(config)
    yield HardwareRunner(config, cluster)
    cluster.close()



@pytest.mark.parametrize("name", sorted(SOURCES))
def test_dummy_execution(platform, name):
    """Programs assemble, parameters are accepted and execution completes."""
    compiled = compile_(SOURCES[name], nshots=5)
    results = platform.execute(compiled)
    assert results.events.shape == (5, len(compiled.schedule.events))
    for seq in compiled.sequencers:
        status = platform.cluster.get_sequencer_status(seq.slot, seq.index, timeout=1)
        assert "OKAY" in str(status.status), (seq.resource, status)
        sequencer = platform.cluster.modules[seq.slot - 1].sequencers[seq.index]
        for name_, value in seq.settings.items():
            assert sequencer.parameters[name_]() == pytest.approx(value)


def test_dummy_results_assembly(platform):
    """Thresholded bins are mapped back to the measured registers."""
    from qblox_instruments.ieee488_2.dummy_transport import DummyBinnedAcquisitionData

    source = SOURCES["3_BRC_correction_openqasm_3"]
    nshots = 4
    pattern = {}

    def inject(cluster, compiled):
        rng = np.random.default_rng(3)
        for event in compiled.schedule.events:
            slot, index = compiled.readout[event.emitter]
            bits = rng.integers(0, 2, nshots)
            pattern[event.id] = bits
            cluster.set_dummy_binned_acquisition_data(
                slot,
                index,
                f"e{event.id}",
                [DummyBinnedAcquisitionData((0.0, 0.0), int(b), 1) for b in bits],
            )

    compiled = compile_(source, nshots=nshots)
    results = platform.execute(compiled, before_start=inject)
    for (reg, i), event in compiled.schedule.final_bits.items():
        assert list(results.samples[reg][:, i]) == list(pattern[event])


def test_qibo_circuit_input(platform):
    qibo = pytest.importorskip("qibo")
    from qibo import Circuit, gates

    c = Circuit(1)
    c.add(gates.H(0))
    r = c.add(gates.M(0, collapse=True, register_name="before_reset"))
    c.add(gates.IfElse(condition=r.is_one(), then_do=gates.X(0)))
    c.add(gates.M(0, register_name="after_reset"))
    results = platform.run(c, nshots=3, qubits=[PLACEMENT[0]])
    assert set(results.samples) == {"before_reset", "after_reset"}
    del qibo


def test_export_compiled_files(tmp_path):
    from qblox_compiler.export import write_files

    compiled = compile_(SOURCES["reset"])
    write_files(compiled, tmp_path, SOURCES["reset"])
    assert (tmp_path / "settings.json").exists()
    assert list(tmp_path.glob("*.q1asm"))
