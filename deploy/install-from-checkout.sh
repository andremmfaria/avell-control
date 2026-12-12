#!/bin/bash
# Build both packages from this checkout and install them on this machine, enrolling the DKMS
# Secure Boot key first when needed. Run it as your own user, in a terminal; it uses sudo for the
# steps that need root. Run it again after the reboot it asks for.
#
#   1. Secure Boot on and the DKMS key not enrolled: runs avell-control-enroll-key (mokutil asks
#      for a one-time password), then stops and asks you to reboot and choose Enroll MOK.
#   2. Otherwise: builds avell-control and avell-control-dkms from the committed files (git
#      archive of HEAD and of the kmod submodule, so local changes and build output never get
#      packaged) with nfpm from
#      mise.toml, installs both with apt or dnf, and shows whether the module loaded.
#
# usage: deploy/install-from-checkout.sh [--skip-key]
#   --skip-key   do not check or enroll the Secure Boot key
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
skip_key=0
[ "${1:-}" = "--skip-key" ] && skip_key=1

say() { printf '\n==> %s\n' "$*"; }
die() { printf 'install-from-checkout: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || die "run it as your own user, not root (it calls sudo itself)"
[ -t 0 ] || die "run it in a terminal: it may ask for passwords"
for tool in git mise sudo; do
    command -v "$tool" >/dev/null 2>&1 || die "$tool not found"
done

# --- 1. Secure Boot key -----------------------------------------------------------------------
if [ "$skip_key" -eq 0 ] && command -v mokutil >/dev/null 2>&1 \
    && grep -q 'SecureBoot enabled' <<<"$(mokutil --sb-state 2>/dev/null)"; then
    # DKMS names the certificate it signs with (Ubuntu: /var/lib/shim-signed/mok/MOK.der,
    # elsewhere /var/lib/dkms/mok.pub); generate_mok creates the key only if it is missing.
    state=missing
    cert=$(sudo dkms generate_mok 2>/dev/null | sed -n 's/^Public certificate (MOK): //p' | tail -n 1 || true)
    if [ -n "$cert" ] && sudo test -f "$cert"; then
        state=$(sudo mokutil --test-key "$cert" 2>&1 || true)
    fi
    case $state in
    *"is already enrolled"*)
        say "Secure Boot is on and the DKMS key is enrolled"
        ;;
    *"already in the enrollment request"*)
        say "The DKMS key is waiting for enrollment"
        echo "Reboot, choose Enroll MOK on the blue screen, then run this script again."
        exit 0
        ;;
    *)
        say "Secure Boot is on and the DKMS key is not enrolled: enrolling it"
        sudo "$repo/deploy/dkms/avell-control-enroll-key"
        echo
        echo "After the reboot and Enroll MOK, run this script again to build and install."
        exit 0
        ;;
    esac
fi

# --- 2. Build ---------------------------------------------------------------------------------
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$repo/pyproject.toml" | head -n 1)
[ -n "$version" ] || die "cannot read the version from pyproject.toml"
if [ -n "$(git -C "$repo" status --porcelain)" ]; then
    echo "Note: uncommitted changes are not packaged; this builds HEAD ($(git -C "$repo" rev-parse --short HEAD))."
fi

say "Building avell-control $version from HEAD"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# git archive leaves submodules out, so the kernel module sources come from the kmod submodule
# at the commit HEAD records.
git -C "$repo" submodule update --init kmod
git -C "$repo" archive --format=tar HEAD | tar -x -C "$work"
mkdir -p "$work/kmod"
git -C "$repo/kmod" archive --format=tar HEAD | tar -x -C "$work/kmod"
mkdir -p "$repo/dist"
(cd "$repo" && mise install --quiet >/dev/null)
nfpm=$(cd "$repo" && mise which nfpm)

if command -v apt-get >/dev/null 2>&1; then
    packager=deb
    app=$repo/dist/avell-control_${version}_all.deb
    dkms=$repo/dist/avell-control-dkms_${version}_all.deb
elif command -v dnf >/dev/null 2>&1; then
    packager=rpm
    app=$repo/dist/avell-control-${version}-1.noarch.rpm
    dkms=$repo/dist/avell-control-dkms-${version}-1.noarch.rpm
else
    die "neither apt-get nor dnf found"
fi
rm -f "$app" "$dkms"
for config in nfpm.yaml nfpm-dkms.yaml; do
    (cd "$work" && VERSION=$version "$nfpm" package --config "$config" --packager "$packager" --target "$repo/dist/")
done

# --- 3. Install -------------------------------------------------------------------------------
say "Installing (sudo)"
if [ "$packager" = deb ]; then
    sudo apt-get install -y "$app" "$dkms"
else
    sudo dnf install -y "$app" "$dkms"
fi

# --- 4. Check ---------------------------------------------------------------------------------
say "Checking"
modules=$(lsmod)
if grep -q '^uniwill_laptop' <<<"$modules"; then
    echo "uniwill_laptop is loaded (it is blacklisted now): reboot, or run: sudo modprobe -r uniwill_laptop && sudo modprobe qc71_laptop"
fi
if ! grep -q '^qc71_laptop' <<<"$modules"; then
    sudo modprobe qc71_laptop || echo "qc71_laptop did not load; see docs/troubleshooting.md"
fi
sudo dmesg | grep -i qc71 | tail -n 5 || true
echo
avell-ctl fan status || true
echo
avell-ctl battery status || true
echo
echo "Next: the fan and battery test plan in docs/hardware.md."
