#!/bin/bash
# Makes a fresh Ubuntu 24.04 machine (x86-64 or Arm) ready to be a self-hosted runner of GitHub Actions for long jobs
# (docs/offload.md).  Run it once, as root, on the machine itself:
#     sudo bash runner_setup.sh [--label NAME]... [--python X.Y]...
#   --label NAME    a further label that workflows ask for, beside offload; repeat for more
#   --python X.Y    a further Python beside the system's, such as 3.9 or 3.11, linked as pythonX.Y on the PATH
# It installs git, Python with venv and pip, build tools and the runner's own files, at the version and with the
# checksum written below, and turns on security updates.  Where an SSH server listens, it turns on a firewall that lets
# in that port alone.  It never asks for, reads or keeps a token: registering the runner is the owner's step, which it
# prints at the end.  Running it again does again only what is not done.
set -euo pipefail
RUNNER_VERSION=2.339.1            # https://github.com/actions/runner/releases: the checksums were read from its files on
SUM_x64=54f810059f43463d2caf9d57fec2fc04fab8f57fd207c6d77be57ff7f07ba11f       # 24 December 2026; compare them with
SUM_arm64=e281e58381a03c67a5f4387b0323ac57c879e24872a46e14570b1ef0690f49d0     # that release's notes before you trust them
UV_VERSION=0.14.0
LABELS=()
PYTHONS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --label) LABELS+=("$2"); shift 2 ;;
    --python) PYTHONS+=("$2"); shift 2 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1 (see --help)" >&2; exit 2 ;;
  esac
done
LABELS=(offload "${LABELS[@]}")                    # offload, which the example workflow asks for, always stays
for v in "${PYTHONS[@]}"; do
  [[ "$v" =~ ^3\.[0-9]+$ ]] || { echo "--python takes a version as X.Y, such as 3.11, not $v" >&2; exit 2; }
done
[ "$(id -u)" -eq 0 ] || { echo "run it as root: sudo bash $0" >&2; exit 1; }
. /etc/os-release
[ "${ID:-}" = ubuntu ] || { echo "this script is for Ubuntu; this is ${PRETTY_NAME:-unknown}" >&2; exit 1; }
case "$(uname -m)" in
  x86_64) ARCH=x64; SUM=$SUM_x64 ;;
  aarch64) ARCH=arm64; SUM=$SUM_arm64 ;;
  *) echo "no runner is built for $(uname -m)" >&2; exit 1 ;;
esac

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q git curl ca-certificates python3 python3-venv python3-pip build-essential unattended-upgrades ufw
dpkg-reconfigure -f noninteractive unattended-upgrades
# the SSH server's own ports: from its configuration where it runs or waits on a socket (Ubuntu 24.04 starts it by socket
# activation, so before the first connection only systemd listens), else what a process named sshd listens on beyond the
# loopback (sshd also listens for a signed-in user's forwarded ports, on 127.0.0.1 or ::1)
ssh_ports=""
if systemctl is-active --quiet ssh.socket 2>/dev/null; then
  ssh_ports=$(systemctl show -p Listen --value ssh.socket 2>/dev/null | tr ' ' '\n' | sed -n 's/.*:\([0-9][0-9]*\)$/\1/p; s/^\([0-9][0-9]*\)$/\1/p' | sort -u || true)
fi
if [ -z "$ssh_ports" ] && systemctl is-active --quiet ssh 2>/dev/null; then
  mkdir -p /run/sshd                                # sshd -T stops without it, as before the first connection
  ssh_ports=$( { sshd -T 2>/dev/null || true; } | awk '$1 == "port" {print $2}' | sort -u)
fi
[ -n "$ssh_ports" ] || ssh_ports=$(ss -Hltnp 2>/dev/null | awk '/sshd/ && $4 !~ /^(127\.|\[::1\]|::1)/ {n = split($4, a, ":"); print a[n]}' | sort -u)
if [ -n "$ssh_ports" ]; then
  for p in $ssh_ports; do ufw allow "$p/tcp" >/dev/null; done
  ufw --force enable >/dev/null
  echo "firewall: in only on port(s) $(echo $ssh_ports) (SSH)"
else
  echo "firewall: no SSH server listens, so the firewall is left as it is"
fi

id runner >/dev/null 2>&1 || useradd --create-home --shell /bin/bash runner      # no sudo: a job runs as this user
R=/home/runner/actions-runner
if [ ! -f "$R/.installed-$RUNNER_VERSION" ]; then
  FILE=actions-runner-linux-$ARCH-$RUNNER_VERSION.tar.gz
  tmp=$(mktemp -d)                                 # root's own: a job cannot change what root runs from here
  curl -fsSL -o "$tmp/$FILE" "https://github.com/actions/runner/releases/download/v$RUNNER_VERSION/$FILE"
  echo "$SUM  $tmp/$FILE" | sha256sum -c --quiet - || { echo "the checksum of $FILE does not match; stopping" >&2; exit 1; }
  mkdir "$tmp/root" && tar -xzf "$tmp/$FILE" -C "$tmp/root"
  "$tmp/root/bin/installdependencies.sh"           # as root, from root's extraction, never from the runner's folder
  sudo -u runner -H mkdir -p "$R"                 # by the runner itself: root follows no link that a job put there
  chmod 0644 "$tmp/$FILE"; chmod 0755 "$tmp"
  sudo -u runner -H tar -xzf "$tmp/$FILE" -C "$R" # the runner's copy is written by the runner, so root writes nothing there
  rm -r "$tmp"
  sudo -u runner -H touch "$R/.installed-$RUNNER_VERSION"    # once the dependencies are in: a run that failed goes again
fi

if [ ${#PYTHONS[@]} -gt 0 ]; then
  # root's own folders, which a job cannot change: a Python linked on everyone's PATH must not belong to the job's user
  T=/opt/offload-tools
  [ -x "$T/bin/uv" ] || { python3 -m venv "$T" && "$T/bin/pip" install -q "uv==$UV_VERSION"; }
  system=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
  for v in "${PYTHONS[@]}"; do
    if [ "$v" = "$system" ]; then
      echo "python$v is the system's own; left as it is"; continue
    fi
    UV_PYTHON_INSTALL_DIR=/opt/offload-python "$T/bin/uv" python install "$v"
    ln -sf "$(UV_PYTHON_INSTALL_DIR=/opt/offload-python "$T/bin/uv" python find --managed-python "$v")" "/usr/local/bin/python$v"
  done
fi

label=$(IFS=,; echo "${LABELS[*]}")
cat <<STEPS

The machine is ready. Registering it as a runner is your step, with a token that only you see:
  1. On GitHub, open the settings of your repository, or of your organization, then Actions, then Runners, then
     "New self-hosted runner", and choose Linux and $ARCH. In an organization, you may first make a runner group that
     only your private repositories may use, and add --runnergroup <its name> below.
  2. Copy what follows ./config.sh on the line that it shows: the address and the token, good for one hour.
  3. Here, run:
       sudo -u runner -H bash -c 'cd $R && ./config.sh <what you copied> --labels $label --unattended'
  4. Make it start with the machine, before the runner has taken any job (root runs svc.sh from the runner's folder,
     which a job can change; on a machine that has run jobs, use a fresh folder or machine):
       sudo bash -c 'cd $R && ./svc.sh install runner && ./svc.sh start'
     On a machine without systemd, such as some sandboxes, start it instead with:
       sudo -u runner -H bash -c 'cd $R && nohup ./run.sh > runner.log 2>&1 &'
Use it only for private repositories: a public one lets anybody's pull request run code here.
STEPS
