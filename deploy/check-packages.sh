#!/bin/bash
# Checks the built packages: payload paths and modes, dependency names, maintainer scripts.
# There are two of each kind: the app (avell-control) and the module sources (avell-control-dkms).
# usage: deploy/check-packages.sh <dir holding the .deb and .rpm files>
set -euo pipefail
dir=${1:?usage: check-packages.sh <package dir>}
deb=$(ls "$dir"/avell-control_*.deb)
rpm=$(ls "$dir"/avell-control-[0-9]*.rpm)
dkms_deb=$(ls "$dir"/avell-control-dkms_*.deb)
dkms_rpm=$(ls "$dir"/avell-control-dkms-[0-9]*.rpm)
fail=0
need() { # need <label> <haystack> <pattern>
    if grep -Eq -- "$3" <<<"$2"; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi
}

contents=$(dpkg-deb -c "$deb")
need "deb launcher is 0755" "$contents" '^-rwxr-xr-x .* \./usr/bin/avell-ctl$'
need "deb daemon launcher is 0755" "$contents" '^-rwxr-xr-x .* \./usr/bin/avell-ctld$'
need "deb gui launcher is 0755" "$contents" '^-rwxr-xr-x .* \./usr/bin/avell-control-gui$'
need "deb ships the python package" "$contents" '\./usr/lib/avell-control/avell_control/protocol\.py$'
if grep -q __pycache__ <<<"$contents"; then echo "FAIL deb has no bytecode"; fail=1; else echo "ok   deb has no bytecode"; fi
need "deb unit is 0644" "$contents" '^-rw-r--r-- .* \./usr/lib/systemd/system/avell-ctld\.service$'
need "deb udev rule is 0644" "$contents" '^-rw-r--r-- .* \./usr/lib/udev/rules\.d/99-avell-control\.rules$'
need "deb sysusers is 0644" "$contents" '\./usr/lib/sysusers\.d/avell-control\.conf$'
need "deb dbus policy" "$contents" '\./usr/share/dbus-1/system\.d/io\.github\.andremmfaria\.AvellControl\.conf$'
need "deb dbus activation" "$contents" '\./usr/share/dbus-1/system-services/io\.github\.andremmfaria\.AvellControl\.service$'
need "deb polkit policy" "$contents" '\./usr/share/polkit-1/actions/io\.github\.andremmfaria\.AvellControl\.policy$'
need "deb desktop file" "$contents" '\./usr/share/applications/io\.github\.andremmfaria\.AvellControl\.desktop$'
need "deb icon" "$contents" '\./usr/share/icons/hicolor/scalable/apps/io\.github\.andremmfaria\.AvellControl\.svg$'
for size in 16 32 48 64 128 256 512; do
    need "deb icon ${size}x${size}" "$contents" "\\./usr/share/icons/hicolor/${size}x${size}/apps/io\\.github\\.andremmfaria\\.AvellControl\\.png\$"
done
doc_dir=usr/share/doc/avell-control
need "deb ships the README" "$contents" "^-rw-r--r-- .* \\./$doc_dir/README\\.md\$"
need "deb ships the licence as copyright" "$contents" "\\./$doc_dir/copyright\$"
need "deb ships todo.md" "$contents" "\\./$doc_dir/todo\\.md\$"
for doc in README install usage hardware safety troubleshooting development protocol embedded-controller dbus-interface; do
    need "deb ships docs/$doc.md" "$contents" "^-rw-r--r-- .* \\./$doc_dir/docs/$doc\\.md\$"
done
need "deb is arch all" "$(dpkg-deb -f "$deb" Architecture)" '^all$'
deb_depends=$(dpkg-deb -f "$deb" Depends)
for dep in python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 dbus systemd; do
    need "deb depends on $dep" "$deb_depends" "(^|, )$dep(,|\$| )"
done
for script in postinst prerm postrm; do
    need "deb has $script" "$(dpkg-deb -I "$deb")" "^ +[0-9]+ bytes, +[0-9]+ lines +\\*  $script "
done
need "deb replaces avell-keyboard-rgb" "$(dpkg-deb -f "$deb" Replaces)" '(^|, )avell-keyboard-rgb($|,)'
need "deb conflicts with avell-keyboard-rgb" "$(dpkg-deb -f "$deb" Conflicts)" '(^|, )avell-keyboard-rgb($|,)'
need "deb ships sysfs-helper executable" "$contents" '^-rwxr-xr-x .* \./usr/lib/avell-control/sysfs-helper$'
need "deb recommends avell-control-dkms" "$(dpkg-deb -f "$deb" Recommends)" '(^|, )avell-control-dkms($|,)'

