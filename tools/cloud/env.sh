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
# JavaScript / TypeScript checks (`setup.sh js ts`): Node 24.20.0 before the system's, and the pinned archives the
# scripts in tools/conformance take as arguments.
export ORION_LANG="${ORION_LANG:-$ORION_ENV/lang}"
if [ -x "$ORION_LANG/node/bin/node" ]; then export PATH="$ORION_LANG/node/bin:$PATH"; fi
export ORION_ACORN_TGZ="$ORION_LANG/js/acorn-8.14.1.tgz"
export ORION_TEST262_TGZ="$ORION_LANG/js/test262-d2596e265142410a6cb7a01d0ae4bc2fce84ce8b.tar.gz"
export ORION_TS_TGZ="$ORION_LANG/ts/typescript-5.9.3.tgz"
export ORION_TS_SRC_TGZ="$ORION_LANG/ts/TypeScript-5.9.3-source.tar.gz"
export ORION_JS_CORPUS="${ORION_JS_CORPUS:-$ORION_LANG/corpus}"   # `setup.sh jscorpus`
unset _orion_tree
# Java checks (`setup.sh java`): the pinned JDK is passed to the scripts as `--jdk "$ORION_JDK"`; it is not put
# on PATH (the system's java / javac stay the default).
export ORION_JDK="$ORION_LANG/java/jdk-21.0.2"
export ORION_JAVAC_INPUTS="$ORION_LANG/java/javac-inputs"
export ORION_JLS_DIR="$ORION_LANG/java/jls"
