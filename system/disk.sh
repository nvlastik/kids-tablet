#!/bin/sh
# Проверка SSD целиком, лечение раздела данных, быстрая загрузка. sudo sh disk.sh <пользователь>
# Систему (sda1) только читает. Раздел /data при сбойных секторах пересоздаёт, содержимое возвращает.
set -eu
U="${1:?укажи пользователя}"
[ "$(id -u)" = 0 ] || { echo "Запусти через sudo" >&2; exit 1; }
H=$(getent passwd "$U" | cut -d: -f6); OUT="$H/disk"; mkdir -p "$OUT"
DATA=$(blkid -L kidsdata); DISK=/dev/$(lsblk -no PKNAME "$DATA")
[ "$DATA" != "$(findmnt -no SOURCE /)" ] && [ -b "$DISK" ]

echo "== Лишний драйвер видеокарты"
echo 'blacklist amdgpu' >/etc/modprobe.d/kids-video.conf
update-initramfs -u

echo "== Состояние SSD"
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends smartmontools >/dev/null
systemctl disable --now smartmontools.service smartd.service 2>/dev/null || true
smartctl -x "$DISK" >"$OUT/smart.txt" 2>&1 || true

echo "== Читаю весь диск, это несколько минут"
badblocks -sv -b 4096 -c 512 -o "$OUT/bad-disk.txt" "$DISK" || true
echo "Сбойных блоков на диске: $(wc -l <"$OUT/bad-disk.txt")"

badblocks -b 4096 -c 512 -o "$OUT/bad-data-before.txt" "$DATA" || true
if [ -s "$OUT/bad-data-before.txt" ]; then
    echo "== Лечу раздел данных: сбойных блоков $(wc -l <"$OUT/bad-data-before.txt")"
    BK=/root/kids-data-backup
    [ ! -e "$BK" ] || { echo "Уже есть $BK, разберись с ним вручную" >&2; exit 1; }
    systemctl stop getty@tty1
    sleep 3
    cp -a /data "$BK"
    umount /data
    badblocks -wsv -b 4096 -t 0x00 -o "$OUT/bad-data-after.txt" "$DATA" || true
    if [ -s "$OUT/bad-data-after.txt" ]; then mkfs.ext4 -q -F -b 4096 -L kidsdata -l "$OUT/bad-data-after.txt" "$DATA"
    else mkfs.ext4 -q -F -b 4096 -L kidsdata "$DATA"; fi
    udevadm settle
    mount /data
    cp -a "$BK/." /data/
    sync
    diff -r "$BK" /data -x lost+found && mv "$BK" "$BK.done-$(date +%s)"
    echo "Осталось сбойных: $(wc -l <"$OUT/bad-data-after.txt")"
fi
dmesg >"$OUT/dmesg.txt"
chown -R "$U:$U" "$OUT"
sync
echo; echo "Готово, перезагружаю"
