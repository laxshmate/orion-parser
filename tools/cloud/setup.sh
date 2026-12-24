#!/bin/bash
# Prepare a cloud machine (Ubuntu 24.04, root) for the C checks: the same references as the PC the baseline
# numbers were measured on (docs/handoff/2026-12-23-cloud.md).  Idempotent: run it again after the machine was
# recreated or restarted; finished steps are skipped.
#
#     tools/cloud/setup.sh [step ...]      steps: llvm gnu python target material corpus   (default: all of these)
#                                          js ts   (JavaScript / TypeScript checks; only when named; need `python`
#                                          once, for the .venv)
#                                          jscorpus (public JavaScript / TypeScript projects; only when named;
#                                          needs `python` once for the .venv; installs the same Node.js)
#
#   llvm      clang 18.1.8, llvm-nm and libclang.so from the LLVM release on GitHub -> $ORION_ENV/llvm
#   gnu       Docker image "orion-jammy:11.4" (Ubuntu 22.04.4, gcc-11 11.4.0-1ubuntu1~22.04, libc6-dev 2.35-0ubuntu3.8,
#             linux-libc-dev 5.15.0-119.129 from the archive snapshot of 2024-09-05; xbitmaps and x11-apps for two
#             headers the preprocessor cases include), a running container "orion-jammy"
#             that mounts the work folders at the same paths, `orion-gnu` and the cpp / gcc shims
#   python    CPython 3.13.1, the repository's .venv from uv.lock with every extra (the GUI tests need PySide6),
#             libclang==18.1.1, openpyxl, the system libraries Qt loads, Graphviz
#   target    `orion-parser target make` with the container's GCC -> ~/.cache/orion-parser/targets/gnu-11.4-glibc-2.35,
#             compared with the record of the PC's profile (branch audit9-material, target-profile/)
#   material  the audit material (branch audit9-material) unpacked into $ORION_MATERIAL, Windows paths rewritten
#   corpus    zlib, c-testsuite, Lua, SQLite -> $ORION_C_CORPUS, preprocessed with GNU cpp, Clang's oracle run
#   js        Node 24.20.0 -> $ORION_LANG/node, `npm ci` in tools/conformance (the lock file's references),
#             acorn 8.14.1 and Test262 d2596e26 -> $ORION_LANG/js, their case lists -> $ORION_LANG/cases
#   ts        the same Node and `npm ci`, the TypeScript 5.9.3 npm package and source archive -> $ORION_LANG/ts,
#             case lists of the whole-tree comparison -> $ORION_LANG/cases
#   jscorpus  the projects of tools/conformance/js_corpus.json (pinned commit and SHA-256) -> $ORION_JS_CORPUS,
#             test dependencies from lock files (npm ci --ignore-scripts), their case lists
#
# Network: github.com (LLVM release, corpora), snapshot.ubuntu.com and archive.ubuntu.com (packages, Lua's
# tarball), registry-1.docker.io (ubuntu:jammy-20240808), pypi.org; www.sqlite.org for the corpus step only;
# nodejs.org, registry.npmjs.org and codeload.github.com for the js / ts / jscorpus steps.
# The machine's tar keeps links that point outside the unpacked folder as plain files, so a root file system
# cannot be unpacked with it (debootstrap fails): that is why the 22.04 system is a Docker container.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export ORION_ENV="${ORION_ENV:-/opt/orion-env}"
ORION_MATERIAL="${ORION_MATERIAL:-/home/user/a9}"
export ORION_C_CORPUS="${ORION_C_CORPUS:-$ORION_MATERIAL/orion-c-corpus}"
TARGETS="$HOME/.cache/orion-parser/targets"
MATERIAL_REF="${ORION_MATERIAL_REF:-origin/audit9-material}"
SNAPSHOT=20240905T000000Z
LLVM_URL="https://github.com/llvm/llvm-project/releases/download/llvmorg-18.1.8/clang+llvm-18.1.8-x86_64-linux-gnu-ubuntu-18.04.tar.xz"
LLVM_SHA256=54ec30358afcc9fb8aa74307db3046f5187f9fb89fb37064cdde906e062ebf36
TINFO_URL="https://snapshot.ubuntu.com/ubuntu/$SNAPSHOT/pool/universe/n/ncurses/libtinfo5_6.3-2ubuntu0.1_amd64.deb"
TINFO_SHA256=ab89265d8dd18bda6a29d7c796367d6d9f22a39a8fa83589577321e7caf3857b
LUA_URL="https://archive.ubuntu.com/ubuntu/pool/main/l/lua5.4/lua5.4_5.4.7.orig.tar.gz"   # = www.lua.org/ftp/lua-5.4.7.tar.gz

