#!/bin/sh
# Запуск с экрана планшета (из ~/.profile на tty1): ждёт видеочип и повторяет, пока экран не откроется.
# Ctrl+Q с клавиатуры в детском режиме оставляет метку и возвращает в консоль.
R="${XDG_RUNTIME_DIR:-/tmp}"
i=0
while [ $i -lt 60 ] && ! grep -qs '^connected' /sys/class/drm/card*-LVDS-*/status; do sleep 0.5; i=$((i + 1)); done
rm -f "$R/kids-exit"
[ -e "$HOME/kids-debug" ] && export KIDS_DEBUG=1
while :; do
    startx "$HOME/kids/session.sh" >"$R/kids-x.log" 2>&1
    [ -e "$R/kids-exit" ] && break
    sleep 3
done
