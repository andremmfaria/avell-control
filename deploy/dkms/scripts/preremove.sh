#!/bin/sh
# avell-control-dkms: before removal, hand the fans back to the firmware and unregister the
# module from DKMS. $1 is "remove"/"upgrade" (deb) or a count of remaining installs (rpm); an
# upgrade keeps everything, postinstall.sh rebuilds.
set -e
case "${1:-}" in
    upgrade|1|2) exit 0 ;;
esac
# The loaded module stays loaded until reboot. Make sure it is not left in manual fan mode.
for enable in /sys/devices/platform/qc71_laptop/hwmon/hwmon*/pwm1_enable; do
    [ -w "$enable" ] && echo 2 >"$enable" 2>/dev/null || true
done
if [ -w /sys/devices/platform/qc71_laptop/manual_control ]; then
    echo 0 >/sys/devices/platform/qc71_laptop/manual_control 2>/dev/null || true
fi
if command -v dkms >/dev/null 2>&1; then
    dkms remove -m qc71_laptop -v avell --all >/dev/null 2>&1 || true
fi
exit 0
