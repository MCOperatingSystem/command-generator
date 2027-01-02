#!/usr/bin/bash
# Builds the Command Generator's .deb (Debian, Ubuntu) into out/.  Usage: build-deb.sh VERSION
set -euo pipefail
version=$1
root=$(mktemp -d)
chmod 755 "$root"
install -Dm755 src/mcos-command-generator "$root/usr/bin/mcos-command-generator"
install -Dm644 -t "$root/usr/share/mcos-command-generator" src/mcgen_*.py
install -Dm644 -t "$root/usr/share/mcos-command-generator/data" data/minecraft/*.json.gz
install -Dm644 data/mcos-command-generator.desktop "$root/usr/share/applications/mcos-command-generator.desktop"
install -Dm644 data/mcos-command-generator.svg "$root/usr/share/icons/hicolor/scalable/apps/mcos-command-generator.svg"
install -Dm644 LICENSE "$root/usr/share/doc/mcos-command-generator/copyright"
mkdir -p "$root/DEBIAN"
cat > "$root/DEBIAN/control" <<CONTROL
Package: mcos-command-generator
Version: $version-1
Architecture: all
Maintainer: MC OS <noreply@github.com>
Depends: python3, python3-pyqt6
Section: games
Priority: optional
Homepage: https://github.com/MCOperatingSystem/command-generator
Description: Build any Minecraft command by picking from lists
 Every command of Minecraft Java Edition 1.14 to the newest release, with
 builders for give (names, lore, enchantments) and summon (names, gear,
 effects), in the right syntax for the version you play.
CONTROL
mkdir -p out
dpkg-deb --root-owner-group --build "$root" "out/mcos-command-generator_${version}-1_all.deb"
rm -rf "$root"
