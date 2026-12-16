#!/bin/bash
#SBATCH --job-name=sinq9-qblox-pair-screen
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=01:00:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-pair-screen-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-pair-screen-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
[[ "$(git -C "$ROOT" branch --show-current)" =~ ^(eo-2qgates-paul-calibration|cz-fix)$ ]]
test -n "${SINQ9_RESERVATION:-}"
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
export MPLCONFIGDIR="$XDG_CACHE_HOME/matplotlib"
exec "$ROOT/.venv_2qgates/bin/python" -u "$ROOT/scripts/validate_sinq9_pairs.py" \
    --run --graph "${SINQ9_GRAPH:-teleportation}"
