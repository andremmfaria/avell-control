# Hardware

## Supported hardware

avell-control is made for the Avell A62 / G1555 MUV (Intel Core i7-9750H, GTX 1650), a Uniwill based laptop. It has two separate pieces of hardware that this software drives:

- the keyboard backlight controller, an ITE 8291 on USB, reached directly by the daemon;
- the embedded controller (EC), which runs the fans and the battery charge limit, reached through the `qc71_laptop` kernel module (see [embedded-controller.md](embedded-controller.md)).

The keyboard part works on any laptop with the same keyboard controller. The fan and battery part works where `qc71_laptop` loads; that module was written for Uniwill QC71 laptops sold under several brands.

## Keyboard

Only the ITE 8291 keyboard controller, USB id `048d:ce00`, with bcdDevice 0.02. This firmware has 4 colour zones. Keys are not individually addressable, and there is no per-key mode in this project. The device is found through its hidraw node; see [protocol.md](protocol.md) for how.

Check the revision before installing:

```text
lsusb -v -d 048d:ce00 | grep bcdDevice
```

### Unsupported keyboards

- Devices with the same id but bcdDevice 0.03 are per-key keyboards that use a different protocol. They are not supported, and this software does not check the revision for you: it matches on the USB id and the vendor usage page only. Check it yourself before installing.
- Other ITE controllers (`048d:8910`, `048d:8297`, `048d:600b` and so on) are not supported.
- Not compatible with the `tuxedo-drivers` `ite_8291` kernel module being loaded for the same device: both would own the HID device. Unload the module or do not install this package.

### Keyboard test results

Tested on 2026-11-24 on one real ITE 8291 rev 0.02 laptop keyboard, with log `rgb-test-20261124-011715.log`. The test suite itself uses a fake keyboard, so these results are the only evidence from hardware. The per-item evidence is in [protocol.md](protocol.md).

Works:

- Four zone colours, with zones 1 to 4 running far left to far right.
- Brightness 0 to 50, where 0 is no backlight, and the off frame.
- Breathing, flashing and gradient, each cycling through the palette colours.
- Wave, moving left to right with the default direction.
- Palette colours for effects.
- Speed. It is inverted in the firmware; the software hides this, so you set 0 to 10 and higher is faster.

Known limits:

- Wire speed 0 is invalid: effects glitch and stop. The software never sends it, so speed 9 and 10 run at the same speed (found on the installed 0.1.1 package, by user report, no log). See [usage.md](usage.md).
- Rainbow works but showed only red, orange, yellow and green on regions, so it seems not to use all 7 palette colours. This is not explained.
- Raindrop did nothing on this revision, so it is not offered. The daemon refuses it unless you pass `--allow-unverified` (CLI) or the `allow_unverified` option (D-Bus).

### Keyboard: not tested yet

- Wave directions other than left to right, and the direction byte on the other effects.
- Behaviour across suspend and resume (the daemon re-applies the state after resume regardless).
- The slow end of the speed range (user 0, wire 10) on its own, and whether user 9 and 10 look identical. The speed sweep step of the installed hardware test covers this.
- The brightness-only frame and any colour cast of the zone colours.
- Whether the keyboard re-enumerates on the USB bus in ways other than suspend.
- The GUI on screen, and installs on a Fedora family system.

The open items and their status are tracked in [todo.md](../todo.md). The script used to test the installed package is described in [../tests/hardware/README.md](../tests/hardware/README.md).

## Fans and battery

Status: manual fan control is verified on the A62 / G1555 MUV (hardware test on 2026-12-12, results below), so manual modes need no `--allow-unverified` on this model. The automatic mode, which leaves everything to the firmware, stays the default. The battery charge limit is not available on this BIOS (see the results).

What is known about this laptop's firmware (BIOS N.1.02, 2019):

- It has the Uniwill WMI interface (`ABBC0F6D` to `ABBC0F72`), which `qc71_laptop` uses.
- It does not have the `INOU0000` ACPI device that the mainline `uniwill-laptop` driver needs, so that driver cannot bind.
- Whether the EC reports fan boost support (which decides whether `qc71_laptop` creates the fan control files) and whether the charge limit passes the module's BIOS check are not known yet.

### Test plan

Run these in order on the laptop, with the module installed and loaded (see [install.md](install.md)), and stop at the first surprise. Watch `sensors` or `avell-ctl fan status` in a second terminal.

