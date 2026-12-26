#!/bin/sh
# Подписанное обновление: поднимает app/VERSION, складывает архив в release/. Публикация - отдельно, git push.
set -eu
cd "$(dirname "$0")"
.venv/bin/python -m unittest -q tests/test_app.py 2>/dev/null || { echo "Тесты не прошли" >&2; exit 1; }
V=$(($(cat app/VERSION) + 1)); echo "$V" >app/VERSION
mkdir -p release
COPYFILE_DISABLE=1 tar --no-xattrs -C app --exclude __pycache__ --exclude vendor --exclude covers --exclude session.sh --exclude boot.sh --exclude allowed_signers -czf "release/kids-$V.tar.gz" .
printf '{"version": %s, "sha256": "%s"}\n' "$V" "$(shasum -a 256 "release/kids-$V.tar.gz" | cut -d' ' -f1)" >release/manifest.json
ssh-keygen -q -Y sign -f "$HOME/.ssh/kids_update" -n kids-update <release/manifest.json >release/manifest.json.sig
echo "release/kids-$V.tar.gz готов"
