# Embedded controller and kernel module

Fans, fan temperatures and the battery charge limit are handled by the laptop's embedded controller (EC). avell-control reaches it through the `qc71_laptop` kernel module, packaged as `avell-control-dkms`. This page describes that path and what is known about it. The keyboard backlight does not use any of this; it has its own USB protocol, described in [protocol.md](protocol.md).

## The path to the EC

```text
avell-ctld (unprivileged)  ->  sysfs files  ->  qc71_laptop  ->  ACPI WMI method WMBC  ->  EC
```

- The firmware exposes the EC through ACPI WMI, GUID `ABBC0F6F-8EA1-11D1-00A0-C90629100000`, method `WMBC` with function 4. The buffer holds a 16 bit EC address and selects a read or a write. The firmware takes its own EC lock, so these calls do not race the firmware's own EC traffic.
- `qc71_laptop` wraps that in `ec_read_byte` and `ec_write_byte` and builds the sysfs interface on top. The daemon never talks to WMI or to the EC directly: it reads and writes the module's sysfs files.
- The mainline `uniwill-laptop` driver supports similar machines but needs an ACPI device (`INOU0000`) that this firmware does not have, so it cannot bind here. The DKMS package blacklists it so that the two never compete. On a machine where only `uniwill-laptop` loads, avell-control shows fan speeds read only.
- Kernel lockdown under Secure Boot blocks the other ways into the EC (`ec_sys` writes, `/dev/port`), so a signed module is the only route. See [install.md](install.md) for enrolling the DKMS signing key.

The module is upstream's code with the fork's changes, included as a git submodule in `kmod/`:

- a build fix (sent upstream as pull request 24);
- the performance mode and fan boost files, and automatic fan control that keeps the selected mode instead of always switching to office;
- a read only EC view in debugfs (`ecdump=1` creates `/sys/kernel/debug/qc71_laptop/ec_ro`, which works under lockdown);
- raw `ec_read` and `ec_write` files for hardware tests (`ecwrite=1`).

The parameters are off by default. The module's own README is `kmod/README.md`.

## What the module exposes

| sysfs file | Meaning | Used by |
|---|---|---|
| hwmon `qc71_laptop.hwmon.fan`: `fan1_input`, `fan2_input` | Fan speeds in rpm | Status, Overview |
| same chip: `temp1_input`, `temp2_input` (labels `fan1_temp`, `fan2_temp`) | The temperatures the EC uses for each fan | Status; the curve follows the hottest sensor |
| hwmon `qc71_laptop.hwmon.pwm`: `pwm1_enable` | 0 full speed, 1 manual, 2 automatic (firmware) | Fan modes |
| same chip: `pwm1`, `pwm2` | Fan duty 0 to 255 (the EC's 0 to 200, scaled) | Fixed speed and curves |
| `/sys/devices/platform/qc71_laptop/manual_control` | Must be 1 before manual fan control is accepted | Fan modes |
| same directory: `performance_mode` | `office` or `gaming`; added in the fork, shown when the EC has the third fan interface (`0x0782` bit 3) | Performance mode |
| same directory: `fan_boost` | 1 while the EC runs its own full speed state; added in the fork | `fan boost`, the key's state |
| same directory: `super_key_lock` | 1 while the Windows key is disabled | `superkey` |
| same directory: `ec_read`, `ec_write` | Raw EC access for testing, only with the module parameter `ecwrite=1` (root only) | Nothing; hardware tests by hand |
| `/sys/class/power_supply/BAT*/charge_control_end_threshold` | Stop charging at this percentage | Battery charge limit |

The CPU temperature comes from the kernel's `coretemp` driver, not from the EC.

The pwm chip is created only when the EC reports fan boost support, and the charge limit only when the firmware passes the module's feature check (on Intel machines, BIOS version 114 or newer with a blank OEM string 18). If either is missing, the GUI and `avell-ctl` say the driver does not offer it.

## EC registers

The addresses below are the ones the module uses. Most come from upstream qc71_laptop and the Uniwill Windows Control Center, not from vendor documentation.

| Address | Meaning |
|---|---|
| `0x0751` | Fan control and performance mode: `0xA0` office, `0x00` gaming, bit 6 (`0x40`) fan boost, which manual duty control also uses |
| `0x0741` bit 0 | Manual mode; the vendor's Windows software calls it "application present". While it is clear, the EC ignores the custom power limits |
| `0x0782` | BIOS OEM byte 2: bit 3 third fan interface (office and gaming), bit 4 default mode is office (`0x1D` on the A62) |
| `0x0783`, `0x0784` | Custom PL1 and PL2 in watts, 0 for the mode's default; clamped to 50/55 W on the A62 |
| `0x0730` to `0x0732`, `0x0734` to `0x0736` | The EC's default PL1, PL2 and PL4 for gaming (60, 65, 110 on the A62) and office (35, 35, 110). The gaming values are clamped to 50/55 W in practice |
| `0x0768` bit 2 | Fan boost is on |
| `0x1804`, `0x1809` | Fan 1 and fan 2 duty, 0 to 200 |
| `0x0464`, `0x046C` | Fan 1 and fan 2 speed |
| `0x043E`, `0x044F` | Fan 1 and fan 2 temperature |
| `0x07B9` | Battery charge limit (bits 0 to 6); 100 % is stored as 0 |
| `0x0765` bit 7 | Fan boost supported |
| `0x0740`, `0x0456` | Project and platform id, logged at module load |

## Verified and unverified

The fan path is verified on the A62 / G1555 MUV (hardware test on 2026-12-12, results in [hardware.md](hardware.md)):

- Writing the duty registers `0x1804` and `0x1809`, which the mainline driver calls "unstable on some models" and exposes read only, worked reliably from 25 % to 100 % on this model. Under firmware control the EC does not keep them current, so they are not reported then.
- Manual fan modes need no explicit consent on this model. On other models they are refused unless the caller allows them (the GUI switch "Allow manual fan control", `avell-ctl fan ... --allow-unverified`, or the D-Bus option `allow_unverified`).
- The EC has no charge limit. Its capability byte (`0x078E`) reports none, and a test that wrote a 70 % limit to `0x07B9` with the battery at 84 % changed nothing in 2 minutes: it kept charging and the "limit reached" bit never came on. The register was set back to 0. The vendor's Windows software has no charge limit for this board either.
- Upstream qc71_laptop wrote `0xA0` to `0x0751` whenever it handed the fans back to the EC, which is office mode on this EC: every return to automatic fan control capped the CPU at 35 W. The fork writes the selected mode instead.
- Under manual fan control the EC applies the gaming limits whatever the mode. In office mode the fork writes the office defaults to the custom power limit registers, which the EC honours while the manual bit is set, so the limits follow the mode in every fan mode.

The safety rules that hold either way are in [safety.md](safety.md). The steps of the hardware test are in [hardware.md](hardware.md).

## Related documentation

- [hardware.md](hardware.md): supported laptops and the test plan for fans and battery.
- [safety.md](safety.md): the rules the fan controller follows.
- [install.md](install.md): the DKMS package and Secure Boot.
- [protocol.md](protocol.md): the keyboard's own USB protocol.
- [troubleshooting.md](troubleshooting.md): when the module does not load.
- [development.md](development.md): the `kmod/` tree and its checks.