1. `sudo dmesg | grep -i qc71`: the module loads and lists its features (`fan-boost`, `charge-limit`).
2. `avell-ctl fan status`: both fan speeds and the two fan temperatures look plausible against `sensors`.
3. `avell-ctl fan fixed 60 --allow-unverified`: both fans change speed audibly within a few seconds, and `fan status` shows the new duty.
4. `avell-ctl fan fixed 25 --allow-unverified` and `avell-ctl fan fixed 100 --allow-unverified`: the extremes work, and the fans never stop.
5. `avell-ctl fan auto`: the firmware takes over again, and the keyboard backlight and performance mode keys work as before.
6. A preset curve under load (`avell-ctl fan preset balanced --allow-unverified`, then a compile or `stress-ng --cpu 0`): the speed follows the temperature, and `avell-ctl fan full-speed-temp 75` forces full speed once the CPU passes 75 °C.
7. Suspend and resume with a manual mode on: the fans run under firmware control while suspended and return to the mode after resume.
8. `sudo systemctl kill -s KILL avell-ctld`: the unit's stop step hands the fans back to the firmware.
9. `avell-ctl battery limit 80`, then charge past 80 %: charging stops near 80 %, and the limit survives a reboot.

When steps 2 to 8 pass, the model goes into `VERIFIED_FAN_MODELS` in `cooling.py`, and the results and the date go on this page.

### Fan and battery test results

Tested on 2026-12-12 on the A62 / G1555 MUV (BIOS N.1.02, kernel 7.0.0-48, `qc71_laptop` from the `kmod/` submodule, signed with an enrolled MOK under Secure Boot). Steps 2 to 8 passed, so the model is in `VERIFIED_FAN_MODELS`.

| Step | Result |
|---|---|
| 1. Module loads | Passed for fans: features `super-key-lock fan-boost`. No `charge-limit`: the module finds no DMI match for this model, so the battery submodule returns ENODEV. (Its BIOS 1.14 check is for the QC71 BIOS line, not this Tongfang N.1.02 BIOS.) |
| 2. Readings | Passed. Idle at about 2220 and 2265 rpm; `fan1_temp` 52 °C against a CPU package of 50 °C and an ACPI zone of 52 °C. |
| 3. Fixed 60 % | Passed. Both fans went from about 2240 rpm to about 3820 and 3900 rpm within 2 seconds and held steady; `pwm1_enable` 1, `manual_control` 1. |
| 4. Extremes | Passed. 25 %: about 1880 and 1920 rpm, never stopping. 100 %: about 5500 and 5620 rpm. |
| 5. Back to auto | Passed. `pwm1_enable` 2, `manual_control` 0, fans back to about 2220 rpm. The keyboard backlight keys work as before. The performance key beside the power button produced no event on any path (input devices, HID reports, the three WMI event GUIDs, CPU power limits, turbo, frequency cap, TCC offset), with or without the module, so there was nothing for the module to break. |
| 6. Curve under load | Passed after one fix. The balanced curve under `stress-ng --cpu 0` went to 60 %, 68 % and then 100 % (forced) at 75 °C or more, and came back down in small steps. The first run found that single CPU cores jump 15 °C or more for about a second on short bursts of work, which made the fans surge at 50 °C; the policy now uses the lowest of the last three readings (see [usage.md](usage.md)). |
| 7. Suspend and resume | Passed on two cycles. The fans went to the firmware 1 second before sleep and fixed 40 % came back on resume. |
| 8. Daemon killed | Passed. `ExecStopPost` handed the fans back within about 0.5 seconds; systemd restarted the daemon after 2 seconds and it re-applied fixed 40 %. |
| 9. Charge limit | Not possible: the driver offers no charge limit on this BIOS (step 1). |

Other findings:

- Under firmware control the EC does not update the duty registers: `pwm2` keeps the last value written in manual mode. The duty is not reported in automatic mode.
- The CPU package power limits read PL1 = PL2 = 35 W. The DSDT applies power limits, TCC offset and turbo from the EC through SMI (EC queries `_Q70` to `_Q72`) and caps performance through `_PPC` (`_Q40` to `_Q47`).

## Related documentation

- [protocol.md](protocol.md): frames, evidence and the verified and unverified table.
- [embedded-controller.md](embedded-controller.md): the EC path and what is unverified for fans and battery.
- [usage.md](usage.md): how the limits show up in the CLI and GUI.
- [safety.md](safety.md): what is sent to the device.
- [install.md](install.md): installing after checking the revision.
- [development.md](development.md): running the hardware test script.
- [troubleshooting.md](troubleshooting.md): what to do when the keyboard is not found.
