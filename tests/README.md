# Paul branch offline checks

Run `./.venv_2qgates/bin/python -m pytest -q` from the backend root. The
acceptance tests in `test_paul_offline.py` compare the pinned source to the
platform model, check both enabled dual-flux CZ waveforms, dummy-assemble the
exact fast-reset and teleportation notebook circuits, check per-qubit SSRO
reference assembly, and require missing CZ graphs to fail before execution.

The compiler's general semantic tests use Paul's calibrated pi and pi/2 pulse
angles. Six cases needing unavailable CZ edges are skipped. This suite uses
only Qblox dummy instruments and local simulation; it does not validate the
physical device.
