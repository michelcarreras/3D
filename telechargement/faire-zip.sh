#!/bin/sh
# Reconstruit l'archive proposée au téléchargement, à partir de kit/ au dernier commit (fins de ligne Windows).
set -e
racine=$(git rev-parse --show-toplevel)
tmp=$(mktemp -d)
git -C "$racine" archive --format=tar HEAD kit | tar x -C "$tmp"
mv "$tmp/kit" "$tmp/essai-3d"
rm -f "$racine/telechargement/kit-essai-3d.zip"
(cd "$tmp" && zip -qr "$racine/telechargement/kit-essai-3d.zip" essai-3d)
rm -rf "$tmp"
