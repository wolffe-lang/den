FROM docker.io/library/ubuntu:24.04@sha256:534baea6a22c03a63003dbc8dbe78fe34bc0d7e595d9a9dc9834884ff530eb55
# The packages are Ubuntu's as its snapshot archive stood at 20261201T000000Z, so every build installs the same
# versions. The HTTP rows pin /usr/bin/openssl, libssl.so.3 and libcrypto.so.3 by sha256: those are openssl and
# libssl3t64 3.0.13-0ubuntu3.16, the versions that snapshot lists. Moving the snapshot is a change of its own, with
# those digests read again. The oracle Git built in this image is pinned by digest too (den-oracle.toml).
# The image fetches nothing: it is built with no network. Every .deb it installs is a file of
# ci/oracle-inputs.lock, which names each by its size and SHA512 from Ubuntu's signed Packages index for that
# snapshot; tools/oracle-inputs fetches them into ci/inputs/debs/ before the build (the Actions cache,
# Launchpad's librarian, the snapshot or the archive's pool) and takes no other bytes. ci/oracle-packages.lock
# names every package the image must then hold.
# The locked files are amd64 packages, so the image is built for amd64, as the hosted gate and the pool build it;
# on another architecture the build stops by name.
COPY inputs/debs/ /pins/debs/
RUN [ "$(dpkg --print-architecture)" = amd64 ] || { echo "oracle.Containerfile: amd64 only (the locked packages are amd64)"; exit 1; } \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends /pins/debs/*.deb \
 && dpkg-query -W -f='package ${Package} ${Version}\n' openssl libssl3t64 libssl-dev \
 && rm -rf /var/lib/apt/lists/* /pins
ENV LC_ALL=C CARGO_INCREMENTAL=0
WORKDIR /work/den
