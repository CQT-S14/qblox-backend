# sinq9 environment

The sinq9 workflow requires its own `.venv_2qgates` environment, separate from the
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

The sinq9 workflow was validated on the server from
`eo-2qgates-paul-calibration` in its dedicated environment. It passed `pip check`, the offline test suite, and dummy assembly
of the three runnable notebook circuits. Subsequent reserved hardware runs
were completed from those notebook cells.
