# keyconnect-installers: the release file set of one version (installers, update files + .sig, detached GPG
# signatures, SHA256SUMS, GPG public key) on a minimal image with `cp`. Built only by the release workflow with the
# signed set as build context; `installers-init` copies /installers/. into the downloads volume.
FROM busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec
COPY . /installers/
