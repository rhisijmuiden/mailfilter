#!/usr/bin/env bash
# Build the Mailfilter installer ISO: a bootable image (BIOS and UEFI, CD/DVD or USB stick)
# that installs Debian 13 with Mailfilter already installed on a physical server or VM,
# without internet. After the restart the setup wizard in the web interface takes over.
#
#   sudo appliance/iso/build.sh [--branch main|test] [--out DIR]
#
# Needs Docker, squashfs-tools, xorriso, mtools, grub-pc-bin and grub-efi-amd64-bin, and
# about 15 GB of free disk. Makes mailfilter-<production|test>_amd64.iso (+ .sha256):
#   1. the Mailfilter system: appliance/build.sh --flavor iso (the same install as the
#      Proxmox template, plus a kernel, firmware and boot loader packages)
#   2. a small live system with the installer (appliance/iso/Dockerfile.installer)
#   3. a hybrid ISO with a GRUB boot menu for BIOS and UEFI (grub-mkrescue)
set -Eeuo pipefail

SRC=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*'
BRANCH=""; OUT=$SRC/appliance/out
while [[ $# -gt 0 ]]; do
  case $1 in
    --branch) BRANCH=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    -h|--help) sed -n '2,14p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done
[[ $EUID -eq 0 ]] || { echo "Run as root (sudo)" >&2; exit 1; }
for c in docker mksquashfs xorriso mformat grub-mkrescue; do
  command -v "$c" >/dev/null || { echo "$c is needed" >&2; exit 1; }
done
[[ -d /usr/lib/grub/i386-pc && -d /usr/lib/grub/x86_64-efi ]] || { echo "grub-pc-bin and grub-efi-amd64-bin are needed" >&2; exit 1; }

[[ -n $BRANCH ]] || BRANCH=$(git -C "$SRC" rev-parse --abbrev-ref HEAD)
[[ $BRANCH == main || $BRANCH == test ]] || { echo "The ISO follows main or test, not '$BRANCH' (use --branch)" >&2; exit 1; }
VERSION=$(head -1 "$SRC/VERSION")
CHANNEL=$([[ $BRANCH == main ]] && echo production || echo test)
NAME=mailfilter-$CHANNEL
WORK=$(mktemp -d /var/tmp/mf-iso.XXXXXX)
IMG=mf-iso-installer-$$
CT=mf-iso-installer-$$
cleanup() {
  docker rm -f "$CT" >/dev/null 2>&1 || true
  docker rmi -f "$IMG" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
mkdir -p "$OUT"

say "1/3 Mailfilter system (Debian 13 with Mailfilter installed)"
bash "$SRC/appliance/build.sh" --branch "$BRANCH" --flavor iso --out "$WORK"
PAYLOAD=$WORK/$NAME-rootfs.squashfs
[[ -s $PAYLOAD ]] || { echo "No $PAYLOAD" >&2; exit 1; }

say "2/3 Installer live system"
docker build --pull -q -t "$IMG" -f "$SRC/appliance/iso/Dockerfile.installer" "$SRC/appliance/iso"
docker create --name "$CT" "$IMG" >/dev/null
R=$WORK/installer
mkdir -p "$R"
docker export "$CT" | tar -C "$R" --numeric-owner -xpf -
rm -f "$R/.dockerenv"
echo mailfilter-installer >"$R/etc/hostname"
printf '127.0.0.1\tlocalhost mailfilter-installer\n::1\t\tlocalhost ip6-localhost ip6-loopback\n' >"$R/etc/hosts"
: >"$R/etc/resolv.conf"
: >"$R/etc/machine-id"

say "3/3 ISO"
I=$WORK/iso
mkdir -p "$I/live" "$I/mailfilter" "$I/boot/grub"
cp -L "$R"/boot/vmlinuz-* "$I/live/vmlinuz"
cp -L "$R"/boot/initrd.img-* "$I/live/initrd.img"
rm -rf "${R:?}/boot/"*
mksquashfs "$R" "$I/live/filesystem.squashfs" -comp zstd -Xcompression-level 19 -b 1M -noappend -quiet -xattrs
mv "$PAYLOAD" "$I/mailfilter/rootfs.squashfs"
echo "$VERSION ($CHANNEL, $(git -C "$SRC" rev-parse --short HEAD))" >"$I/mailfilter/version"
sed -e "s/@VERSION@/$VERSION/g" -e "s/@CHANNEL@/$CHANNEL/g" "$SRC/appliance/iso/grub.cfg" >"$I/boot/grub/grub.cfg"
# A volume label without spaces; live-boot finds the medium by its /live folder. Arguments
# after -- are xorriso commands (not mkisofs options); every file is below 4 GB.
LABEL=MAILFILTER_${VERSION//./_}
ISO=$OUT/${NAME}_amd64.iso
rm -f "$ISO"
grub-mkrescue -o "$ISO" "$I" -- -volid "${LABEL:0:32}" >"$WORK/mkrescue.log" 2>&1 \
  || { cat "$WORK/mkrescue.log" >&2; exit 1; }
(cd "$OUT" && sha256sum "$(basename "$ISO")" >"$(basename "$ISO").sha256")
say "Done: $ISO ($(du -h "$ISO" | cut -f1))"
