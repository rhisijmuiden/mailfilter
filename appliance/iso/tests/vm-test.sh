#!/usr/bin/env bash
# Tests a built Mailfilter ISO in QEMU, the way a server would use it:
#   1. the ISO boots from its own boot menu (GRUB on BIOS or UEFI) into the live system
#   2. the installer puts Mailfilter on an empty virtual disk (unattended: mf.auto=1)
#   3. the installed disk starts on its own, the first boot makes a one-time password and
#      the setup wizard answers on port 8080 (and the template login admin / Mailfilter
#      does not work there)
# Run by CI after appliance/iso/build.sh. Uses KVM when /dev/kvm is there.
#
#   appliance/iso/tests/vm-test.sh ISO bios|uefi
set -Eeuo pipefail
ISO=$(readlink -f "${1:?ISO}"); FW=${2:?bios or uefi}
[[ $FW == bios || $FW == uefi ]] || { echo "firmware is bios or uefi" >&2; exit 1; }
W=$(mktemp -d /var/tmp/mf-iso-test.XXXXXX)
PORT=$((18000 + RANDOM % 1000))
QPID=""
cleanup() { [[ -n $QPID ]] && kill "$QPID" 2>/dev/null; rm -rf "$W"; }
trap cleanup EXIT
fail() { echo "FAIL ($FW): $*" >&2; for f in "$W"/*.log; do [[ -f $f ]] && { echo "--- $(basename "$f")"; tail -n 80 "$f"; }; done >&2; exit 1; }
say() { printf '\n== %s (%s)\n' "$*" "$FW"; }

ACCEL=(-machine q35 -cpu max)
if [[ -w /dev/kvm ]]; then ACCEL=(-machine "q35,accel=kvm" -cpu host); else echo "No KVM: this is slow"; fi
FIRMWARE=()
if [[ $FW == uefi ]]; then
  code=""; vars=""
  for c in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/ovmf/OVMF.fd; do [[ -f $c ]] && { code=$c; break; }; done
  for v in /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd; do [[ -f $v ]] && { vars=$v; break; }; done
  [[ -n $code && -n $vars ]] || { echo "OVMF (package ovmf) is needed" >&2; exit 1; }
  cp "$vars" "$W/vars.fd"
  FIRMWARE=(-drive "if=pflash,format=raw,readonly=on,file=$code" -drive "if=pflash,format=raw,file=$W/vars.fd")
fi
QEMU=(qemu-system-x86_64 "${ACCEL[@]}" -m 4096 -smp 2 "${FIRMWARE[@]}" -display none -no-reboot)

# wait_for FILE PATTERN SECONDS: until the serial log shows PATTERN, or QEMU stops.
wait_for() {
  local f=$1 pat=$2 n=$3 i
  for ((i = 0; i < n; i += 5)); do
    grep -qa -- "$pat" "$f" 2>/dev/null && return 0
    kill -0 "$QPID" 2>/dev/null || { grep -qa -- "$pat" "$f" 2>/dev/null && return 0; return 1; }
    sleep 5
  done
  return 1
}
stop_vm() { kill "$QPID" 2>/dev/null || true; wait "$QPID" 2>/dev/null || true; QPID=""; }

say "Boot menu of the ISO"
"${QEMU[@]}" -cdrom "$ISO" -serial "file:$W/menu.log" &
QPID=$!
# GRUB waits 10 seconds; the live system then starts the installer, which writes one line
# to the serial console (the kernel itself is quiet in the default entry).
wait_for "$W/menu.log" "Mailfilter installer started" 300 || {
  grep -qa "Kernel panic" "$W/menu.log" && fail "kernel panic in the live system"
  fail "the ISO did not start the installer from its boot menu"
}
stop_vm
echo "ok: GRUB menu -> kernel -> live system -> installer"

say "Unattended install on an empty disk"
xorriso -osirrox on -indev "$ISO" -extract /live/vmlinuz "$W/vmlinuz" -extract /live/initrd.img "$W/initrd.img" >/dev/null 2>&1 \
  || fail "cannot read the kernel from the ISO"
qemu-img create -q -f qcow2 "$W/disk.qcow2" 20G
"${QEMU[@]}" -cdrom "$ISO" -drive "file=$W/disk.qcow2,if=virtio,format=qcow2" \
  -kernel "$W/vmlinuz" -initrd "$W/initrd.img" \
  -append "boot=live live-media-path=/live console=ttyS0,115200 mf.auto=1 mf.disk=/dev/vda mf.done=poweroff" \
  -serial "file:$W/install.log" &
QPID=$!
start=$SECONDS
wait_for "$W/install.log" "MAILFILTER-INSTALL-OK\|\[mf-install\] done" 2400 || fail "the installer did not finish"
grep -qa "FAILED at" "$W/install.log" && fail "the installer failed"
grep -a '\[mf-install\]' "$W/install.log" | tr -d '\r'
for _ in $(seq 60); do kill -0 "$QPID" 2>/dev/null || break; sleep 2; done
stop_vm
echo "ok: installed in $((SECONDS - start))s"

say "First start from the disk"
# The disk alone: no ISO, no kernel from outside. Port 8080 of the guest on $PORT here.
"${QEMU[@]}" -drive "file=$W/disk.qcow2,if=virtio,format=qcow2" \
  -netdev "user,id=n0,hostfwd=tcp:127.0.0.1:$PORT-:8080" -device virtio-net-pci,netdev=n0 \
  -serial "file:$W/firstboot.log" &
QPID=$!
S=http://127.0.0.1:$PORT
J=(-H 'Content-Type: application/json' -H 'X-Requested-With: mailfilter')
up=0
for i in $(seq 180); do
  if curl -sf --max-time 5 "$S/api/health" >/dev/null 2>&1; then up=1; break; fi
  kill -0 "$QPID" 2>/dev/null || fail "the installed system stopped (no boot loader?)"
  (( i % 12 == 0 )) && echo "  waiting for the setup wizard ($((i * 5))s)"
  sleep 5
done
[[ $up == 1 ]] || fail "the setup wizard did not answer on port 8080 within 15 minutes"
echo "ok: setup wizard answers on port 8080"
code=$(curl -s -o /dev/null -w '%{http_code}' "${J[@]}" -X POST "$S/api/auth/login" -d '{"email":"admin","password":"Mailfilter"}')
[[ $code == 401 || $code == 403 ]] || fail "admin / Mailfilter gives HTTP $code: the ISO must start with a one-time password"
echo "ok: no fixed first password (HTTP $code)"
stop_vm
echo "PASS ($FW)"