ORION_LANG="${ORION_LANG:-$ORION_ENV/lang}"
NODE_VERSION=24.20.0
NODE_URL="https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz"
NODE_SHA256=2f2c0da162318f0de47665410c7c8c2ed3d36c8f3105de4bbc61176c70a7cbf2      # = the release's SHASUMS256.txt
# the digests the check scripts themselves enforce
ACORN_SHA256=e9ca7f9939683a07d74565636ab8cc29f5fbc886a3e7a54af22c2f9e0f59930f
TEST262_REV=d2596e265142410a6cb7a01d0ae4bc2fce84ce8b
TEST262_SHA256=562bc1c60d66dbde6e4e128a99007ac91dc3ca0587d5e232d7a12d3fda75d9ec
TS_SHA256=10e108c9cf7d5f2879053dff18515fb405abf2ccef63eaaf017d9c571687a1d3
TS_SRC_SHA256=d371a2430d6305290d1bddaf195fdd629d1a8708cda08f4a72fc923b65d36c4a

mkdir -p "$ORION_ENV"/{dl,bin,shims,shims-make,log}
say() { printf '\n== %s\n' "$*"; }

fetch() {   # fetch URL FILE SHA256
    if [ ! -f "$2" ] || ! echo "$3  $2" | sha256sum -c --status; then
        curl -fsSL --retry 4 --retry-delay 5 -o "$2" "$1"
        echo "$3  $2" | sha256sum -c --status || { echo "SHA-256 mismatch: $2" >&2; exit 1; }
    fi
}

step_llvm() {
    say "clang 18.1.8"
    if [ ! -x "$ORION_ENV/llvm/bin/clang" ]; then
        fetch "$LLVM_URL" "$ORION_ENV/dl/clang18.tar.xz" "$LLVM_SHA256"
        mkdir -p "$ORION_ENV/llvm"
        # only what the checks use: the driver, llvm-nm, libclang and the resource headers (the whole release is 7 GB)
        tar -xJf "$ORION_ENV/dl/clang18.tar.xz" -C "$ORION_ENV/llvm" --strip-components=1 --wildcards \
            '*/bin/clang' '*/bin/clang-18' '*/bin/llvm-nm' '*/lib/libclang.so*' '*/lib/clang/18'
    fi
    if ! ldconfig -p | grep -q 'libtinfo\.so\.5'; then          # the release is linked against ncurses 5
        fetch "$TINFO_URL" "$ORION_ENV/dl/libtinfo5.deb" "$TINFO_SHA256"
        dpkg -i "$ORION_ENV/dl/libtinfo5.deb" > /dev/null
    fi
    "$ORION_ENV/llvm/bin/clang" --version | head -1
    "$ORION_ENV/llvm/bin/clang" --version | grep -q 'clang version 18\.1\.8' || { echo "not clang 18.1.8" >&2; exit 1; }
    "$ORION_ENV/llvm/bin/llvm-nm" --version | grep -q 'LLVM version 18\.1\.8'
    test -e "$ORION_ENV/llvm/lib/libclang.so"
}

