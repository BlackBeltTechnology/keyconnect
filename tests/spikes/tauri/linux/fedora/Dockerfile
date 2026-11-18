# Spike 2.15 (throwaway): Fedora runtime to install the spike .rpm and let the updater run `rpm -U`.
FROM fedora:42
RUN dnf -y install webkit2gtk4.1 libappindicator-gtk3 xorg-x11-server-Xvfb dbus-x11 dbus-tools sudo python3 \
    && dnf clean all
