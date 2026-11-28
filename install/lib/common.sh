# Shared helpers for the Mailfilter installer. Sourced by install.sh.
# shellcheck shell=bash disable=SC2034

MF_ETC=/etc/mailfilter
MF_LOG=/var/log/mailfilter-install.log

if [[ -t 1 ]]; then
  C_RESET=$'\e[0m'; C_BOLD=$'\e[1m'; C_DIM=$'\e[2m'
  C_OK=$'\e[32m'; C_WARN=$'\e[33m'; C_ERR=$'\e[31m'; C_ACC=$'\e[38;5;209m'
else
  C_RESET=""; C_BOLD=""; C_DIM=""; C_OK=""; C_WARN=""; C_ERR=""; C_ACC=""
fi

STEP_NO=0
# MF_PROGRESS=1 (the setup in the web interface): every line gets a marker the job runner reads,
# and the output of commands is shown as well, so the web page can show a live log.
if [[ ${MF_PROGRESS:-0} == 1 ]]; then
  step() { STEP_NO=$((STEP_NO + 1)); printf '@@STEP@@ %s\n' "$*"; log "STEP $STEP_NO: $*"; }
  info() { printf '@@INFO@@ %s\n' "$*"; log "INFO: $*"; }
  ok()   { printf '@@OK@@ %s\n' "$*"; log "OK: $*"; }
  warn() { printf '@@WARN@@ %s\n' "$*"; log "WARN: $*"; }
  die()  { printf '@@FAIL@@ %s\n' "$*"; log "FATAL: $*"; exit 1; }
else
  step() { STEP_NO=$((STEP_NO + 1)); printf '\n%s[%02d]%s %s%s%s\n' "$C_ACC" "$STEP_NO" "$C_RESET" "$C_BOLD" "$*" "$C_RESET"; log "STEP $STEP_NO: $*"; }
  info() { printf '     %s\n' "$*"; log "INFO: $*"; }
  ok()   { printf '     %s✓%s %s\n' "$C_OK" "$C_RESET" "$*"; log "OK: $*"; }
  warn() { printf '     %s!%s %s\n' "$C_WARN" "$C_RESET" "$*" >&2; log "WARN: $*"; }
  die()  { printf '\n%s✗ %s%s\n' "$C_ERR" "$*" "$C_RESET" >&2; log "FATAL: $*"; exit 1; }
fi
log()  { printf '%s %s\n' "$(date -Is)" "$*" >>"$MF_LOG" 2>/dev/null || true; }

# run CMD...: runs a command, sends its output to the install log, dies with a hint on failure.
run() {
  log "RUN: $*"
  if [[ ${MF_PROGRESS:-0} == 1 ]]; then
    printf '$ %s\n' "$*"
    if ! "$@" 2>&1 | tee -a "$MF_LOG"; then die "Command failed: $* (see $MF_LOG)"; fi
  elif ! "$@" >>"$MF_LOG" 2>&1; then
    die "Command failed: $* (see $MF_LOG)"
  fi
}

# ask VAR "Question" "default": prompt unless the variable is already set or we are non-interactive.
ask() {
  local var=$1 question=$2 default=${3:-} answer
  if [[ -n ${!var:-} ]]; then return; fi
  if [[ ${NONINTERACTIVE:-0} == 1 ]]; then
    [[ -n $default ]] || die "Missing required value for $var (use the matching --option)"
    printf -v "$var" '%s' "$default"; return
  fi
  read -r -p "     $question${default:+ [$default]}: " answer
  printf -v "$var" '%s' "${answer:-$default}"
}

# render TEMPLATE DEST [MODE]: copy a template, replacing {{NAME}} with the value of $NAME.
render() {
  local src=$1 dest=$2 mode=${3:-0644} content name value
  [[ -f $src ]] || die "Template not found: $src"
  content=$(<"$src")
  while [[ $content =~ \{\{([A-Z0-9_]+)\}\} ]]; do
    name=${BASH_REMATCH[1]}
    [[ -v $name ]] || die "Template $src uses {{$name}} but it is not set"
    value=${!name}
    content=${content//\{\{$name\}\}/$value}
  done
  install -D -m "$mode" /dev/null "$dest"
  printf '%s\n' "$content" >"$dest"
  log "RENDER: $src -> $dest"
}

# backup_file PATH: keep the original config the first time we overwrite it.
backup_file() {
  local f=$1
  if [[ -f $f && ! -f $f.mailfilter-orig ]]; then cp -a "$f" "$f.mailfilter-orig"; fi
}

# gen_secret [LENGTH]: random letters and digits. head ends first, so no SIGPIPE under pipefail.
gen_secret() {
  local n=${1:-32} s=""
  while ((${#s} < n)); do s+=$(head -c 256 /dev/urandom | LC_ALL=C tr -dc 'A-Za-z0-9'); done
  printf '%s' "${s:0:n}"
}

is_ipv4() { [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]{1,2})?$ ]]; }
is_ipv6() { [[ $1 == *:* && $1 =~ ^[0-9a-fA-F:]+(/[0-9]{1,3})?$ ]]; }

# tree_hash DIR: one hash over the names and contents of the files in DIR, leaving out
# build output. Used to skip rebuilding the web app when nothing changed.
tree_hash() {
  (cd "$1" && find . \( -name node_modules -o -name dist -o -name __pycache__ -o -name '*.egg-info' -o -name build \) -prune \
     -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
}

# same_ip A B: true when two addresses are the same (2001:db8::1 equals 2001:0db8:0:0::1).
same_ip() {
  python3 -c 'import ipaddress,sys; sys.exit(0 if ipaddress.ip_address(sys.argv[1]) == ipaddress.ip_address(sys.argv[2]) else 1)' "$1" "$2" 2>/dev/null
}

# is_private_ip ADDR: true for private, loopback and link-local addresses (behind NAT, in a lab).
is_private_ip() {
  python3 -c 'import ipaddress,sys; a=ipaddress.ip_address(sys.argv[1]); sys.exit(0 if not a.is_global else 1)' "$1" 2>/dev/null
}

# container_type: lxc, docker, ... or "none" on a real or virtual machine.
container_type() { local v; v=$(systemd-detect-virt --container 2>/dev/null) || true; echo "${v:-none}"; }
