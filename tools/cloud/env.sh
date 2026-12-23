# Source this before running the checks:  . tools/cloud/env.sh [WORKTREE]
# clang 18.1.8 and llvm-nm first on PATH, then the cpp / gcc shims of the Ubuntu 22.04 container (GCC 11.4.0);
# the Python of WORKTREE's own .venv (default: the repository this file is in), so that `orionparser` is that
# worktree's code.
ORION_ENV="${ORION_ENV:-/opt/orion-env}"
_orion_tree="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
export ORION_ENV
export PATH="$_orion_tree/.venv/bin:$ORION_ENV/llvm/bin:$ORION_ENV/shims:$ORION_ENV/bin:$PATH"
export ORION_LIBCLANG="$ORION_ENV/llvm/lib/libclang.so"
export ORION_GNU_PREFIX="orion-gnu"
export ORION_C_CORPUS="${ORION_C_CORPUS:-/home/user/a9/orion-c-corpus}"
export PYTHONUTF8=1
unset _orion_tree
