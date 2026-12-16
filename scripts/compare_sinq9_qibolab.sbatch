#!/bin/bash
#SBATCH --job-name=sinq9-qibolab-control
#SBATCH --partition=sinq20
#SBATCH --nodelist=nqch-login
#SBATCH --exclusive
#SBATCH --time=00:10:00
#SBATCH --chdir=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks
#SBATCH --output=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-qibolab-control-%j.out
#SBATCH --error=/mnt/home/nqch-deploy/test-qblox-backend/slurm_logs/sinq9-qibolab-control-%j.err

set -euo pipefail
ROOT=/mnt/home/nqch-deploy/test-qblox-backend/qblox-backend
[[ "$(git -C "$ROOT" branch --show-current)" =~ ^(eo-2qgates-paul-calibration|cz-fix)$ ]]
test -n "${SINQ9_RESERVATION:-}"
export QIBOLAB_PLATFORMS=/mnt/scratch/qibolab_platforms_nqch
export PYTHONDONTWRITEBYTECODE=1
export XDG_CACHE_HOME=/mnt/home/nqch-deploy/test-qblox-backend/offline_checks/cache
exec /mnt/scratch/envs/qibo-qblox-demo/bin/python -u "$ROOT/scripts/compare_sinq9_qibolab.py" \
    --run --qubit "${SINQ9_QIBOLAB_QUBIT:-q3}" \
    --pattern "${SINQ9_QIBOLAB_PATTERN:-no_x_x}"
