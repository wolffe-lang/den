FROM docker.io/library/ubuntu:24.04@sha256:534baea6a22c03a63003dbc8dbe78fe34bc0d7e595d9a9dc9834884ff530eb55
# Packages come from Ubuntu's snapshot archive as it stood at SNAPSHOT, never from the live archive, so every
# build installs the same versions. The HTTP rows pin /usr/bin/openssl, libssl.so.3 and libcrypto.so.3 by
# sha256: those are openssl and libssl3t64 3.0.13-0ubuntu3.16, the versions this snapshot lists. Moving the
# snapshot is a change of its own, with those digests read again. The oracle Git built in this image is pinned
# by digest too (den-oracle.toml), and the snapshot keeps its compiler and libraries fixed as well.
# The base image has no CA bundle. The first index update and the ca-certificates install therefore run without
# checking the snapshot server's certificate. apt still checks every index against the archive's signing key
# (Signed-By) and every package against the signed index. Every later step checks the certificate.
# The snapshot service serves the main archive only (amd64), not ports, so the image is built for amd64, as the
# hosted gate and the pool build it; on another architecture the build stops by name.
# Every fetch gives up after 60 seconds without an answer and is retried three times, so a stalled archive
# fails the build in minutes; tools/oracle-image bounds and retries the whole build, and
# ci/oracle-packages.lock names every package the image must hold.
ARG SNAPSHOT=20261201T000000Z
RUN [ "$(dpkg --print-architecture)" = amd64 ] || { echo "oracle.Containerfile: amd64 only (the snapshot archive serves no ports)"; exit 1; } \
 && printf 'Acquire::Retries "3";\nAcquire::http::Timeout "60";\nAcquire::https::Timeout "60";\n' > /etc/apt/apt.conf.d/80-den-fetch-bounds \
 && : > /etc/apt/sources.list \
 && printf 'Types: deb\nURIs: https://snapshot.ubuntu.com/ubuntu/%s/\nSuites: noble noble-updates noble-backports noble-security\nComponents: main universe restricted multiverse\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n' "$SNAPSHOT" > /etc/apt/sources.list.d/ubuntu.sources \
 && apt-get -o Acquire::https::Verify-Peer=false -o Acquire::https::Verify-Host=false update \
 && DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::https::Verify-Peer=false -o Acquire::https::Verify-Host=false install -y --no-install-recommends ca-certificates \
 && apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends build-essential cargo rustc binutils clang lld ca-certificates curl git gnupg python3 gettext libssl-dev libcurl4-openssl-dev libexpat1-dev zlib1g-dev perl tcl libz-dev time xz-utils openssl \
 && dpkg-query -W -f='package ${Package} ${Version}\n' openssl libssl3t64 libssl-dev \
 && rm -rf /var/lib/apt/lists/*
ENV LC_ALL=C CARGO_INCREMENTAL=0
WORKDIR /work/den
