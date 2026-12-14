# Paul branch environment

This branch requires its own `.venv_2qgates` environment, separate from the
single-qubit branch's `.venv`. The local instance was created for offline proof.
The server instance is at
`/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend/.venv_2qgates`.
The existing Carlo environment remains at
`/mnt/home/nqch-deploy/test-qblox-backend/.venv`.

Use the CQT-Qibo fork on `eo-qm-backend` and the dependencies declared in
`pyproject.toml`. Do not install QiboLab to execute the backend: the pinned
QiboLab source files under `configs/qibolab/source/` are parsed as data.

## Server assembler compatibility

The server has glibc 2.35; the Linux assembler in `qblox-instruments==1.4.1`
requires a newer glibc. The Paul environment contains its **own copy** of the
14 MB glibc 2.39 runtime and a local wrapper for `q1asm_linux`. The original
vendor assembler is preserved beside it as `q1asm_linux.vendor` (SHA-256
`083f0bab2c36e814b0da780f6e0624dedf17174764a01bdeea8cf83d17d84da5`).
The wrapper and runtime refer only to `.venv_2qgates`; they do not call into
the Carlo environment. Reinstalling `qblox-instruments` can replace the wrapper,
so repeat the server dummy-assembly checks after any reinstall.

The server backend is on `eo-2qgates-paul-calibration` at commit `021a9da`.
Its separate environment passed `pip check`, the offline test suite, and dummy
assembly of the exact three runnable notebook circuits. No Slurm or physical
instrument run was performed during staging.
