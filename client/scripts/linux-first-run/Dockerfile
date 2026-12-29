# client/scripts/linux-first-run.sh. `build`: Tauri bundles on Ubuntu 24.04; `desktop`: a plain desktop without any
# development package, so installing the .deb proves its dependencies.
FROM ubuntu:24.04 AS build
ENV DEBIAN_FRONTEND=noninteractive PATH=/root/.cargo/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends build-essential curl ca-certificates file \
      xz-utils xdg-utils libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev >/dev/null
RUN curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain 1.100.0
COPY --from=node:24-bookworm-slim /usr/local /usr/local
RUN npm i -g @tauri-apps/cli@2.12.5

FROM ubuntu:24.04 AS desktop
ENV DEBIAN_FRONTEND=noninteractive PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends ca-certificates xvfb openbox dbus-x11 \
      gnome-keyring libsecret-tools xdotool x11-utils imagemagick xdg-utils desktop-file-utils libglib2.0-bin fuse3 \
      at-spi2-core python3-gi gir1.2-atspi-2.0 libnss3-tools socat curl sudo fonts-dejavu-core gsettings-desktop-schemas >/dev/null
COPY --from=node:24-bookworm-slim /usr/local /usr/local
RUN mkdir -p /opt/pw && cd /opt/pw && npm init -y >/dev/null && npm i --silent playwright@1.65.1 \
      && npx playwright install --with-deps chromium >/dev/null
RUN useradd -m -s /bin/bash ana && echo 'user_allow_other' >> /etc/fuse.conf
