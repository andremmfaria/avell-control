# Install

Check [hardware.md](hardware.md) first. The keyboard part needs the ITE 8291 `048d:ce00` with bcdDevice 0.02; fans and battery need a Uniwill based laptop that the `qc71_laptop` module supports.

## Packages

There are two packages, both architecture independent, attached to each [release](https://github.com/andremmfaria/avell-control/releases):

| Package | Contents | Licence |
|---|---|---|
| `avell-control` | The daemon, `avell-ctl`, the app, and the system files they need | MIT |
| `avell-control-dkms` | The `qc71_laptop` kernel module sources, built by DKMS for each installed kernel. Needed for fans and battery; optional otherwise | GPL-2.0 |

```text
sudo apt install ./avell-control_<version>_all.deb ./avell-control-dkms_<version>_all.deb
sudo dnf install ./avell-control-<version>-1.noarch.rpm ./avell-control-dkms-<version>-1.noarch.rpm
```

`avell-control` recommends `avell-control-dkms`. It replaces the old `avell-keyboard-rgb` package, and its saved state and profiles are moved over at the first start. The packages are built from `nfpm.yaml` and `nfpm-dkms.yaml` by CI; see [development.md](development.md).

## The kernel module and Secure Boot

`avell-control-dkms` installs the sources to `/usr/src/qc71_laptop-avell/` and asks DKMS to build and install the module; the kernel headers for each kernel must be installed (`linux-headers-generic` on Ubuntu, `kernel-devel` on Fedora). DKMS rebuilds it for every new kernel. The package also blacklists the mainline `uniwill_laptop` module so that only one driver talks to the EC. Why that module cannot be used on this laptop is explained in [embedded-controller.md](embedded-controller.md).

With Secure Boot on, the kernel only loads signed modules. DKMS signs the module with its own key, and that key has to be enrolled once:

```text
sudo avell-control-enroll-key
```

The script checks whether Secure Boot is on, creates the DKMS key if there is none (and rebuilds the module with it), stops if the key is already enrolled, and otherwise runs `mokutil --import`, which asks for a one-time password. Then reboot. A blue "Perform MOK management" screen appears:

1. Press a key within 10 seconds, or it boots on and you have to run the script again.
2. Choose "Enroll MOK", then "Continue", then "Yes".
3. Type the password you chose, then choose "Reboot".

Check afterwards with `lsmod | grep qc71_laptop` and `avell-ctl fan status`. Keep Secure Boot on: the enrolled key is all the module needs.

## Requirements

Runtime dependencies are declared in the packages, so the package manager installs them.

| | Debian, Ubuntu (24.04 or newer) | Fedora |
|---|---|---|
| Python 3.10 or newer | `python3` | `python3` |
| PyGObject | `python3-gi` | `python3-gobject` |
| GTK 4 | `gir1.2-gtk-4.0` | `gtk4` |
| libadwaita 1.5 or newer | `gir1.2-adw-1` | `libadwaita` |
| D-Bus | `dbus` | `dbus-daemon` |
| polkit | `polkitd` (older: `policykit-1`) | `polkit` |
| systemd and udev | `systemd`, `udev` | `systemd` |
| DKMS (for `avell-control-dkms`) | `dkms` | `dkms` |

The Debian package lists `udev` as a dependency; the Fedora package declares `systemd` only.

## What the packages install

`avell-control`:

| Path | Purpose |
|---|---|
| `/usr/lib/avell-control/avell_control` | The Python code |
| `/usr/bin/avell-ctl`, `/usr/bin/avell-ctld`, `/usr/bin/avell-control-gui` | Launchers for the CLI, the daemon and the app |
| `/usr/lib/avell-control/sysfs-helper` | The only code that runs as root: gives the daemon's group write access to the fan and charge limit files, and hands the fans back to the firmware after the daemon stops |
| `/usr/lib/systemd/system/avell-ctld.service` | The daemon unit, with sandboxing |
| `/usr/lib/udev/rules.d/99-avell-control.rules` | Gives the `avell-control` group access to the keyboard's hidraw node (mode 0660), runs `sysfs-helper` when the qc71_laptop devices appear, and starts the daemon |
| `/usr/lib/sysusers.d/avell-control.conf` | Creates the system user and group `avell-control` |
| `/usr/share/dbus-1/system.d/io.github.andremmfaria.AvellControl.conf` | D-Bus policy |
| `/usr/share/dbus-1/system-services/io.github.andremmfaria.AvellControl.service` | D-Bus activation |
| `/usr/share/polkit-1/actions/io.github.andremmfaria.AvellControl.policy` | The two polkit actions that authorise changes |
| `/usr/share/applications/` and `/usr/share/icons/hicolor/` | Desktop entry and icons for the app |
| `/usr/share/doc/avell-control/` | This documentation (`README.md`, `todo.md` and `docs/`) and the licence as `copyright` |

`avell-control-dkms`:

| Path | Purpose |
|---|---|
| `/usr/src/qc71_laptop-avell/` | The module sources, upstream's `Makefile` and our `dkms.conf` |
| `/usr/sbin/avell-control-enroll-key` | The Secure Boot key enrollment script |
| `/usr/lib/modprobe.d/avell-control-dkms.conf` | Blacklists `uniwill_laptop` |
| `/usr/share/doc/avell-control-dkms/` | The upstream README and the GPL as `copyright` |

The Python code lives in a private directory because the distributions disagree about where architecture independent Python code goes (`dist-packages` on Debian, a Python version specific `site-packages` on Fedora). A private directory keeps one package working across Python releases up to 3.14. The launchers put that directory on `PYTHONPATH` and run `/usr/bin/python3`. It also means pip is never involved, so PEP 668 "externally managed environment" does not apply.

After installing or upgrading, the maintainer script of `avell-control` creates the user (`systemd-sysusers`), reloads udev rules and re-triggers the keyboard and the qc71_laptop devices, reloads systemd and D-Bus, restarts a running daemon, and refreshes the icon and desktop caches. The daemon starts when the keyboard or the module appears (udev) or when a client calls it (D-Bus activation); the unit is not enabled at boot. What each piece allows is explained in [safety.md](safety.md).

## Changing fans without a password

Fan and charge limit changes use the polkit action `io.github.andremmfaria.AvellControl.hardware`, which asks for an administrator password and remembers it for a few minutes. To allow your own account without a prompt, add a polkit rule, for example `/etc/polkit-1/rules.d/50-avell-control.rules`:

```text
polkit.addRule(function(action, subject) {
    if (action.id == "io.github.andremmfaria.AvellControl.hardware" &&
        subject.user == "YOUR_USER_NAME" && subject.active && subject.local) {
        return polkit.Result.YES;
    }
});
```

Keyboard changes need no password in an active local session.

## From source

Running from a checkout is meant for development and does not need root: start the daemon on a private session bus without polkit, optionally against a fake sysfs tree, then point the CLI at it. The steps are in [development.md](development.md). The kernel module builds from `kmod/` with `make`.

To install on your own machine from a checkout, `deploy/install-from-checkout.sh` does the whole sequence as your user (with sudo where needed): with Secure Boot on and the DKMS key not enrolled, it runs `avell-control-enroll-key` and stops for the reboot; run it again afterwards and it builds both packages from the committed files (`git archive` of `HEAD`, with nfpm from `mise.toml`), installs them with apt or dnf, loads the module and shows `avell-ctl fan status` and `battery status`.

Installing the files by hand, without packages, is not documented or tested. The files the packages install and their destinations are listed in `nfpm.yaml` and `nfpm-dkms.yaml`; the udev rule header notes that from source it is copied to `/etc/udev/rules.d/`. The user `avell-control`, the D-Bus policy and the polkit actions (including their owner annotation, see [troubleshooting.md](troubleshooting.md)) must all be in place for the daemon to work as a system service.

## Uninstalling

Remove the packages with `sudo apt remove avell-control avell-control-dkms` or the `dnf` equivalent. Removing `avell-control-dkms` first hands the fans back to the firmware, then removes the module from DKMS. The pre-removal script of `avell-control` stops the daemon, and its post-removal script reloads udev and systemd.

Removal keeps the saved state, profiles and fan settings in `/var/lib/avell-control` and keeps the `avell-control` user. These are not deleted on purge either, because the maintainer scripts never delete them. To remove them by hand, delete that directory and run `sudo userdel avell-control`. The enrolled DKMS key stays in the firmware; `sudo mokutil --delete /var/lib/shim-signed/mok/MOK.der` (Ubuntu) or `sudo mokutil --delete /var/lib/dkms/mok.pub` (other distributions) and a reboot remove it.

## Related documentation

- [usage.md](usage.md): what to run after installing.
- [hardware.md](hardware.md): check your laptop is supported before installing.
- [embedded-controller.md](embedded-controller.md): what the kernel module does.
- [safety.md](safety.md): the permissions model the packages set up.
- [troubleshooting.md](troubleshooting.md): problems after installing.
- [development.md](development.md): packaging, CI and running from source.
