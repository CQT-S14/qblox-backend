# sinq9 branch environment

This branch requires its own `.venv_2qgates` environment, separate from the
single-qubit branch's `.venv`. The local instance was created for offline proof.
The server instance is at
`/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend/.venv_2qgates`.
The existing single-qubit environment remains at
`/mnt/home/nqch-deploy/test-qblox-backend/.venv`.

Use the CQT-Qibo fork on `eo-qm-backend` and the dependencies declared in
`pyproject.toml`. Do not install QiboLab to execute the backend: the pinned
QiboLab source files under `configs/qibolab/source/` are parsed as data.

## Server assembler compatibility

The server has glibc 2.35; the Linux assembler in `qblox-instruments==1.4.1`
requires a newer glibc. The sinq9 environment contains its **own copy** of the
14 MB glibc 2.39 runtime and a local wrapper for `q1asm_linux`. The original
vendor assembler is preserved beside it as `q1asm_linux.vendor` (SHA-256
`083f0bab2c36e814b0da780f6e0624dedf17174764a01bdeea8cf83d17d84da5`).
The wrapper and runtime refer only to `.venv_2qgates`; they do not call into
the single-qubit environment. Reinstalling `qblox-instruments` can replace the wrapper,
so repeat the server dummy-assembly checks after any reinstall.

The server backend uses `eo-2qgates-paul-calibration` and its dedicated
environment. It passed `pip check`, the offline test suite, and dummy assembly
of the three runnable notebook circuits. Subsequent reserved hardware runs
were completed from those notebook cells.

## Local environment on macOS

`.venv_2qgates` is not tracked by git. To create it, with the CQT-Qibo fork checked out
on `eo-qm-backend`:

```bash
uv venv --python 3.12 .venv_2qgates
uv pip install --python .venv_2qgates/bin/python -r requirements-dev-lock.txt
uv pip install --python .venv_2qgates/bin/python --no-deps /path/to/CQT-qibo
uv pip install --python .venv_2qgates/bin/python --no-deps -e .
```

macOS can mark the files of the environment as hidden, and Python ignores hidden `.pth`
files: `import qblox_backend` then fails outside pytest. Clearing the flag does not last.
Instead, add the two source folders in
`.venv_2qgates/lib/python3.12/site-packages/sitecustomize.py`:

```python
import sys

ROOT = "/path/to/qblox-backend"
sys.path[:0] = [f"{ROOT}/src", f"{ROOT}/qblox-compiler/src"]
```
