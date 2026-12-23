# Ubuntu 22.04.4 with GCC 11.4.0 / glibc 2.35 / linux-libc-dev 5.15.0-119.129: the GNU reference of the C checks
# (the same package versions as the WSL the baseline numbers were measured in, see docs/handoff/2026-12-23-cloud.md).
# The base image is the 22.04 of August 2024 (libc6 2.35-0ubuntu3.8); the packages come from the archive snapshot
# of 2024-09-05, where those versions were current.  xbitmaps and x11-apps: tests/conformance/c_pp_cases/hdr9 includes
# <X11/bitmaps/Stipple> (two names that differ only in case).  Built by tools/cloud/setup.sh (docker build --network host).
FROM ubuntu:jammy-20240808
ARG SNAPSHOT=20240905T000000Z
ARG APT_PROXY=
COPY ca-bundle.crt /etc/ssl/orion-ca-bundle.crt
RUN set -eux; \
    base="https://snapshot.ubuntu.com/ubuntu/${SNAPSHOT}"; \
    printf 'deb %s jammy main universe\ndeb %s jammy-updates main universe\ndeb %s jammy-security main universe\n' \
        "$base" "$base" "$base" > /etc/apt/sources.list; \
    { echo 'Acquire::https::CaInfo "/etc/ssl/orion-ca-bundle.crt";'; \
      echo 'Acquire::Check-Valid-Until "false";'; \
      if [ -n "$APT_PROXY" ]; then echo "Acquire::https::Proxy \"$APT_PROXY\";"; fi; \
    } > /etc/apt/apt.conf.d/99orion; \
    apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        gcc-11=11.4.0-1ubuntu1~22.04 cpp-11=11.4.0-1ubuntu1~22.04 gcc cpp \
        libc6-dev=2.35-0ubuntu3.8 linux-libc-dev=5.15.0-119.129 binutils zlib1g-dev \
        xbitmaps=1.1.1-2.1ubuntu1 x11-apps; \
    rm -rf /var/lib/apt/lists/*; \
    cpp --version | head -1; ldd --version | head -1
CMD ["sleep", "infinity"]