step_gnu() {
    say "GCC 11.4.0 / glibc 2.35 (Ubuntu 22.04 container)"
    install -m 755 "$REPO/tools/cloud/orion-gnu" "$REPO/tools/cloud/orion-enter" "$ORION_ENV/bin/"
    for name in cpp gcc; do install -m 755 "$REPO/tools/cloud/gnu-shim" "$ORION_ENV/shims/$name"; done
    for name in cpp gcc sh tar; do install -m 755 "$REPO/tools/cloud/gnu-shim" "$ORION_ENV/shims-make/$name"; done
    if ! docker info > /dev/null 2>&1; then
        nohup dockerd > "$ORION_ENV/log/dockerd.log" 2>&1 &
        for _ in $(seq 60); do docker info > /dev/null 2>&1 && break; sleep 1; done
        docker info > /dev/null
    fi
    if ! docker image inspect orion-jammy:11.4 > /dev/null 2>&1; then
        context="$ORION_ENV/docker"
        mkdir -p "$context"
        cp "$REPO/tools/cloud/jammy.Dockerfile" "$context/Dockerfile"
        # the certificates apt verifies snapshot.ubuntu.com with (behind the session's proxy: its CA bundle)
        cp "${ORION_CA_BUNDLE:-$([ -f /root/.ccr/ca-bundle.crt ] && echo /root/.ccr/ca-bundle.crt || echo /etc/ssl/certs/ca-certificates.crt)}" \
            "$context/ca-bundle.crt"
        docker build --network host --build-arg SNAPSHOT="$SNAPSHOT" --build-arg APT_PROXY="${HTTPS_PROXY:-}" \
            -t orion-jammy:11.4 "$context" > "$ORION_ENV/log/docker-build.log" 2>&1 \
            || { tail -20 "$ORION_ENV/log/docker-build.log" >&2; exit 1; }
    fi
    mkdir -p "$TARGETS" "$ORION_MATERIAL"
    if [ "$(docker inspect -f '{{.State.Running}}' orion-jammy 2> /dev/null)" != "true" ]; then
        if docker inspect orion-jammy > /dev/null 2>&1; then
            docker start orion-jammy > /dev/null
        else
            docker run -d --name orion-jammy --network none --restart unless-stopped \
                -v /home/user:/home/user -v /tmp:/tmp -v "$ORION_ENV:$ORION_ENV" \
                -v "$HOME/.cache/orion-parser:$HOME/.cache/orion-parser" orion-jammy:11.4 > /dev/null
        fi
    fi
    docker inspect -f '{{.State.Pid}}' orion-jammy > "$ORION_ENV/jammy.pid"
    "$ORION_ENV/bin/orion-gnu" cpp --version | head -1
    "$ORION_ENV/bin/orion-gnu" ldd --version | head -1
    "$ORION_ENV/bin/orion-gnu" dpkg-query -W gcc-11 libc6-dev linux-libc-dev
    "$ORION_ENV/shims/cpp" --version | grep -q '(Ubuntu 11\.4\.0-1ubuntu1~22\.04) 11\.4\.0'
}

step_python() {
    say "Python environment ($REPO/.venv)"
    # CPython 3.13.1 exactly: tests/languages/python/test_syntax_errors.py compares with the running interpreter
    # (3.13.18 words three messages differently).  uv.lock predates networkx as a core dependency: --frozen keeps
    # the lock and the extras bring networkx.  openpyxl (the GUI's Excel export) and libclang are in no extra.
    uv python install 3.13.1 > /dev/null
    (cd "$REPO" && uv sync --frozen --all-extras --python 3.13.1 2>&1 | tail -1)
    (cd "$REPO" && uv pip install -q libclang==18.1.1 openpyxl==3.1.5)
    # what Qt loads on a machine without a display, and Graphviz with its bmp / tiff writers (tests/gui, tests/graph)
    if ! ldconfig -p | grep -q 'libEGL\.so\.1' || ! dot -Tnone < /dev/null 2>&1 | grep -q ' bmp '; then
        apt-get install -y --no-install-recommends libegl1 libgl1 libxkbcommon0 libfontconfig1 libdbus-1-3 \
            libglib2.0-0t64 graphviz libgvc6-plugins-gtk > "$ORION_ENV/log/apt-python.log" 2>&1
    fi
    "$REPO/.venv/bin/python" --version
}

