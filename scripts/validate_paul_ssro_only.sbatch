#!/bin/bash
#SBATCH --job-name=paul-ssro-only
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=00:12:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/paul-ssro-only-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/paul-ssro-only-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
test "$(git -C "$ROOT" branch --show-current)" = eo-2qgates-paul-calibration
test -n "${PAUL_RESERVATION:-}"
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
exec "$ROOT/.venv_2qgates/bin/python" -u "$ROOT/scripts/validate_paul_ssro_only.py" \
    --run --qubit "${PAUL_SSRO_QUBIT:-q3}"
