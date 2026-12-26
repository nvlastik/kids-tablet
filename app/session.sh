#!/bin/sh
# Сеанс X11 (часть образа, обновлениями не меняется). Выбирает версию, перезапускает после сбоя
# и откатывает обновление, которое трижды не проработало минуту. Выход в консоль: Ctrl+Q (код 42).
BASE="$HOME/kids"
if [ -w /data/kids ]; then DATA=/data/kids; else DATA="$HOME/.local/share/kids-tablet"; fi
APPS="$DATA/app"
mkdir -p "$APPS"
LOG="${XDG_RUNTIME_DIR:-/tmp}/kids.log"
export KIDS_BASE="$BASE" KIDS_DATA="$DATA" PYTHONPATH="$BASE/vendor" KIDS_AUDIO="alsa/plughw:CARD=SB,DEV=0"
openbox &

number() { case "$1" in ''|*[!0-9]*) echo 0;; *) echo "$1";; esac; }

pick() {
    DIR="$BASE"; VER=0
    V=$(number "$(cat "$APPS/current" 2>/dev/null)")
    [ "$V" -gt "$(number "$(cat "$BASE/VERSION")")" ] && [ -f "$APPS/$V/kids.py" ] || return
    N=$(number "$(cat "$APPS/$V.tries" 2>/dev/null)")
    if [ "$N" -ge 3 ]; then
        touch "$APPS/$V.bad"
        P=$(ls "$APPS" | grep -E '^[0-9]+$' | sort -rn | while read -r p; do [ -e "$APPS/$p.bad" ] || { echo "$p"; break; }; done)
        echo "${P:-0}" >"$APPS/current"  # предыдущая рабочая версия, иначе версия из образа
        [ "${P:-0}" = 0 ] || pick
        return
    fi
    echo $((N + 1)) >"$APPS/$V.tries"
    DIR="$APPS/$V"; VER="$V"
}

while :; do
    xset s off -dpms
    # Система на максимум, весь диапазон отдаём кнопкам громкости в приложении.
    for c in Master Speaker Headphone; do amixer -q -c SB sset "$c" 100% unmute; done
    [ "$(stat -c %s "$LOG" 2>/dev/null || echo 0)" -gt 1000000 ] && : >"$LOG"
    pick
    echo "== $(date '+%F %T') версия $VER (0 - из образа)" >>"$LOG"
    python3 "$DIR/kids.py" >>"$LOG" 2>&1
    [ $? -eq 42 ] && { touch "${XDG_RUNTIME_DIR:-/tmp}/kids-exit"; break; }
    pkill -u "$(id -u)" -f 'kids-mpv-'
    sleep 1
done
