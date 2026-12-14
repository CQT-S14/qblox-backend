# Paul branch environment

This branch requires its own `.venv_2qgates` environment, separate from the
single-qubit branch's `.venv`. It has not yet been created. A local instance is
needed at the start of the next offline-proof stage; the server instance and
branch-checked launcher belong to the later staging stage.

Use the CQT-Qibo fork on `eo-qm-backend` and the dependencies declared in
`pyproject.toml`. Do not install QiboLab to execute the backend: the pinned
QiboLab source files under `configs/qibolab/source/` are parsed as data.