step_target() {
    say "GNU target profile"
    reference="$ORION_ENV/ref-profile"
    mkdir -p "$reference"
    for name in profile.json sysroot.sha256.gz wsl-packages.txt; do
        git -C "$REPO" show "$MATERIAL_REF:target-profile/$name" > "$reference/$name"
    done
    target="$TARGETS/gnu-11.4-glibc-2.35"
    if [ ! -f "$target/profile.json" ]; then
        # make_target.py runs cpp, sh and tar of the toolchain: here those of the container
        PATH="$ORION_ENV/shims-make:$PATH" "$REPO/.venv/bin/orion-parser" target make | tail -12
    fi
    "$REPO/.venv/bin/python" "$REPO/tools/cloud/check_target_profile.py" "$reference" "$target" --adopt-missing-names
    # the tools and one test also look for the profile inside the corpus root (<corpus>/target/<name>)
    mkdir -p "$ORION_C_CORPUS/target/gnu-11.4-glibc-2.35"
    cp -a "$target/." "$ORION_C_CORPUS/target/gnu-11.4-glibc-2.35/"
}

step_material() {
    say "audit material -> $ORION_MATERIAL"
    mkdir -p "$ORION_MATERIAL"
    if [ ! -d "$ORION_MATERIAL/orion-c-audit9" ]; then
        for name in audit9 checkers makers; do
            git -C "$REPO" show "$MATERIAL_REF:$name.tar.gz" | tar -xz -C "$ORION_MATERIAL"
        done
    fi
    "$REPO/.venv/bin/python" "$REPO/tools/cloud/fix_material_paths.py" "$ORION_MATERIAL" \
        --repo "${ORION_TEST_TREE:-$REPO}" --targets "$TARGETS" --llvm "$ORION_ENV/llvm"
}

step_corpus() {
    say "corpora -> $ORION_C_CORPUS"
    mkdir -p "$ORION_C_CORPUS/downloads"
    # www.lua.org is not reachable from the default cloud network: Ubuntu's orig tarball is the same file
    # (fetch_c_corpus.py verifies its SHA-256)
    [ -f "$ORION_C_CORPUS/downloads/lua-5.4.7.tar.gz" ] \
        || curl -fsSL --retry 4 -o "$ORION_C_CORPUS/downloads/lua-5.4.7.tar.gz" "$LUA_URL"
    . "$REPO/tools/cloud/env.sh" "$REPO"
    [ -f "$ORION_C_CORPUS/manifest.json" ] || python "$REPO/tools/conformance/fetch_c_corpus.py" fetch
    python "$REPO/tools/conformance/fetch_c_corpus.py" preprocess | tail -8
    python "$REPO/tools/conformance/fetch_c_corpus.py" oracle | tail -8
}

