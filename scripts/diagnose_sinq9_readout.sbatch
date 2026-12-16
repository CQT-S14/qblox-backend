#!/bin/bash
#SBATCH --job-name=sinq9-qblox-readout-diagnostic
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=00:10:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-readout-diagnostic-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-readout-diagnostic-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
[[ "$(git -C "$ROOT" branch --show-current)" =~ ^(eo-2qgates-paul-calibration|cz-fix)$ ]]
test -n "${SINQ9_RESERVATION:-}"
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
export MPLCONFIGDIR="$XDG_CACHE_HOME/matplotlib"
exec "$ROOT/.venv_2qgates/bin/python" -u "$ROOT/scripts/diagnose_sinq9_readout.py" \
    --run --qubit "${SINQ9_DIAG_QUBIT:-q3}" --width "${SINQ9_DIAG_WIDTH:-1}" --shots "${SINQ9_DIAG_SHOTS:-1000}"
