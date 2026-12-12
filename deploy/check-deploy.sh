#!/bin/bash
# Static checks of the deploy files; needs no root and no hardware.
# - shell syntax of the launchers and maintainer scripts (and shellcheck when installed)
# - the udev rule: syntax (udevadm verify), never world-writable
# - systemd-analyze verify of the unit, plus the hardening keys the unit must keep
# - the polkit owner annotation names the same user as the unit and the sysusers file
# - the D-Bus policy, polkit policy and desktop file (xmllint, desktop-file-validate when installed)
# - nfpm.yaml and nfpm-dkms.yaml reference only files that exist (globs must match something)
# usage: deploy/check-deploy.sh
set -uo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo=$(dirname "$here")
fail=0
ok() { echo "ok   $1"; }
bad() { echo "FAIL $1"; fail=1; }
run() { # run <label> <command...>
    local label=$1
    shift
    if "$@" >/dev/null 2>&1; then ok "$label"; else bad "$label"; fi
}

scripts=("$here"/bin/* "$here"/libexec/* "$here"/scripts/*.sh "$here"/dkms/scripts/*.sh "$here"/dkms/avell-control-enroll-key "$here"/check-deploy.sh "$here"/check-packages.sh "$here"/render-icons.sh "$here"/install-from-checkout.sh)
for script in "${scripts[@]}"; do
    run "$(basename "$script") passes sh -n" bash -n "$script"
done
if command -v shellcheck >/dev/null; then
    run "shellcheck of the shell files" shellcheck "${scripts[@]}"
else
    echo "skip shellcheck (not found)"
fi

# --- udev ---------------------------------------------------------------------
rules=$here/99-avell-control.rules
if grep -Eq 'MODE="[0-7]?[0-7][0-7][2367]"' "$rules"; then
    bad "udev rule is not world-writable"
else
    ok "udev rule is not world-writable"
fi
if grep -q 'MODE="0660"' "$rules" && grep -q 'GROUP="avell-control"' "$rules"; then
    ok "udev rule uses group avell-control mode 0660"
else
    bad "udev rule uses group avell-control mode 0660"
fi
if command -v udevadm >/dev/null; then
    # The avell-control group exists only after the package is installed, so verify a copy that
    # names root instead.
    vtmp=$(mktemp -d)
    sed 's/GROUP="avell-control"/GROUP="root"/' "$rules" >"$vtmp/99-avell-control.rules"
    run "udevadm verify" udevadm verify "$vtmp/99-avell-control.rules"
    rm -rf "$vtmp"
else
    echo "skip udevadm verify (not found)"
fi

# --- systemd ------------------------------------------------------------------
unit=$here/avell-ctld.service
for key in NoNewPrivileges=yes ProtectSystem=strict ProtectHome=yes PrivateNetwork=yes \
    'CapabilityBoundingSet=$' DevicePolicy=closed DeviceAllow=char-hidraw User=avell-control \
    'ExecStartPre=\+/usr/lib/avell-control/sysfs-helper access$' \
    'ExecStopPost=\+/usr/lib/avell-control/sysfs-helper release$'; do
    if grep -Eq "^$key" "$unit"; then ok "unit has $key"; else bad "unit has $key"; fi
done
if command -v systemd-analyze >/dev/null; then
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    mkdir -p "$tmp/bin"
    printf '#!/bin/sh\n' >"$tmp/bin/avell-ctld"
    printf '#!/bin/sh\n' >"$tmp/bin/sysfs-helper"
    chmod 755 "$tmp/bin/avell-ctld" "$tmp/bin/sysfs-helper"
    sed -e "s#=/usr/bin/#=$tmp/bin/#" -e "s#=+/usr/lib/avell-control/#=+$tmp/bin/#" "$unit" >"$tmp/avell-ctld.service"
    out=$(systemd-analyze verify --man=no "$tmp/avell-ctld.service" 2>&1)
    status=$?
    # The unit names a user that exists only after the package is installed.
    if [ "$status" -eq 0 ] && ! grep -Eq 'not executable|Failed to|Unknown key|Unknown section' <<<"$out"; then
        ok "systemd-analyze verify"
    else
        bad "systemd-analyze verify"
        echo "$out"
    fi
else
    echo "skip systemd-analyze verify (not found)"
fi

# --- polkit owner annotation ----------------------------------------------------
# Polkit only lets the action owner check callers of other users, so the policy must name the
# daemon user, and that name must match the unit and the sysusers file.
policy=$here/io.github.andremmfaria.AvellControl.policy
# Every action needs it; all of them must name the same user.
owners=$(sed -n 's#.*<annotate key="org.freedesktop.policykit.owner">unix-user:\([^<]*\)</annotate>.*#\1#p' "$policy" | sort -u)
actions=$(grep -c '<action id=' "$policy")
annotated=$(grep -c 'org.freedesktop.policykit.owner' "$policy")
if [ "$actions" -eq "$annotated" ]; then ok "every polkit action ($actions) has the owner annotation"; else bad "every polkit action ($actions) has the owner annotation ($annotated found)"; fi
owner=$owners
unit_user=$(sed -n 's/^User=//p' "$unit")
sysusers_user=$(awk '$1 == "u" {print $2; exit}' "$here/avell-control.sysusers")
if [ -n "$owner" ]; then ok "polkit policy has the owner annotation"; else bad "polkit policy has the owner annotation"; fi
if [ -n "$owner" ] && [ "$owner" = "$unit_user" ] && [ "$owner" = "$sysusers_user" ]; then
    ok "polkit owner matches User= and the sysusers name ($owner)"
else
    bad "polkit owner matches User= and the sysusers name (policy '$owner', unit '$unit_user', sysusers '$sysusers_user')"
fi

# --- XML and desktop files ----------------------------------------------------
if command -v xmllint >/dev/null; then
    for f in "$here"/*.conf "$here"/*.policy "$here"/*.svg; do
        run "xmllint $(basename "$f")" xmllint --noout --nonet "$f"
    done
else
    echo "skip xmllint (not found)"
fi
if command -v desktop-file-validate >/dev/null; then
    run "desktop-file-validate" desktop-file-validate "$here"/*.desktop
else
    echo "skip desktop-file-validate (not found)"
fi

# --- icons --------------------------------------------------------------------
icon=io.github.andremmfaria.AvellControl
if python3 -c 'import sys, xml.dom.minidom as m; m.parse(sys.argv[1])' "$here/$icon.svg" 2>/dev/null; then
    ok "icon svg parses as XML"
else
    bad "icon svg parses as XML"
fi
for size in 16 32 48 64 128 256 512; do
    png=$here/icons/${size}x${size}/$icon.png
    if [ ! -f "$png" ]; then
        bad "icon png ${size}x${size} exists"
        continue
    fi
    # PNG signature, then the IHDR width and height as big-endian 32 bit integers.
    sig=$(head -c 8 "$png" | od -An -tx1 | tr -d ' \n')
    dims=$(od -An -tu1 -j16 -N8 "$png" | awk '{print $1 * 16777216 + $2 * 65536 + $3 * 256 + $4 "x" $5 * 16777216 + $6 * 65536 + $7 * 256 + $8}')
    if [ "$sig" = "89504e470d0a1a0a" ] && [ "$dims" = "${size}x${size}" ]; then
        ok "icon png ${size}x${size} is a valid ${size}x${size} PNG"
    else
        bad "icon png ${size}x${size} is a valid ${size}x${size} PNG (got $dims)"
    fi
done
if grep -q "^Icon=$icon\$" "$here/$icon.desktop"; then
    ok "desktop file uses Icon=$icon"
else
    bad "desktop file uses Icon=$icon"
fi

# --- nfpm sources exist ----------------------------------------------------------
for config in nfpm.yaml nfpm-dkms.yaml; do
    missing=0
    while read -r src; do
        # A glob such as kmod/*.c must match at least one file.
        if ! compgen -G "$repo/$src" >/dev/null; then
            echo "missing source in $config: $src"
            missing=1
        fi
    done < <(sed -n 's/^ *- src: *//p; s/^ *\(postinstall\|preremove\|postremove\): *//p' "$repo/$config")
    if [ "$missing" -eq 0 ]; then ok "$config sources exist"; else bad "$config sources exist"; fi
done

# --- DKMS definition --------------------------------------------------------------
dkms_conf=$here/dkms/dkms.conf
for key in 'PACKAGE_NAME="qc71_laptop"' 'PACKAGE_VERSION="avell"' 'BUILT_MODULE_NAME\[0\]="qc71_laptop"' 'AUTOINSTALL="yes"'; do
    if grep -Eq "^$key\$" "$dkms_conf"; then ok "dkms.conf has $key"; else bad "dkms.conf has $key"; fi
done
if [ ! -f "$repo/kmod/Makefile" ]; then
    echo "kmod/ is empty: run git submodule update --init"
fi
if grep -q '^MODNAME = qc71_laptop$' "$repo/kmod/Makefile" 2>/dev/null; then
    ok "kmod/Makefile builds qc71_laptop"
else
    bad "kmod/Makefile builds qc71_laptop"
fi
if grep -Fq 'dst: /usr/src/qc71_laptop-avell/' "$repo/nfpm-dkms.yaml"; then
    ok "nfpm-dkms.yaml installs to the DKMS source dir of version avell"
else
    bad "nfpm-dkms.yaml installs to the DKMS source dir of version avell"
fi

exit "$fail"
