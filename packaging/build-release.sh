#!/usr/bin/env bash
# Builds the Linux release files in dist/ and checks them:
#   hotscribe-vX.Y.Z-linux.tar.gz  bin/, lib/, systemd/, icons/, desktop/, gkeybind/, install.sh,
#                                  README.md, LICENSE, version.txt
#   SHA256SUMS                     checksum of the tarball
#   PKGBUILD                       packaging/PKGBUILD with the version and checksum filled in
# Usage: packaging/build-release.sh [vX.Y.Z]   (default: version.txt; must match it)
# The tarball holds the committed files of HEAD (git archive), so modes are kept
# and stray local files never ship.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."

die() { echo "build-release: $*" >&2; exit 1; }

current=$(tr -d '[:space:]' < version.txt)
version=${1:-$current}
version=${version#v}
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "bad version '$version'"
[[ $version == "$current" ]] || die "asked for $version but version.txt says $current"

name=hotscribe-v$version
tarball=$name-linux.tar.gz
contents=(bin lib systemd icons desktop gkeybind install.sh README.md LICENSE version.txt)
required=(bin/hotscribe bin/hotscribe-stream bin/hotscribe-server bin/hotscribe-tray bin/g4-dictate
          lib/hotscribe_common.py systemd/hotscribe.service systemd/hotscribe-server.service
          icons/hotscribe.svg icons/hotscribe-idle.svg icons/hotscribe-dictating.svg
          icons/hotscribe-finishing.svg icons/hotscribe-error.svg desktop/hotscribe.desktop
          gkeybind/release-actions.patch gkeybind/gkeybind.example.yml
          install.sh README.md LICENSE version.txt)
executables=(bin/hotscribe bin/hotscribe-stream bin/hotscribe-server bin/hotscribe-tray bin/g4-dictate install.sh)

rm -rf dist
mkdir -p dist
git -c tar.umask=0022 archive --format=tar --prefix="$name/" HEAD -- "${contents[@]}" | gzip -9n > "dist/$tarball"
(cd dist && sha256sum "$tarball" > SHA256SUMS)
sum=$(cut -d' ' -f1 dist/SHA256SUMS)
sed -e "s/^pkgver=.*/pkgver=$version/" -e "s/^sha256sums=.*/sha256sums=('$sum')/" packaging/PKGBUILD > dist/PKGBUILD

# --- checks ------------------------------------------------------------------------
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
tar -xzf "dist/$tarball" -C "$tmp"
root=$tmp/$name
[[ $(ls "$tmp") == "$name" ]] || die "tarball must contain only $name/"

expected=$(git ls-files -- "${contents[@]}" | sort)
actual=$(cd "$root" && find . -type f -o -type l | sed 's|^\./||' | sort)
[[ $expected == "$actual" ]] || die "tarball contents differ from the committed files:
$(diff <(echo "$expected") <(echo "$actual") || true)"
for f in "${required[@]}"; do [[ -f $root/$f ]] || die "missing $f"; done
for f in "${executables[@]}"; do [[ -x $root/$f ]] || die "$f is not executable"; done
[[ $(tr -d '[:space:]' < "$root/version.txt") == "$version" ]] || die "version.txt in the tarball is not $version"
grep -q "^pkgver=$version\$" dist/PKGBUILD || die "PKGBUILD pkgver not set"
grep -q "^sha256sums=('$sum')\$" dist/PKGBUILD || die "PKGBUILD checksum not set"
(cd dist && sha256sum -c --quiet SHA256SUMS)
"$root/install.sh" --help > /dev/null || die "install.sh --help failed"
for f in bin/hotscribe-stream bin/hotscribe-tray lib/hotscribe_common.py; do
  python3 -c 'import ast, sys; ast.parse(open(sys.argv[1]).read())' "$root/$f" || die "$f does not parse"
done
# hotscribe-stream and hotscribe-tray find lib/ next to bin/; the tray's --help works without PySide6
python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import hotscribe_common' "$root/lib" \
  || die "lib/hotscribe_common.py does not import"
python3 -I "$root/bin/hotscribe-tray" --help > /dev/null || die "hotscribe-tray --help failed"
[[ $("$root/install.sh" --list-models | wc -l) -gt 30 ]] || die "install.sh --list-models lists no models"
if command -v desktop-file-validate > /dev/null; then desktop-file-validate "$root/desktop/hotscribe.desktop"; fi
bash -n "$root/bin/hotscribe" && bash -n "$root/bin/hotscribe-server" && bash -n "$root/install.sh"

echo "built and checked:"
ls -l dist
