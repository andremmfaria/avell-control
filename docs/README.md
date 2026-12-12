# Documentation

This directory holds the documentation of avell-control, a daemon, command line tool and GTK4 app for the Avell A62 / G1555 MUV laptop: the 4 zone keyboard backlight, the fans and the battery charge limit. The project overview is in the [root README](../README.md); the roadmap is in [todo.md](../todo.md).

## Reading order

If you only want to use it, read these in order:

1. [install.md](install.md): install the packages (and the kernel module for fans and battery), Secure Boot, and what the packages set up.
2. [usage.md](usage.md): the `avell-ctl` commands and the app for the keyboard, the fans and the battery.
3. [troubleshooting.md](troubleshooting.md): what to check when something does not work.

Before you trust it on your laptop, read these:

1. [hardware.md](hardware.md): which laptops and keyboards are supported, the known limits and what has been tested on real hardware.
2. [safety.md](safety.md): what the daemon sends, the rules the fan controller follows, and which permissions it needs.
3. [embedded-controller.md](embedded-controller.md): how fans and battery are reached, and what is not verified yet.

If you want to change the code or write another client, read these:

1. [development.md](development.md): repository layout, dev setup, tests, packaging, CI and releases.
2. [protocol.md](protocol.md): the keyboard's wire protocol and the evidence behind each assumption.
3. [embedded-controller.md](embedded-controller.md): the EC path, the kernel module and its sysfs files.
4. [dbus-interface.md](dbus-interface.md): the D-Bus API that every client uses.

Hardware test scripts have their own short guide in [../tests/hardware/README.md](../tests/hardware/README.md).

## Index

| File | Contents |
|---|---|
| [install.md](install.md) | Packages, the kernel module, Secure Boot, requirements, uninstalling, what the packages install |
| [usage.md](usage.md) | CLI reference, the app, keyboard effects and profiles, fan modes and curves, charge limit |
| [hardware.md](hardware.md) | Supported hardware, how to check bcdDevice, unsupported devices, test results, fan and battery test plan |
| [safety.md](safety.md) | Frames sent, clamping, no firmware writes, fan safety rules, permissions model |
| [troubleshooting.md](troubleshooting.md) | Not authorized, daemon not running, keyboard missing, module not loaded, fans, charge limit, suspend |
| [development.md](development.md) | Layout, dev setup, tests, hardware test, packaging, CI, release flow |
| [protocol.md](protocol.md) | Keyboard device, transport, frames, hardware test evidence |
| [embedded-controller.md](embedded-controller.md) | The EC path, the qc71_laptop module, sysfs files, registers, what is unverified |
| [dbus-interface.md](dbus-interface.md) | Bus names, interface XML, methods, errors, daemon guarantees |

## Related documentation

- [Project README](../README.md)
- [install.md](install.md)
- [usage.md](usage.md)
- [hardware.md](hardware.md)
- [safety.md](safety.md)
- [troubleshooting.md](troubleshooting.md)
- [development.md](development.md)
- [protocol.md](protocol.md)
- [embedded-controller.md](embedded-controller.md)
- [dbus-interface.md](dbus-interface.md)