# --- avell-control-dkms (deb) ---------------------------------------------------
dkms_contents=$(dpkg-deb -c "$dkms_deb")
src_dir=usr/src/qc71_laptop-avell
for file in dkms.conf Makefile main.c ec.c ec.h fan.c hwmon_pwm.c battery.c; do
    need "dkms deb ships $file" "$dkms_contents" "^-rw-r--r-- .* \\./$src_dir/${file//./\\.}\$"
done
need "dkms deb ships avell-control-enroll-key executable" "$dkms_contents" '^-rwxr-xr-x .* \./usr/sbin/avell-control-enroll-key$'
need "dkms deb ships the modprobe blacklist" "$dkms_contents" '\./usr/lib/modprobe\.d/avell-control-dkms\.conf$'
need "dkms deb ships the GPL as copyright" "$dkms_contents" '\./usr/share/doc/avell-control-dkms/copyright$'
need "dkms deb is arch all" "$(dpkg-deb -f "$dkms_deb" Architecture)" '^all$'
need "dkms deb depends on dkms" "$(dpkg-deb -f "$dkms_deb" Depends)" '(^|, )dkms($|,| )'
need "dkms.conf names version avell" "$(dpkg-deb --fsys-tarfile "$dkms_deb" | tar -xO "./$src_dir/dkms.conf")" '^PACKAGE_VERSION="avell"$'
for script in postinst prerm; do
    need "dkms deb has $script" "$(dpkg-deb -I "$dkms_deb")" "^ +[0-9]+ bytes, +[0-9]+ lines +\\*  $script "
done

if ! command -v rpm >/dev/null; then
    echo "skip rpm checks (rpm not found)"
    exit "$fail"
fi
rpm_files=$(rpm -qplv "$rpm")
need "rpm launcher is 0755" "$rpm_files" '^-rwxr-xr-x .* /usr/bin/avell-ctl$'
need "rpm ships the python package" "$rpm_files" '/usr/lib/avell-control/avell_control/protocol\.py$'
need "rpm unit is 0644" "$rpm_files" '^-rw-r--r-- .* /usr/lib/systemd/system/avell-ctld\.service$'
need "rpm udev rule is 0644" "$rpm_files" '^-rw-r--r-- .* /usr/lib/udev/rules\.d/99-avell-control\.rules$'
need "rpm dbus policy" "$rpm_files" '/usr/share/dbus-1/system\.d/io\.github\.andremmfaria\.AvellControl\.conf$'
need "rpm polkit policy" "$rpm_files" '/usr/share/polkit-1/actions/io\.github\.andremmfaria\.AvellControl\.policy$'
need "rpm icon svg" "$rpm_files" '/usr/share/icons/hicolor/scalable/apps/io\.github\.andremmfaria\.AvellControl\.svg$'
for size in 16 32 48 64 128 256 512; do
    need "rpm icon ${size}x${size}" "$rpm_files" "/usr/share/icons/hicolor/${size}x${size}/apps/io\\.github\\.andremmfaria\\.AvellControl\\.png\$"
done
for doc in README install usage hardware safety troubleshooting development protocol embedded-controller dbus-interface; do
    need "rpm ships docs/$doc.md" "$rpm_files" "^-rw-r--r-- .* /$doc_dir/docs/$doc\\.md\$"
done
need "rpm is noarch" "$(rpm -qp --queryformat '%{ARCH}' "$rpm")" '^noarch$'
rpm_requires=$(rpm -qpR "$rpm")
for dep in python3-gobject gtk4 libadwaita dbus-daemon polkit systemd; do
    need "rpm requires $dep" "$rpm_requires" "^$dep"
done
need "rpm post-install reloads udev" "$(rpm -qp --scripts "$rpm")" 'udevadm control --reload'
need "rpm obsoletes avell-keyboard-rgb" "$(rpm -qp --obsoletes "$rpm")" '^avell-keyboard-rgb'

dkms_rpm_files=$(rpm -qplv "$dkms_rpm")
need "dkms rpm ships dkms.conf" "$dkms_rpm_files" "/$src_dir/dkms\\.conf\$"
need "dkms rpm ships main.c" "$dkms_rpm_files" "/$src_dir/main\\.c\$"
need "dkms rpm is noarch" "$(rpm -qp --queryformat '%{ARCH}' "$dkms_rpm")" '^noarch$'
need "dkms rpm requires dkms" "$(rpm -qpR "$dkms_rpm")" '^dkms'
need "dkms rpm post-install runs dkms" "$(rpm -qp --scripts "$dkms_rpm")" 'dkms add'
exit "$fail"
