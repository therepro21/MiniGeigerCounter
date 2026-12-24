#!/usr/bin/env bash
set -euo pipefail

APP_DIR=/opt/minigeiger
DATA_DIR=/var/lib/minigeiger
SERVICE_USER=minigeiger

if [[ $EUID -ne 0 ]]; then echo "Bitte mit sudo ausführen."; exit 1; fi
if ! command -v apt-get >/dev/null; then echo "Raspberry Pi OS/Debian erwartet."; exit 1; fi

apt-get update
# USB audio devices sold as "mini sound cards" normally use the kernel driver
# snd-usb-audio.  These packages provide ALSA device discovery, mixer profiles
# and diagnostics; no vendor binary driver is installed.
apt-get install --no-upgrade -y python3 python3-venv python3-pip python3-gpiozero python3-lgpio portaudio19-dev libportaudio2 \
  libasound2 alsa-utils alsa-ucm-conf usbutils kmod git sudo ca-certificates
modprobe snd-usb-audio || true
install -d /etc/modules-load.d
printf '%s\n' 'snd-usb-audio' > /etc/modules-load.d/minigeiger-usb-audio.conf
id -u "$SERVICE_USER" >/dev/null 2>&1 || useradd --system --home "$DATA_DIR" --create-home --shell /usr/sbin/nologin "$SERVICE_USER"
install -d -o "$SERVICE_USER" -g "$SERVICE_USER" "$DATA_DIR"
install -d "$APP_DIR"
exec 9>/run/minigeiger-install.lock
flock -n 9 || exit 1
[[ -f "$DATA_DIR/config.json" ]] || install -o "$SERVICE_USER" -g "$SERVICE_USER" -m 600 config.example.json "$DATA_DIR/config.json"
release=$(mktemp -d "$APP_DIR/build.XXXXXXXX")
tools=$(mktemp -d)
unit=/etc/systemd/system/minigeiger.service
keep=0
cleanup() {
  rm -r -- "$tools"
  if [[ $keep == 0 && "$release" == "$APP_DIR"/build.???????? ]]; then
    rm -r -- "$release"
  fi
}
trap cleanup EXIT
chmod 755 "$release"
cp -r app.py VERSION requirements.txt static test_monitor.py verify.py "$release/"
python3 -m venv "$release/.venv"
py="$release/.venv/bin/python"
"$py" -m pip install -U pip setuptools wheel
"$py" -m pip install -U --upgrade-strategy eager -r "$release/requirements.txt"
"$py" -m pip check
"$py" -m pip freeze --all > "$release/installed.txt"
python3 -m venv "$tools/audit"
"$tools/audit/bin/python" -m pip install -U pip-audit
site=$("$py" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
rc=0
"$tools/audit/bin/pip-audit" --strict --path "$site" -f json -o "$tools/report.json" || rc=$?
python3 verify.py audit "$tools/report.json" "$rc"
# Make distro GPIO bindings available after resolving isolated dependencies.
sed -i 's/^include-system-site-packages = false/include-system-site-packages = true/' "$release/.venv/pyvenv.cfg"
chmod -R a+rX "$release"
(cd "$release" && runuser -u minigeiger -- "$py" -B -m unittest -v test_monitor)
runuser -u minigeiger -- "$py" -B "$release/verify.py" pre
getent group gpio >/dev/null || groupadd --system gpio
usermod -aG audio,gpio "$SERVICE_USER"
install -d -m 755 /etc/minigeiger
if [[ ! -s /etc/minigeiger/update-code ]]; then
  (umask 077; python3 -c 'import secrets; print(secrets.token_hex(16))' > /etc/minigeiger/update-code)
fi
chown root:minigeiger /etc/minigeiger/update-code
chmod 640 /etc/minigeiger/update-code
chmod 600 "$DATA_DIR/config.json"
install -m 755 minigeiger-update /usr/local/sbin/minigeiger-update
install -m 644 minigeiger-update.service minigeiger-update.path /etc/systemd/system/
if grep -qxF 'minigeiger ALL=(root) NOPASSWD: /usr/local/sbin/minigeiger-update' /etc/sudoers.d/minigeiger-update 2>/dev/null; then
  unlink /etc/sudoers.d/minigeiger-update
fi
# A former manual `systemctl mask minigeiger` leaves a /dev/null symlink at
# this path. Remove that mask before installing the actual unit file.
systemctl unmask minigeiger.service || true
if [[ -f "$unit" ]]; then cp "$unit" "$APP_DIR/previous.service"; fi
keep=1
sed "s|/opt/minigeiger|$release|g" minigeiger.service > "$unit"
systemctl daemon-reload
# `enable --now` does not restart an already active service. A real restart is
# required after every installation so the running Python process loads app.py.
systemctl enable --now minigeiger-update.path
systemctl enable minigeiger.service
if ! systemctl restart minigeiger.service || ! "$py" "$release/verify.py" post ||
   ! (cd "$release" && runuser -u minigeiger -- "$py" -B -m unittest test_monitor); then
  echo "Starttest fehlgeschlagen"
  if [[ -f "$APP_DIR/previous.service" ]]; then
    cp "$APP_DIR/previous.service" "$unit"
    systemctl daemon-reload
    systemctl restart minigeiger.service
    keep=0
    echo "Vorherige Dienstdatei wiederhergestellt"
  fi
  exit 1
fi
for old in "$APP_DIR"/build.????????; do
  [[ -d "$old" && ! -L "$old" && "$old" != "$release" && -f "$old/installed.txt" ]] || continue
  if [[ -f "$APP_DIR/previous.service" ]] && ! grep -Fq "$old/" "$APP_DIR/previous.service"; then
    rm -r -- "$old"
  fi
done
echo "Fertig. Installierte Versionen: $release/installed.txt"
echo "Erkannte ALSA-Aufnahmegeräte:"
arecord -l || true
