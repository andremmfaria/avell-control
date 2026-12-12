# Safety

This page describes what the daemon sends to the keyboard, the rules it follows for the fans and the charge limit, and what permissions the installation uses. The keyboard frame formats are in [protocol.md](protocol.md); the fan and battery files are in [embedded-controller.md](embedded-controller.md).

## What the daemon sends to the keyboard

- Only the documented frames: colour definitions (`14 ...`), the mode frame and the off frame (both `08 ...`). No other opcode exists in the code. Each frame is 8 bytes and the transport refuses to send anything else.
- Every value is limited to its documented range before it reaches the wire: brightness 0 to 50, user speed 0 to 10, direction 0 to 4, colour channels 0 to 255, palette slots 1 to 7, zones 1 to 4. The clamping is in `protocol.py`. On the D-Bus interface, out of range values are rejected with `InvalidArgument` instead of being clamped, and the CLI clamps and prints a message before sending (see [dbus-interface.md](dbus-interface.md) and [usage.md](usage.md)).
- The wire speed byte is never 0, because wire speed 0 made effects glitch and stop on the real keyboard (see [hardware.md](hardware.md)).
- Software effects are paced: at most their `fps` (1 to 20, default 10) writes a second, and an unchanged frame is not sent again.
- Writes are serialised, so frames from different clients never interleave.

## No firmware writes, no flashing

- The daemon never writes to the keyboard firmware. The mode frame's save byte is always 0, and the persist frame that an earlier experiment used, along with its `save` command, was removed from the code.
- Persistence across power cycles is done by the daemon: it stores its own state in `/var/lib/avell-control/state.json` and re-applies it at start, after resume from suspend, and when the keyboard comes back. The keyboard forgets its state at power off.
- No firmware update or flashing code exists in this project.
- `raindrop` is rejected unless the caller passes `--allow-unverified`, because it did nothing on rev 0.02.

## Fans

The fan controller is written so that a mistake, a crash or a missing reading ends with the firmware in charge, never with stopped or stuck fans.

