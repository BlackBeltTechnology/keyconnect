#!/usr/bin/env bash
# WP-desktop L2 (12.35, 12.73), run by test_desktop_update.py inside the Linux images of spike 2.15: install the
# 0.9.0 bundle, run its `--update-check` twice as an unprivileged user against the test stack, print both result
# lines (RESULT1/RESULT2), the installed file's hash before/after (SHA0/SHA1) and every HTTP request seen (REQ).
# Usage: desktop_update_linux.sh appimage|deb|rpm   env: PORT (stack HTTP port), optional KC_ACCESS_TOKEN.
# Bundles in /bundles/0.9.0. 127.0.0.1:$PORT forwards to the host so the manifest's http://localhost URLs work.
set -u
mode=$1
python3 -u - "$PORT" >/tmp/requests.log 2>/dev/null <<'EOF' &
import re, socket, sys, threading
port = int(sys.argv[1])
srv = socket.socket()
srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", port))
srv.listen(64)
def pipe(a, b, log):
    try:
        while d := a.recv(65536):
            if log:
                for m in re.finditer(rb"(?:^|\r\n)(?:GET|POST|PUT|DELETE|HEAD) (\S+) HTTP/1", d):
                    print(m.group(1).decode(), flush=True)
            b.sendall(d)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
while True:
    c, _ = srv.accept()
    u = socket.create_connection(("host.docker.internal", port))
    threading.Thread(target=pipe, args=(c, u, True), daemon=True).start()
    threading.Thread(target=pipe, args=(u, c, False), daemon=True).start()
EOF
Xvfb :99 -screen 0 1280x800x24 >/dev/null 2>&1 &
useradd -m ana
sleep 1
case $mode in
  appimage)
    BIN=/home/ana/KeyConnect.AppImage
    cp /bundles/0.9.0/*.AppImage "$BIN" && chmod 755 "$BIN" && chown ana "$BIN" ;;
  deb)
    dpkg -i /bundles/0.9.0/*.deb >/dev/null && BIN=$(dpkg -L "$(dpkg-deb -f /bundles/0.9.0/*.deb Package)" | grep '^/usr/bin/.' | head -1) ;;
  rpm)
    dnf -y -q install /bundles/0.9.0/*.rpm >/dev/null 2>&1 && BIN=$(rpm -qlp /bundles/0.9.0/*.rpm | grep '^/usr/bin/' | head -1) ;;
esac
tok=${KC_ACCESS_TOKEN:+KC_ACCESS_TOKEN=$KC_ACCESS_TOKEN}
run() {
  su ana -c "export DISPLAY=:99 APPIMAGE_EXTRACT_AND_RUN=1 $tok; eval \$(dbus-launch --sh-syntax); \
    $BIN --update-check http://localhost:$PORT" </dev/null 2>/tmp/app.err | grep '^{' | tail -1
}
echo "SHA0 $(sha256sum "$BIN" | cut -c1-64)"
echo "RESULT1 $(run)"
echo "RESULT2 $(run)"
echo "SHA1 $(sha256sum "$BIN" | cut -c1-64)"
sleep 0.5
sed 's/^/REQ /' /tmp/requests.log
tail -5 /tmp/app.err | sed 's/^/ERR /'
