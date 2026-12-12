<p align="center"><img src="deploy/io.github.andremmfaria.AvellControl.svg" alt="avell-control logo: an open laptop with a temperature gauge on the screen and four lit keyboard zones" width="128" height="128"></p>

<h1 align="center">avell-control</h1>

A small control centre for the Avell A62 / G1555 MUV laptop on Linux: the 4 zone keyboard backlight, the fans and the battery charge limit. A daemon owns the hardware and exposes a D-Bus interface; a command line tool and a GTK4 app are its clients.

It started as a keyboard backlight tool (formerly avell-keyboard-rgb) and grew to cover the rest of the laptop. The keyboard part works with the ITE 8291 controller (USB `048d:ce00`, bcdDevice 0.02) on other laptops too. Fans and battery need the `qc71_laptop` kernel module for Uniwill based laptops, shipped here as a DKMS package.

This is an independent, unofficial project, not affiliated with or endorsed by Avell, Uniwill, ITE or Clevo. Product names are used only to identify the hardware this software works with.

Status: version 0.2.0. The keyboard backlight is verified on real hardware (2026-11-24), and manual fan control on the A62 / G1555 MUV (2026-12-12). The battery charge limit is not available on that laptop's BIOS. On other models manual fan modes are off until you allow them. See [docs/hardware.md](docs/hardware.md).

## Features

- **Keyboard:** four zone colours, brightness 0 to 50, firmware effects (breathing, wave, rainbow, flashing, gradient), software effects run by the daemon (`cpu-temp`, `battery`, `fade`), named profiles.
- **Fans:** speeds and temperatures, automatic (firmware) mode, a fixed speed, three preset curves or your own curve. Never below 25 %, full speed at a temperature you choose (90 °C by default), and back to firmware control on any error, on suspend and when the daemon stops.
- **Performance:** the firmware's office and gaming modes, which set the CPU power limits (35/35 W and 50/55 W on the A62), the key beside the power button, which toggles them, fan boost (the firmware's full speed) and the Windows key lock.
- **Battery:** stop charging at a limit from 50 to 100 %, re-applied at every start, where the firmware has one (the A62's does not).
- **App:** a sidebar with Overview, Keyboard, Fans and Battery pages.
- The daemon runs as an unprivileged user and never writes keyboard or EC firmware.

## Quick start

```text
sudo apt install ./avell-control_<version>_all.deb ./avell-control-dkms_<version>_all.deb
sudo avell-control-enroll-key       # only with Secure Boot on; then reboot and choose Enroll MOK
avell-ctl status
avell-ctl fan status
avell-ctl battery limit 80
avell-control-gui
```

Packages are attached to each [release](https://github.com/andremmfaria/avell-control/releases). Fedora family systems use the `.rpm` files with `sudo dnf install`. `avell-control-dkms` is optional: without it, the keyboard works and the fan and battery pages say the driver is missing.

## Documentation

- [docs/README.md](docs/README.md): documentation index and reading order.
- [docs/install.md](docs/install.md): packages, the kernel module and Secure Boot, requirements, uninstalling.
- [docs/usage.md](docs/usage.md): CLI reference and the app: keyboard, fans, battery.
- [docs/hardware.md](docs/hardware.md): supported hardware, limits, and the hardware test results and plan.
- [docs/safety.md](docs/safety.md): what the daemon sends, the fan safety rules, the permissions model.
- [docs/troubleshooting.md](docs/troubleshooting.md): common problems and what to check.
- [docs/development.md](docs/development.md): repository layout, tests, packaging, CI and releases.
- [docs/protocol.md](docs/protocol.md): the keyboard's USB protocol, with verified and unverified assumptions.
- [docs/embedded-controller.md](docs/embedded-controller.md): the EC, the kernel module and its sysfs files.
- [docs/dbus-interface.md](docs/dbus-interface.md): the D-Bus contract between daemon and clients.
- [todo.md](todo.md): open items and roadmap.
- [LICENSE](LICENSE): MIT. The kernel module in `kmod/` is GPL-2.0, see [its licence](https://github.com/pobrn/qc71_laptop/blob/master/LICENSE).
