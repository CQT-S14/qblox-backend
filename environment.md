# Development environment

## Location and source baseline

The dedicated local environment is:

```text
/Users/elis/Desktop/Work/PROJECTS/Quantum/forks-CQT-S14/qblox-backend/.venv
```

It uses Homebrew Python 3.12.12 at `/opt/homebrew/bin/python3.12` and the editable
CQT-Qibo checkout at
`/Users/elis/Desktop/Work/PROJECTS/Quantum/forks-CQT-S14/CQT-qibo`, branch
`eo-qm-backend`, commit `e475bc635d605f77487f1f7438faa7097ad23a3a`.
No other workspace environment is used or changed.

The compiler is bundled under `qblox-compiler/`; hardware execution is under
`src/qblox_backend/hardware/` and the current schedule emulator under
`src/qblox_backend/emulator/`. Do not install the old `qibo-qrc` or `qrc-backend`
packages alongside this backend. No private dependency repository is required to
install this consolidated package.

## Recreate this environment

Run from the `qblox-backend` repository. The following creates `.venv` only when it
does not already exist; use a fresh path when reproducing an existing environment.

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
source .venv/bin/activate

# Verify that the sibling Qibo checkout is the required fork and branch.
git -C ../CQT-qibo branch --show-current
git -C ../CQT-qibo rev-parse HEAD

# Third-party runtime and development dependencies, pinned to this baseline.
python -m pip install -r requirements-dev-lock.txt

# Editable local sources. Keep the Qibo checkout on eo-qm-backend.
python -m pip install -e ../CQT-qibo
python -m pip install --no-build-isolation -e '.[tests]'

python -m pip check
python -c 'import qblox_backend, qblox_compiler; print(qblox_backend.__file__); print(qblox_compiler.__file__)'
python -m pytest
```

On another machine, substitute its Python 3.12/3.13 executable and its CQT-Qibo path.
The lock records the tested Python 3.12/macOS dependency set; other systems may need
compatible wheels. It does not replace the requirement for the conditional-operation
Qibo fork: its version number alone is insufficient.

`qblox-instruments==1.4.1` comes from Qblox's published PyPI package. Other direct
runtime dependencies are NumPy, Lark, Pydantic and PyYAML. The vendor SDK brings its own
transitive dependencies, including QCoDeS. Unlike the QM environment, this environment
has no qibocal/QM stack and no inherited CMA pin conflict.

## What these checks do

Tests block socket connections and use temporary working directories for the vendor
dummy assembler's scratch files. They cover Qibo dispatch, conditional compilation,
manual placement, dummy assembly, measurement decoding and the current schedule
emulator. They do not submit Slurm jobs or connect to lab instruments.

The original baseline had 30 backend tests and 75 compiler tests passing. The
consolidation retains their core coverage, replaces obsolete CLI tests with simple
runner/export tests, and adds shared-configuration/compiled-output parity and no-fallback checks.
The emulator remains schedule-based; instruction-level emulation is deferred.

The Garnet configuration and first hardware runner are documented in
[docs/garnet_configuration.md](docs/garnet_configuration.md). Lab configuration files
are supplied separately and are not included in the installed wheel. The current
local `.venv` supports offline tests; it has not been installed or deployed on the server
by this build.

All current execution/emulation tests load Carlo's source pair. The old synthetic
platform and its digest fixture have been removed. Supply the files at the normal
`tmp_config_sources/carlo_config_files` location; `QBLOX_TEST_CONFIG` can point the
compiler/backend test helpers at another containing directory. Runner tests use the
path visibly selected by their script. Tests requiring missing real two-qubit
calibration are skipped rather than installing fake calibration; parser/gate-matrix
unit tests do not require device configuration.
