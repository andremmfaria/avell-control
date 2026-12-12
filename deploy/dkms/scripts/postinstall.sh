#!/bin/sh
# avell-control-dkms: register, build and install qc71_laptop for the running kernel with DKMS.
# Runs after install and upgrade on deb and rpm systems. A build failure is reported but does
# not fail the package transaction, so a missing kernel header package can be fixed later with
# `dkms autoinstall`.
set -e
name=qc71_laptop
version=avell
if ! command -v dkms >/dev/null 2>&1; then
    echo "avell-control-dkms: dkms not found, the module was not built" >&2
    exit 0
fi
# Drop an older registration of the same version so the new sources are rebuilt.
dkms remove -m "$name" -v "$version" --all >/dev/null 2>&1 || true
dkms add -m "$name" -v "$version" || true
if dkms build -m "$name" -v "$version" && dkms install -m "$name" -v "$version"; then
    :
else
    echo "avell-control-dkms: building $name failed; install the headers for $(uname -r) and run: dkms autoinstall" >&2
fi
if dkms status -m "$name" 2>/dev/null | grep -v "/$version" | grep -q "$name"; then
    echo "avell-control-dkms: another $name version is registered with DKMS (a manual 'make dkmsinstall'?)." >&2
    echo "avell-control-dkms: remove it with 'dkms remove $name/<version> --all' so only one is built." >&2
fi
# Secure Boot only loads modules signed with an enrolled key. DKMS signs with its own key
# (Ubuntu: /var/lib/shim-signed/mok/MOK.der, elsewhere /var/lib/dkms/mok.pub), which has to be
# enrolled once with mokutil and a reboot. The build above already created it if it was missing.
if command -v mokutil >/dev/null 2>&1 && mokutil --sb-state 2>/dev/null | grep -q enabled; then
    cert=$(dkms generate_mok </dev/null 2>/dev/null | sed -n 's/^Public certificate (MOK): //p' | tail -n 1)
    if [ -n "$cert" ] && [ -f "$cert" ] && mokutil --test-key "$cert" 2>/dev/null | grep -q 'not enrolled'; then
        echo "avell-control-dkms: Secure Boot is on and the DKMS signing key is not enrolled yet." >&2
        echo "avell-control-dkms: run 'sudo avell-control-enroll-key' in a terminal, then reboot and choose Enroll MOK." >&2
    fi
fi
exit 0