- **Automatic by default.** Until you choose a manual mode, the daemon only reads fan speeds and temperatures. It writes nothing to the EC, except the performance mode and the Windows key lock once you have chosen them.
- **Unverified models need consent.** Manual modes are refused unless the model is in the verified list or you allowed it (`--allow-unverified`, the app's switch, or the D-Bus option `allow_unverified`). The list holds the models that passed the hardware test; today that is the A62 / G1555 MUV (see [hardware.md](hardware.md)).
- **Never below 25 %.** No speed under 25 % is accepted or written, so a manual mode can never stop the fans.
- **Full speed when hot.** At or above the full speed temperature (70 to 95 °C, default 90) on any sensor, both fans run at 100 % whatever the mode, until the temperature drops again. The temperature has to stay there for 4 seconds (three readings 2 seconds apart) first, so one-second spikes of a single CPU core do not trigger it.
- **Back to the firmware on any failure.** If no temperature can be read, if a write fails, or if `pwm1_enable` does not read back as manual after a write, the daemon hands the fans back to the firmware (`pwm1_enable` 2, `manual_control` 0), records the error, and retries later.
- **The firmware taking over is undone.** If the EC switches itself back to automatic while a manual mode is on, the daemon notices on its next check (every 2 seconds) and applies the mode again.
- **Suspend and stop.** Before suspend and when the daemon stops, the fans go back to the firmware. If the daemon is killed before it can do that, the unit's stop step (`sysfs-helper release`, run as root) does it. At start, a manual mode left behind by an earlier run is released before anything else.
- **Bounded values.** Curves have 2 to 8 points with temperatures from 30 to 95 °C, rising, and speeds that never fall. The D-Bus interface rejects anything else with `InvalidArgument`.

## Performance mode and fan boost

- **The firmware's own settings only.** The performance mode chooses between the EC's office and gaming settings, which set the CPU power limits and the fan table themselves. avell-control does not offer custom power limits, even though the EC accepts them.
- **The firmware's thermal protection stays.** Both modes leave the CPU's own limits (TCC, PROCHOT) and the EC's fan control in place; on the A62 gaming mode ran at up to 84 °C with the fans rising on their own.
- **Fan boost is the firmware's full speed.** It needs no curve and no temperature reading; `fan auto` ends it.
- **Raw EC access is for tests only.** The fork's `ec_read` and `ec_write` files exist only with the module parameter `ecwrite=1`, are root only, and are not used by the daemon.

## Battery charge limit

Only values from 50 to 100 % are accepted. The limit is written to the battery's `charge_control_end_threshold` file, which the driver turns into one EC register; nothing else about charging is touched. `battery unmanaged` stops the daemon from writing it at all.

## Permissions model

| Piece | What it does |
|---|---|
| System user `avell-control` | The daemon runs as this unprivileged user, created by sysusers.d. It has no login |
| udev rule | Gives the group `avell-control` access to the keyboard's hidraw node with mode 0660, never world-writable; the daemon picks the vendor interface by its usage page. When the qc71_laptop devices appear it runs `sysfs-helper access` |
| `sysfs-helper` | The only code that runs as root. `access` gives the group `avell-control` write access (mode 0664) to exactly these sysfs files: `pwm1_enable`, `pwm1`, `pwm2`, `manual_control` and `charge_control_end_threshold`. `release` hands the fans back to the firmware. It never sets a speed |
| systemd unit | Runs as `avell-control` with sandboxing: no new privileges, no capabilities, `ProtectSystem=strict`, `ProtectHome`, no network, only hidraw character devices reachable, and a system call filter. `ProtectKernelTunables` is off because it would make all of `/sys` read only; as an unprivileged user the daemon can still write only the files above. It runs `sysfs-helper access` before the daemon and `sysfs-helper release` after it. Its state directory is `/var/lib/avell-control` |
| D-Bus policy | Controls who may own the service name and call it on the system bus |
| polkit action `io.github.andremmfaria.AvellControl.keyboard` | Needed for every method that changes the keyboard or the stored state. Allowed without a prompt for a local session that is active, denied otherwise |
| polkit action `io.github.andremmfaria.AvellControl.hardware` | Needed for every method that changes the fans or the charge limit. Asks an active local session for an administrator password and keeps it for a few minutes (`auth_admin_keep`); denied otherwise. [install.md](install.md) shows a rule that allows one account without the prompt |

Reading the state needs no authorisation, so anyone on the machine can run `avell-ctl status`, `fan status` and `battery status`. Profiles and state files are readable by anyone because the state directory mode is 0755 and the files are written with mode 0644; they contain colours, effect settings and fan and charge settings only.

The kernel module itself is the upstream `qc71_laptop` driver with the changes listed in [embedded-controller.md](embedded-controller.md) (a build fix sent upstream, the performance mode and fan boost files, and test-only EC access that is off by default), included as a git submodule. Under Secure Boot it is signed by DKMS with a key you enroll yourself (see [install.md](install.md)).

The daemon is not root, so polkit only lets it check callers of other users if each action names the daemon user as owner, using the `org.freedesktop.policykit.owner` annotation. `deploy/check-deploy.sh` and `tests/test_deploy_policy.py` enforce that the annotation, the unit's `User=` and the sysusers name match. If you see "not authorized" on every change, see [troubleshooting.md](troubleshooting.md).

## Related documentation

- [protocol.md](protocol.md): the frames and what is verified.
- [embedded-controller.md](embedded-controller.md): the fan and battery files and what is unverified.
- [hardware.md](hardware.md): evidence from the real keyboard.
- [dbus-interface.md](dbus-interface.md): authorisation and errors on the bus.
- [install.md](install.md): what the package sets up.
- [troubleshooting.md](troubleshooting.md): permission problems.
- [development.md](development.md): the checks that guard the deploy files.
