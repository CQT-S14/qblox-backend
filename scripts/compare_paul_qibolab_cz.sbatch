#!/bin/bash
#SBATCH --job-name=paul-qibolab-cz
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=00:12:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/paul-qibolab-cz-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/paul-qibolab-cz-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
test "$(git -C "$ROOT" branch --show-current)" = eo-2qgates-paul-calibration
test -n "${PAUL_RESERVATION:-}"
export QIBOLAB_PLATFORMS=/mnt/scratch/qibolab_platforms_nqch
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
exec /mnt/scratch/envs/qibo-qblox-demo/bin/python -u "$ROOT/scripts/compare_paul_qibolab_cz.py" --run
