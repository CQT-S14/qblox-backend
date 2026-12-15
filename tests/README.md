# sinq9 branch offline checks

Run `./.venv_2qgates/bin/python -m pytest -q` from the backend root. The
acceptance tests in `test_sinq9_offline.py` compare the pinned source to the
platform model, check all five enabled dual-flux CZ waveforms, dummy-assemble
the exact fast-reset, teleportation, and repetition notebook circuits, check
per-qubit SSRO reference assembly, and require unsupported CZ graphs to fail
before execution.

The compiler's general semantic tests use the pinned pi and pi/2 pulse
angles. Six cases needing unavailable CZ edges are skipped. This suite uses
only Qblox dummy instruments and local simulation; it does not validate the
physical device.

On the server, `./.venv_2qgates/bin/python -m pytest -q --disable-warnings`
reported 117 passed, 12 skipped, and 23 subtests passed. Six additional skips
occur because the sibling conditional-operations notebook checkout is local;
the exact notebook circuit definitions were separately sent to the server's
dedicated backend Python and dummy-assembled there. Fast reset, T-gate teleportation, and
quantum-state teleportation passed at that time. The newly pinned repetition
chain now passes offline assembly; surface code still stops at the missing-CZ
check. Offline assembly does not validate the physical CZ action.
