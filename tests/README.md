# Offline verification

Run `python -m pytest` after supplying Carlo's `dut_config_garnet.yaml` and
`hw_config_garnet.json` under `tmp_config_sources/carlo_config_files`. Test helpers
can alternatively read `QBLOX_TEST_CONFIG`. Standalone runner checks require the
source path selected in the runner itself. There is no synthetic valid platform or
emulator fallback when those sources are absent.

All circuit compilation/execution and schedule emulation tests use Carlo's same
configuration. Vendor dummy instruments match its module inventory. Negative-input
tests deliberately corrupt copies of those files to assert rejection; lifecycle
tests inject acquisition data/failures but do not replace wiring or calibration.
Sockets are blocked and vendor assembler scratch files stay in temporary folders.

- `test_setup.py`: actual source lookup, read-only loading, placement and selection.
- `test_pipeline.py`: conversion, bindings, placement, preflight and missing CZ checks.
- `test_execution_entry.py`: normal Qibo dispatch and result validation.
- `test_results.py`: available circuit results versus Qibo, register correlations,
  bit ordering, persistence and independent result histories.
- `test_targets.py`: identical configuration and compiled payload across targets,
  identical rejection of missing calibration, and no hardware-to-emulator fallback.
- `test_examples.py`: same scripts/configuration/placement with only target changed.
- `test_garnet.py`: waveform equality to Carlo's helper, actual source conversions,
  all nine routes, and both reset runner modes (hardware connections replaced by
  vendor dummy instruments, acquisition records explicitly injected).
- `test_hardware_lifecycle.py`: bias restoration, repeated runs and error cleanup.
- `compiler/`: gate/parser unit checks and scheduling/assembly/emulation on actual
  Carlo configuration with explicit test placements.

Entangling execution tests are marked skipped until their required pairs have real
CZ calibration. They must not pass using fictional CZ parameters. Missing-gate
rejection is tested in both modes. Pure logical gate-decomposition identities are
still tested independently of calibration.

The emulator still reads schedules, not Q1ASM; instruction-level emulation remains
deferred. Dummy assembly and injected records do not establish hardware behavior.
