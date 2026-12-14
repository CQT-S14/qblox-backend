# Paul branch environment

This branch requires its own `.venv_2qgates` environment, separate from the
single-qubit branch's `.venv`. The local instance was created for offline proof;
the server instance and branch-checked launcher belong to the later staging stage.

Use the CQT-Qibo fork on `eo-qm-backend` and the dependencies declared in
`pyproject.toml`. Do not install QiboLab to execute the backend: the pinned
QiboLab source files under `configs/qibolab/source/` are parsed as data.
