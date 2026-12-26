#!/bin/sh
# Защита от выдёргивания вилки: система только для чтения, изменения живут в памяти до перезагрузки.
# Включить: sudo sh lock.sh on   Выключить для обслуживания: sudo sh lock.sh off. Затем reboot.
set -eu
[ "$(id -u)" = 0 ] || { echo "Запусти через sudo" >&2; exit 1; }
CONF=/etc/overlayroot.conf
locked() { [ "$(findmnt -no FSTYPE /)" = overlay ]; }
case "${1:-}" in
on)
    locked && { echo "Уже включено"; exit 0; }
    mountpoint -q /data && [ "$(findmnt -no LABEL /data)" = kidsdata ] || { echo "Раздел /data не подключён" >&2; exit 1; }
    [ -f "$CONF" ] || { echo "Нет пакета overlayroot" >&2; exit 1; }
    mkdir -p /etc/systemd/system/systemd-remount-fs.service.d
    cp "$(dirname "$(readlink -f "$0")")/remount.conf" /etc/systemd/system/systemd-remount-fs.service.d/kids.conf
    sed -i '/^overlayroot=/d' "$CONF"
    echo 'overlayroot="tmpfs:swap=0,recurse=0"' >>"$CONF"
    update-initramfs -u
    lsinitramfs "/boot/initrd.img-$(uname -r)" | grep -q overlayroot || { echo "Модуль не попал в загрузку, отменяю" >&2; sed -i '/^overlayroot=/d' "$CONF"; echo 'overlayroot=""' >>"$CONF"; update-initramfs -u; exit 1; }
    sync; echo "Включится после: sudo reboot";;
off)
    locked || { echo "Уже выключено"; exit 0; }
    overlayroot-chroot sh -c "sed -i '/^overlayroot=/d' $CONF; echo 'overlayroot=\"\"' >>$CONF; mount -t proc proc /proc 2>/dev/null || true; update-initramfs -u"
    sync; echo "Выключится после: sudo reboot";;
*) echo "lock.sh on|off" >&2; exit 2;;
esac