node_ready() {   # the pinned Node.js and the references of tools/conformance/package-lock.json
    mkdir -p "$ORION_LANG"/{dl,log}
    if [ "$("$ORION_LANG/node/bin/node" --version 2> /dev/null)" != "v$NODE_VERSION" ]; then
        fetch "$NODE_URL" "$ORION_LANG/dl/node-v$NODE_VERSION-linux-x64.tar.xz" "$NODE_SHA256"
        rm -rf "$ORION_LANG/node"
        mkdir -p "$ORION_LANG/node"
        tar -xJf "$ORION_LANG/dl/node-v$NODE_VERSION-linux-x64.tar.xz" -C "$ORION_LANG/node" --strip-components=1
    fi
    local conformance="$REPO/tools/conformance" lock
    lock="$(sha256sum "$conformance/package-lock.json" | cut -d' ' -f1)"
    if [ "$(cat "$conformance/node_modules/.orion-lock" 2> /dev/null)" != "$lock" ] \
            || [ "$("$conformance/node_modules/node/bin/node" --version 2> /dev/null)" != "v$NODE_VERSION" ]; then
        (cd "$conformance" && PATH="$ORION_LANG/node/bin:$PATH" npm_config_cache="$ORION_LANG/npm-cache" \
            npm ci --no-audit --no-fund > "$ORION_LANG/log/npm-ci.log" 2>&1) \
            || { tail -20 "$ORION_LANG/log/npm-ci.log" >&2; exit 1; }
        echo "$lock" > "$conformance/node_modules/.orion-lock"
    fi
    (cd "$conformance" && "$ORION_LANG/node/bin/node" -e '
        const v = [process.version, require("typescript").version, require("acorn").version,
                   require("@typescript-eslint/typescript-estree/package.json").version].join(" ");
        console.log("node, typescript, acorn, typescript-estree:", v);
        if (v !== "v24.20.0 5.9.3 8.14.1 8.75.0") process.exit(1);')
}

cases() {   # cases OUT.json COMMAND...: build a case list once (an interrupted run leaves no OUT.json)
    local out="$1"
    shift
    if [ ! -f "$out" ]; then
        "$@" "$out.partial"
        mv "$out.partial" "$out"
    fi
}

step_js() {
    say "JavaScript references and corpora -> $ORION_LANG"
    node_ready
    mkdir -p "$ORION_LANG"/{js,cases}
    fetch https://registry.npmjs.org/acorn/-/acorn-8.14.1.tgz "$ORION_LANG/js/acorn-8.14.1.tgz" "$ACORN_SHA256"
    fetch "https://codeload.github.com/tc39/test262/tar.gz/$TEST262_REV" "$ORION_LANG/js/test262-$TEST262_REV.tar.gz" \
        "$TEST262_SHA256"
    local build=("$REPO/.venv/bin/python" "$REPO/tools/conformance/js_ast_cases.py")
    cases "$ORION_LANG/cases/js-test262.json" "${build[@]}" test262 "$ORION_LANG/js/test262-$TEST262_REV.tar.gz"
    cases "$ORION_LANG/cases/js-acorn.json" "${build[@]}" acorn "$ORION_LANG/js/acorn-8.14.1.tgz"
}

step_ts() {
    say "TypeScript references and corpora -> $ORION_LANG"
    node_ready
    mkdir -p "$ORION_LANG"/{ts,cases}
    local package="$ORION_LANG/ts/typescript-5.9.3.tgz" source="$ORION_LANG/ts/TypeScript-5.9.3-source.tar.gz"
    fetch https://registry.npmjs.org/typescript/-/typescript-5.9.3.tgz "$package" "$TS_SHA256"
    fetch https://codeload.github.com/microsoft/TypeScript/tar.gz/refs/tags/v5.9.3 "$source" "$TS_SRC_SHA256"
    for group in conformance compiler-tests compiler lib; do
        cases "$ORION_LANG/cases/ts-$group.json" env PYTHONPATH="$REPO/src" "$REPO/.venv/bin/python" \
            "$REPO/tools/conformance/ts_ast_cases.py" "$group" "$package" "$source"
    done
}

step_jscorpus() {   # (`corpus` is the C corpora)
    say "public JavaScript / TypeScript projects -> ${ORION_JS_CORPUS:-$ORION_LANG/corpus}"
    node_ready
    local tool=(env "ORION_LANG=$ORION_LANG" "$REPO/.venv/bin/python" "$REPO/tools/conformance/js_corpus.py")
    "${tool[@]}" fetch
    "${tool[@]}" install
    "${tool[@]}" cases
}

# ---- java -----------------------------------------------------------------------------------------------------
#     tools/cloud/setup.sh java      (only when named; no .venv needed)
# OpenJDK 21.0.2+13 (the reference tools/conformance/Java*Oracle.java insist on; its lib/src.zip is the whole-archive
# corpus, 15,405 files), the 44 langtools inputs of docs/conformance/java-javac-tests.tsv and the 17 JLS pages
# java_inventory.py pins -> $ORION_LANG/java (about 600 MB).  The system's java / javac stay as they are.
# Network: download.java.net, raw.githubusercontent.com, docs.oracle.com.
JDK_URL="https://download.java.net/java/GA/jdk21.0.2/f2283984656d49d69e91c558476027ac/13/GPL/openjdk-21.0.2_linux-x64_bin.tar.gz"
JDK_SHA256=a2def047a73941e01a73739f92755f86b895811afb1f91243db214cff5bdac3f      # = the release's .sha256 file
JDK_SRC_ZIP_SHA256=5928a04d650cb2c0a8e6a001bb0401d77045c0ab828dba7bf63c549baabdbd86   # = docs/conformance/README.md
JAVAC_TESTS_URL="https://raw.githubusercontent.com/openjdk/jdk21u/375769c6986866210a0f36aad580e3ac8e9eb068/test/langtools/tools/javac"

jdk_ready() {   # jdk_ready DIR: the pinned build with its pinned source archive
    "$1/bin/java" -XshowSettings:properties -version 2>&1 | grep -q 'java\.runtime\.version = 21\.0\.2+13' \
        && echo "$JDK_SRC_ZIP_SHA256  $1/lib/src.zip" | sha256sum -c --status
}

step_java() {
    say "Java references -> $ORION_LANG/java"
    local java="$ORION_LANG/java" path digest name page
    mkdir -p "$java"/{dl,javac-inputs,jls}
    if ! jdk_ready "$java/jdk-21.0.2" 2> /dev/null; then
        fetch "$JDK_URL" "$java/dl/openjdk-21.0.2_linux-x64_bin.tar.gz" "$JDK_SHA256"
        rm -rf "$java/jdk-21.0.2" "$java/jdk.partial"
        mkdir -p "$java/jdk.partial"
        tar -xzf "$java/dl/openjdk-21.0.2_linux-x64_bin.tar.gz" -C "$java/jdk.partial"
        mv "$java/jdk.partial/jdk-21.0.2" "$java/jdk-21.0.2"
        rmdir "$java/jdk.partial"
    fi
    jdk_ready "$java/jdk-21.0.2" || { echo "not OpenJDK 21.0.2+13 with the pinned src.zip" >&2; exit 1; }
    while IFS=$'\t' read -r path digest _; do
        mkdir -p "$java/javac-inputs/$(dirname "$path")"
        fetch "$JAVAC_TESTS_URL/$path" "$java/javac-inputs/$path" "$digest"
    done < <(tail -n +2 "$REPO/docs/conformance/java-javac-tests.tsv")
    while read -r page digest; do
        fetch "https://docs.oracle.com/javase/specs/jls/se21/html/$page" "$java/jls/$page" "$digest"
    done < <(sed -n 's/^ *"\(jls-[0-9]*\.html\)": "\([0-9a-f]*\)",$/\1 \2/p' "$REPO/tools/conformance/java_inventory.py")
    echo "JDK 21.0.2+13, $(find "$java/javac-inputs" -name '*.java' | wc -l) langtools inputs," \
        "$(find "$java/jls" -name '*.html' | wc -l) JLS pages"
}
# ---- end java -------------------------------------------------------------------------------------------------

steps=("$@")
[ ${#steps[@]} -gt 0 ] || steps=(llvm gnu python target material corpus)
for step in "${steps[@]}"; do
    "step_$step"
done
say "done.  Before running the checks:  . tools/cloud/env.sh"
