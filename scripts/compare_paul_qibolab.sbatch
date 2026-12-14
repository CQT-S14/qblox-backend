#!/bin/bash
#SBATCH --job-name=paul-qibolab-control
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=00:10:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/paul-qibolab-control-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/paul-qibolab-control-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
test "$(git -C "$ROOT" branch --show-current)" = eo-2qgates-paul-calibration
test -n "${PAUL_RESERVATION:-}"
export QIBOLAB_PLATFORMS=/mnt/scratch/qibolab_platforms_nqch
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
exec /mnt/scratch/envs/qibo-qblox-demo/bin/python -u "$ROOT/scripts/compare_paul_qibolab.py" \
    --run --qubit "${PAUL_QIBOLAB_QUBIT:-q3}" \
    --pattern "${PAUL_QIBOLAB_PATTERN:-no_x_x}"
