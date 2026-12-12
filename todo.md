# TODO

Open items for the keyboard (first hardware test on 2026-11-24, see [docs/protocol.md](docs/protocol.md)) and for fans and battery (fan control verified on 2026-12-12, see [docs/embedded-controller.md](docs/embedded-controller.md)). Results are in [docs/hardware.md](docs/hardware.md); development notes in [docs/development.md](docs/development.md).

## Fans and battery (0.2.0)

- [x] Enroll the DKMS signing key on branco, install `avell-control-dkms`, and check that `qc71_laptop` loads and which features it reports (2026-12-12: `super-key-lock fan-boost`).
- [x] Run the fan and battery test plan in [docs/hardware.md](docs/hardware.md); the model is in `VERIFIED_FAN_MODELS` and the results are recorded (2026-12-12).
- [x] Find out whether the charge limit appears on this BIOS (N.1.02): the module does not offer it (no DMI match).
- [x] Find out whether this EC (Tongfang GK5CP, BIOS N.1.02) implements the charge register `0x07B9`: a read-only dump (the fork's `ec-readonly-dump` branch, module parameter `ecdump`) shows `0x07B9` = 0 and the capability byte `0x078E` = 0, so this EC reports no charge limit support. The vendor's Gaming Center has no charge limit for it either.
- [ ] Check whether manual control stops the EC from switching the keyboard backlight level and performance mode on Fn keys, as upstream notes, and whether that matters while in a manual mode.
- [ ] Test at the keyboard with the fork's module: the fan boost key in office and in gaming mode (the module should put the selected mode back when boost ends), `avell-ctl superkey lock`, Fn lock (`0x074E` bit 4, hidden by the module on this BIOS) and the power LED setting (`0x07A5` bits 0 and 1).
- [ ] Find out whether fan always on and reduced duty cycle (`0x07A3`) do anything on this EC, with the laptop cool enough for the fans to idle down.
- [ ] Send the performance mode and fan boost changes of the fork upstream (qc71_laptop), and mention the office mode problem on issue 25.
- [ ] Read XMG's changelog for BIOS N.1.05 and EC 1.12.62 (XMG CORE 15 M19, a GK5CP sister board) from download.schenker-tech.de in a browser.
- [ ] Follow up on qc71_laptop upstream: issue 25 introduces both pull requests, 24 (build warning fix) and 26 (A62 DMI entry).
- [ ] Follow up on Wer-Wolf/uniwill-laptop issue 23 (EC access through WMI method `WMBC` for laptops without `INOU0000`); a patch needs kernel 7.2 to test.
- [ ] Compile `kmod/` in CI against the distribution kernel headers.
- [ ] A curve editor in the app (today custom curves are set with `avell-ctl fan curve`).

## Pending decision

- [ ] Add a udev rule line that signals the daemon (SIGHUP via systemd) when the keyboard device is added, so the daemon reopens the hidraw node and reapplies the saved state right after a re-enumeration that is not a suspend. Today it only recovers after a failed write and a 5 second retry. The alternative is a pyudev listener inside the daemon, which adds a dependency on both distros.

## Verification on hardware

- [ ] Wave directions other than BEHAV 1 (left to right), and the BEHAV byte on the other effects.
- [ ] Rainbow showed only red, orange, yellow and green on four regions, so find out whether it uses the palette slots and how.
- [ ] State across suspend and resume (logind PrepareForSleep reapply path).
- [ ] Confirm the slow end of the speed range (user 0, wire 10) and that user 9 and 10 look identical, using the speed sweep step of [tests/hardware/hw-test-installed.py](tests/hardware/README.md).
- [ ] Brightness-only frame and colour cast of the zone colours.
- [ ] Look at the app on screen on the laptop. So far: GUI tests under a virtual display, and screenshots of every page rendered headless.

## Packaging and CI

- [ ] Confirm the first GitHub Actions runs (CI, Package, Tag Release) are green, and fix anything that fails.
- [ ] Install the built .deb on branco and check the daemon, polkit path, udev rule, sysusers and maintainer scripts on a real system. Partly done: installed on branco, the polkit owner annotation bug was found and fixed in 0.1.1; icon and maintainer-script checks still to confirm.
- [ ] Run the rpm checks (skipped locally because rpm is not installed; CI runs them) and test an install on a Fedora-family system.
- [ ] Rename the GitHub repository from avell-keyboard-rgb to avell-control (the docs already link to the new name, so those links only work after the rename; GitHub then redirects the old name).
- [x] Test the code on Python 3.10 to 3.14 and in a venv without PyGObject (CI job `portable` runs the suite on 3.10 to 3.14 without PyGObject, and `tests/test_imports.py` pins which modules import without `gi`).

## Possible later work

- [ ] Raindrop mode does nothing on rev 0.02, so it is rejected unless `--allow-unverified` is passed. Revisit only if another firmware revision turns up.
- [ ] Identify the Windows driver with the Chinese-lettered name (Avell or Clevo control software) from Device Manager details, to see whether it exposes anything beyond the 4 zones.
