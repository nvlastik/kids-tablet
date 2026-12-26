#!/bin/sh
# Системная часть детского планшета (Debian 13, Acer W500). Запуск: sudo sh setup.sh <пользователь>
# Можно запускать повторно. Сеть и раздел данных переключаются после перезагрузки.
set -eu
U="${1:?укажи пользователя}"
[ "$(id -u)" = 0 ] || { echo "Запусти через sudo" >&2; exit 1; }
[ "$U" != root ] && id "$U" >/dev/null
. /etc/os-release
[ "$ID$VERSION_ID" = debian13 ] || { echo "Нужен Debian 13" >&2; exit 1; }
H=$(getent passwd "$U" | cut -d: -f6)
[ -f "$H/kids/session.sh" ] && [ -f "$H/kids/allowed_signers" ] || { echo "Сначала скопируй приложение (deploy.sh)" >&2; exit 1; }

echo "== Проверяю, что можно переносить"
IF=/etc/network/interfaces
SSID=$(sed -n 's/^[[:space:]]*wpa-ssid[[:space:]]*//p' $IF | head -1)
PSK=$(sed -n 's/^[[:space:]]*wpa-psk[[:space:]]*//p' $IF | head -1)
if [ -z "$SSID" ] && ! ls /data/nm/*.nmconnection >/dev/null 2>&1; then
    echo "Не нашла настройки Wi-Fi, ничего не меняю" >&2; exit 1
fi
DATA=$(blkid -L kidsdata || true)
if [ -z "$DATA" ]; then
    SWAP=$(blkid -t TYPE=swap -o device || true)
    [ "$(echo "$SWAP" | wc -w)" = 1 ] || { echo "Ожидала ровно один раздел подкачки, вижу: $SWAP" >&2; exit 1; }
    ROOTDISK=$(lsblk -no PKNAME "$(findmnt -no SOURCE /)")
    [ "$(lsblk -no PKNAME "$SWAP")" = "$ROOTDISK" ] || { echo "Подкачка не на системном диске" >&2; exit 1; }
    MB=$(($(blockdev --getsize64 "$SWAP") / 1048576))
    [ "$MB" -ge 500 ] && [ "$MB" -le 4096 ] || { echo "Странный размер подкачки: $MB МБ" >&2; exit 1; }
fi

echo "== Пакеты"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends network-manager polkitd wpasupplicant wireless-regdb overlayroot \
    dosfstools ca-certificates python3 openssh-client openssl

echo "== Раздел данных вместо подкачки"
if [ -z "$DATA" ]; then
    swapoff "$SWAP" || true
    [ -e /etc/fstab.before-kids ] || cp /etc/fstab /etc/fstab.before-kids
    sed -i -E '/^[^#][^[:space:]]*[[:space:]]+[^[:space:]]+[[:space:]]+swap[[:space:]]/d' /etc/fstab
    wipefs -a "$SWAP" >/dev/null
    mkfs.ext4 -q -L kidsdata "$SWAP"
fi
mkdir -p /data
grep -q '^LABEL=kidsdata' /etc/fstab || echo 'LABEL=kidsdata /data ext4 noatime,nodev,nosuid,noexec,commit=15,errors=remount-ro,nofail,x-systemd.device-timeout=10s 0 2' >>/etc/fstab
echo 'RESUME=none' >/etc/initramfs-tools/conf.d/resume
systemctl daemon-reload
mountpoint -q /data || mount /data
install -d -o "$U" -g "$U" -m 755 /data/kids
install -d -o root -g root -m 700 /data/nm
OLD="$H/.local/share/kids-tablet/state.json"
[ -f /data/kids/state.json ] || [ ! -f "$OLD" ] || install -o "$U" -g "$U" -m 600 "$OLD" /data/kids/state.json

echo "== Wi-Fi: NetworkManager, профили на разделе данных"
cat >/etc/NetworkManager/conf.d/kids.conf <<'E'
[keyfile]
path=/data/nm
[connection]
wifi.powersave=2
[device]
wifi.scan-rand-mac-address=no
E
if [ -n "$SSID" ]; then
    if [ -n "$PSK" ]; then
        nmcli --offline connection add type wifi con-name "$SSID" ssid "$SSID" connection.autoconnect-retries 0 \
            wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PSK" >/data/nm/first.nmconnection.new
    else
        nmcli --offline connection add type wifi con-name "$SSID" ssid "$SSID" connection.autoconnect-retries 0 >/data/nm/first.nmconnection.new
    fi
    [ -s /data/nm/first.nmconnection.new ]
    chmod 600 /data/nm/first.nmconnection.new
    mv /data/nm/first.nmconnection.new /data/nm/first.nmconnection
    [ -e /root/interfaces.before-kids ] || cp $IF /root/interfaces.before-kids
    chmod 600 /root/interfaces.before-kids
    printf 'auto lo\niface lo inet loopback\n' >$IF
fi
mkdir -p /etc/systemd/system/NetworkManager.service.d /etc/systemd/system/getty@tty1.service.d
printf '[Unit]\nAfter=data.mount\n' >/etc/systemd/system/NetworkManager.service.d/data.conf
systemctl enable NetworkManager
systemctl disable NetworkManager-wait-online.service 2>/dev/null || true
echo 'options cfg80211 ieee80211_regdom=RU' >/etc/modprobe.d/kids-wifi.conf
echo 'blacklist amdgpu' >/etc/modprobe.d/kids-video.conf  # чипу нужен radeon, а amdgpu задерживает загрузку на 46 с

echo "== Права: Wi-Fi и выключение с экрана"
mkdir -p /etc/polkit-1/rules.d
cat >/etc/polkit-1/rules.d/50-kids.rules <<E
polkit.addRule(function(action, subject) {
    if (subject.user == "$U" && (action.id.indexOf("org.freedesktop.NetworkManager.") == 0 ||
        action.id == "org.freedesktop.login1.power-off" || action.id == "org.freedesktop.login1.reboot")) return polkit.Result.YES;
});
E

echo "== Флешка: сама, только чтение"
cat >/etc/udev/rules.d/90-kids-usb.rules <<'E'
ACTION!="add", GOTO="kids_end"
SUBSYSTEM!="block", GOTO="kids_end"
ENV{ID_BUS}!="usb", GOTO="kids_end"
ENV{ID_FS_USAGE}!="filesystem", GOTO="kids_end"
ENV{KIDS_OPT}="ro,nosuid,nodev,noexec"
ENV{KIDS_TYPE}="$env{ID_FS_TYPE}"
ENV{ID_FS_TYPE}=="vfat", ENV{KIDS_OPT}="ro,nosuid,nodev,noexec,utf8=1,umask=022"
ENV{ID_FS_TYPE}=="exfat", ENV{KIDS_OPT}="ro,nosuid,nodev,noexec,umask=022"
ENV{ID_FS_TYPE}=="ntfs", ENV{KIDS_TYPE}="ntfs3", ENV{KIDS_OPT}="ro,nosuid,nodev,noexec,umask=022"
RUN+="/usr/bin/systemd-mount --no-block --collect --fsck=no --type=$env{KIDS_TYPE} --options=$env{KIDS_OPT} /dev/%k /run/kids-usb/%k"
LABEL="kids_end"
E
udevadm control --reload

echo "== Автовход и запуск"
printf '[Unit]\nAfter=data.mount\n[Service]\nExecStart=\nExecStart=-/sbin/agetty --autologin %s --noclear %%I $TERM\n' "$U" >/etc/systemd/system/getty@tty1.service.d/autologin.conf

echo "== Сон, крышка, журнал, лишние службы"
mkdir -p /etc/systemd/logind.conf.d /etc/systemd/journald.conf.d
printf '[Login]\nHandlePowerKey=poweroff\nHandleLidSwitch=ignore\nHandleLidSwitchExternalPower=ignore\nIdleAction=ignore\n' >/etc/systemd/logind.conf.d/kids.conf
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=16M\n' >/etc/systemd/journald.conf.d/kids.conf
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target 2>/dev/null
for s in apt-daily.timer apt-daily-upgrade.timer man-db.timer dpkg-db-backup.timer e2scrub_all.timer e2scrub_reap.service \
    anacron.service anacron.timer fstrim.timer bluetooth.service; do systemctl disable --now "$s" 2>/dev/null || true; done
echo 'kernel.panic = 10' >/etc/sysctl.d/60-kids.conf

echo "== SSH только по ключу"
if [ -s "$H/.ssh/authorized_keys" ]; then
    printf 'PermitRootLogin no\nPasswordAuthentication no\nKbdInteractiveAuthentication no\n' >/etc/ssh/sshd_config.d/10-kids.conf
    sshd -t
    systemctl reload ssh
fi

echo "== Загрузка"
mkdir -p /etc/default/grub.d
cat >/etc/default/grub.d/50-kids.cfg <<'E'
GRUB_TIMEOUT=1
GRUB_TIMEOUT_STYLE=menu
GRUB_CMDLINE_LINUX_DEFAULT="quiet loglevel=3"
GRUB_CMDLINE_LINUX="fsck.repair=yes"
E
update-initramfs -u
update-grub
sync
echo
echo "Готово. Перезагрузи: sudo reboot"
