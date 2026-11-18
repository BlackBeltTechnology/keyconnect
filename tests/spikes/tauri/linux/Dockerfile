# Spike 2.15: Linux (Debian bookworm) build + run environment for the Tauri spike app.
FROM rust:1-bookworm
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev libxdo-dev libssl-dev \
      build-essential file nodejs npm xvfb xauth dbus dbus-x11 dunst libnotify-bin sudo rpm \
    && rm -rf /var/lib/apt/lists/*
RUN npm i -g @tauri-apps/cli@2.12.5
# fake StatusNotifierWatcher/host for the tray probe (sni_watcher.py)
RUN apt-get update && apt-get install -y --no-install-recommends python3-dbus python3-gi && rm -rf /var/lib/apt/lists/*
