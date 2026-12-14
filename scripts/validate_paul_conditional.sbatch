#!/bin/bash
#SBATCH --job-name=paul-qec-conditional
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=00:30:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/paul-conditional-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/paul-conditional-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
test "$(git -C "$ROOT" branch --show-current)" = eo-2qgates-paul-calibration
test -n "${PAUL_RESERVATION:-}"
test -n "${PAUL_EXPERIMENT:-}"
test -n "${PAUL_PAIR_JOB:-}"
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
exec "$ROOT/.venv_2qgates/bin/python" -u "$ROOT/scripts/validate_paul_conditional.py" \
    --run --experiment "$PAUL_EXPERIMENT" --pair-job "$PAUL_PAIR_JOB"
