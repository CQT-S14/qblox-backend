#!/bin/bash
#SBATCH --job-name=sinq9-qblox-readout-investigation
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=00:12:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-readout-investigation-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-readout-investigation-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
[[ "$(git -C "$ROOT" branch --show-current)" =~ ^(eo-2qgates-paul-calibration|cz-fix)$ ]]
test -n "${SINQ9_RESERVATION:-}"
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
export MPLCONFIGDIR="$XDG_CACHE_HOME/matplotlib"
exec "$ROOT/.venv_2qgates/bin/python" -u "$ROOT/scripts/investigate_sinq9_readout.py" \
    --run --qubit "${SINQ9_INVESTIGATE_QUBIT:-q3}" \
    --pattern "${SINQ9_INVESTIGATE_PATTERN:-no_x}" \
    --mode "${SINQ9_INVESTIGATE_MODE:-reset}" \
    --shots "${SINQ9_INVESTIGATE_SHOTS:-1000}"
