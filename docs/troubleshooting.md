# Troubleshooting

Start with `avell-ctl status`, `avell-ctl fan status`, `avell-ctl battery status` and `journalctl -u avell-ctld`. The daemon log is the main source of information. The status commands work without authorisation, so they also show whether the daemon, the keyboard and the kernel module are reachable at all.

## Every change says "not authorized"

If every command that changes the keyboard says "not authorized" while `avell-ctl status` works, check the daemon log with `journalctl -u avell-ctld` for polkit errors.

The message "Only trusted callers (e.g. uid 0 or an action owner) can use CheckAuthorization() for subjects belonging to other identities" means the installed polkit policy lacks the `org.freedesktop.policykit.owner` annotation naming the daemon user `avell-control`. Version 0.1.1 and newer ship it; upgrade the package. The annotation is in `/usr/share/polkit-1/actions/io.github.andremmfaria.AvellControl.policy`. Why it is needed is explained in [safety.md](safety.md).

Without that error, the caller is probably not in an active local session, which the polkit actions deny by default. Fan and charge limit changes also need an administrator password; a cancelled password prompt shows up as "not authorized" too.

## The daemon is not running

The daemon starts when the keyboard or the qc71_laptop module appears (udev) or when a client calls it (D-Bus activation); it is not enabled at boot. Check it with `systemctl status avell-ctld`. The GUI shows a banner "The avell-ctld daemon is not running" when it cannot reach the daemon. The CLI prints a D-Bus error. The post-install script of the package reloads D-Bus and udev and re-triggers hidraw devices; see [install.md](install.md).

## The keyboard is not found

`avell-ctl status` shows `NOT connected` on its keyboard line, and the `last error` line explains why when there is one. The daemon looks for a hidraw node whose uevent has `HID_ID=0003:0000048D:0000CE00` and whose report descriptor has the vendor usage page `0xFF12`. While the keyboard is missing or a write failed, your requests are stored and the daemon retries every 5 seconds, so the state is applied when the keyboard returns. Clients get `DeviceUnavailable` for requests made meanwhile.

Things to check:

- That the keyboard is a supported one: `lsusb -v -d 048d:ce00 | grep bcdDevice` must show 0.02 (see [hardware.md](hardware.md)).
- That the `tuxedo-drivers` `ite_8291` module is not loaded for the same device (see [hardware.md](hardware.md)).
- That the udev rule is installed and the hidraw node belongs to the group `avell-control` with mode 0660: `ls -l /dev/hidraw*`. The package re-triggers udev when installed; replug or reboot if the node was created before.
- The daemon log, which names the hidraw path it could not open.

## Fans: "driver not loaded"

`avell-ctl fan status` says the driver is not loaded when the `qc71_laptop` module is missing. Check in this order:

- `dkms status qc71_laptop`: it should say `installed` for the running kernel. If not, install the headers for `uname -r` and run `sudo dkms autoinstall`.
- `sudo modprobe qc71_laptop`. "Key was rejected by service" means Secure Boot refuses the module because the DKMS key is not enrolled: run `sudo avell-control-enroll-key` and reboot (see [install.md](install.md)).
- `sudo dmesg | grep -i qc71`: "WMI GUID not found" means the laptop does not have the Uniwill WMI interface, and the module cannot work on it.
- `lsmod | grep uniwill`: the mainline `uniwill_laptop` module must not be loaded; the DKMS package blacklists it, but one loaded by hand stays until `sudo modprobe -r uniwill_laptop` or a reboot.

The daemon looks for the module again every 10 seconds while it is missing, in every fan mode, so `avell-ctl fan status` shows it within 10 seconds of it loading (at boot udev may load it after the daemon starts). No restart is needed.

## Fans: "not offered by the driver"

The module loaded, but did not create the fan control files, because the EC did not report fan boost support. `sudo dmesg | grep -i 'supported features'` shows what it found. Fan speeds and temperatures are still shown. See [embedded-controller.md](embedded-controller.md).

## Fans: "not verified on this model"

Manual fan control is refused until you allow it on models that have not passed the hardware test. The A62 / G1555 MUV has; if you see this there, check `avell-ctl fan status` for the model name the driver reports. Use `--allow-unverified` once, or the switch on the Fans page. See [safety.md](safety.md) for what protects the fans meanwhile.

## Fans: permission denied on pwm or manual_control

The daemon cannot write the fan files when `sysfs-helper access` has not run since the module loaded, for example after loading it by hand. `sudo systemctl restart avell-ctld` runs it again. Check with `ls -l /sys/devices/platform/qc71_laptop/manual_control`: the group should be `avell-control` with mode `rw-rw-r--`.

## Fans went back to automatic

The daemon hands the fans to the firmware whenever something looks wrong. `avell-ctl fan status` shows why on its `last error` line: no temperature reading, a refused write, or the EC not switching to manual. The daemon retries every 10 seconds, so a passing problem fixes itself. If the error stays, include it and `journalctl -u avell-ctld` in a report.

## The charge limit is not offered

The module only creates `charge_control_end_threshold` when the firmware passes its BIOS feature check (see [embedded-controller.md](embedded-controller.md)). `ls /sys/class/power_supply/BAT*/` shows whether it exists. If it does but the limit does not hold, the firmware may override it; report it with `avell-ctl battery status`.

## After suspend

The daemon re-applies the stored state after resume (logind `PrepareForSleep`), and retries while a write fails. Fans run under firmware control while suspended and go back to their mode about a second after resume. These paths have not been tested on real hardware yet (see [hardware.md](hardware.md)). If the keyboard stays dark after resume, run `avell-ctl on`, and include `journalctl -k | grep 048d` and `journalctl -u avell-ctld` when reporting it, because a USB re-enumeration is decided from that evidence (see [todo.md](../todo.md)).

## Speed 9 and 10 look the same

This is expected. Wire speed 0 is invalid on the keyboard (effects glitch and stop), so user speeds 9 and 10 both send the fastest valid wire value. See [usage.md](usage.md) and [protocol.md](protocol.md).

## An effect shows fewer colours than expected

Rainbow showed only red, orange, yellow and green on four regions in the hardware test, and raindrop does nothing on rev 0.02. Both are known; see [hardware.md](hardware.md).

## Reporting a problem

Include the output of `avell-ctl status`, `avell-ctl fan status`, `avell-ctl battery status`, `avell-ctl --version`, the `bcdDevice` value, `sudo dmesg | grep -i qc71`, and the relevant lines of `journalctl -u avell-ctld`. To test the installed package step by step, see the hardware test in [development.md](development.md).

## Related documentation

- [install.md](install.md): what the package installs, how the daemon starts, and Secure Boot.
- [embedded-controller.md](embedded-controller.md): which module features fans and battery depend on.
- [safety.md](safety.md): the permissions model behind "not authorized".
- [hardware.md](hardware.md): supported revision and known limits.
- [usage.md](usage.md): speed semantics and commands.
- [development.md](development.md): running the daemon from a checkout and the hardware test.
