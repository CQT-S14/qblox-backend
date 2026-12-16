#!/bin/bash
#SBATCH --job-name=sinq9-session-ssro
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=00:10:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-session-ssro-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-session-ssro-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
[[ "$(git -C "$ROOT" branch --show-current)" =~ ^(eo-2qgates-paul-calibration|cz-fix)$ ]]
test -n "${SINQ9_RESERVATION:-}"
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
exec "$ROOT/.venv_2qgates/bin/python" -u "$ROOT/scripts/investigate_sinq9_session_ssro.py" \
    --run --qubit "${SINQ9_SESSION_SSRO_QUBIT:-q3}"
