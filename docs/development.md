# Development

The open items and roadmap are in [todo.md](../todo.md). Install and runtime details for users are in [install.md](install.md).

## Repository layout

| Path | Contents |
|---|---|
| `src/avell_control/protocol.py` | All wire constants and frame builders, including the speed inversion |
| `src/avell_control/hidraw.py` | Device discovery and the `HIDIOCSFEATURE` ioctl |
| `src/avell_control/state.py` | State model, validation and the store for the state file and profiles |
| `src/avell_control/effects.py` | Software effects and the engine that paces them |
| `src/avell_control/controller.py` | Keyboard daemon logic without D-Bus |
| `src/avell_control/cooling.py` | Fans and battery: sysfs discovery and access (`SysfsHardware`), settings (`CoolingStore`), the fan controller and its safety rules (`CoolingController`). No GTK, no D-Bus |
| `src/avell_control/dbus_api.py`, `dbus_service.py`, `daemon.py` | The D-Bus contract, the service and the `avell-ctld` entry point |
| `src/avell_control/dbus_client.py`, `cli.py` | The shared D-Bus client and `avell-ctl` |
| `src/avell_control/gui/` | `avell-control-gui`: `window.py` (sidebar and page switching, daemon traffic), `keyboard_page.py`, `system_pages.py` (Overview, Fans, Battery), `common.py` (protocols, CSS, page base) |
| `kmod/` | The `qc71_laptop` kernel module (GPL-2.0), a git submodule: the fork `andremmfaria/qc71_laptop`, branch `avell-control`, which is upstream plus the changes listed in [embedded-controller.md](embedded-controller.md) |
| `deploy/` | Launchers, `libexec/sysfs-helper`, systemd unit, udev rule, sysusers file, D-Bus and polkit files, desktop entry, icons, maintainer scripts, the DKMS package's files in `dkms/`, and the deploy checks |
| `docs/` | This documentation |
| `tests/` | The test suite; `tests/hardware/` holds the interactive hardware test |
| `nfpm.yaml`, `nfpm-dkms.yaml` | The package definitions: `avell-control` and `avell-control-dkms` |
| `mise.toml` | Pins nfpm and shellcheck for local checks |
| `.github/workflows/` | CI, packaging and tagging workflows |

The D-Bus contract is in [dbus-interface.md](dbus-interface.md), the keyboard protocol in [protocol.md](protocol.md), and the fan and battery path in [embedded-controller.md](embedded-controller.md).

## Development setup

Clone with `--recurse-submodules` (or run `git submodule update --init`) to get the kernel module in `kmod/`; see the submodule section below. PyGObject comes from the distribution, so the virtual environment uses system site packages.

```text
uv venv --system-site-packages --python /usr/bin/python3 .venv
uv pip install --python .venv/bin/python pytest ruff mypy
uv pip install --python .venv/bin/python --no-deps -e .
```

The `dev` extra in `pyproject.toml` lists the same tools. Without uv, `python3 -m venv --system-site-packages .venv` and pip work the same way.

The packaging and shell tools come from [mise](https://mise.jdx.dev): `mise install` in the checkout installs the versions pinned in `mise.toml` (nfpm, the same version CI uses, and shellcheck), and puts them on `PATH` inside the checkout.

Run the daemon on a private session bus without a keyboard or root, then use the CLI against it:

```text
avell-ctld --bus session --no-polkit --state-dir /tmp/avell-state
avell-ctl --bus session status
```

The daemon reports the keyboard as not found and retries. `--no-polkit` is refused on the system bus.

For fans and battery without the laptop, point the daemon at a fake sysfs tree with `--sysfs-root DIR`. `tests/conftest.py` has `FakeSysfs`, which builds one laid out like the real thing (qc71 platform device, the two hwmon chips with their `/sys/class/hwmon` links, `coretemp`, a battery); a few lines of Python build a tree you can then change by hand while `avell-ctl fan status` and the app follow along.

## Tests and checks

```text
xvfb-run -a .venv/bin/pytest -q -p no:warnings
.venv/bin/ruff format --check .
.venv/bin/ruff check .
.venv/bin/mypy src tests
deploy/check-deploy.sh
```

The suite uses a fake keyboard and a private D-Bus daemon, so no hardware or root is needed. The GUI tests need a display, which `xvfb-run` provides, and skip without one. Tests use an allow-all authorizer, so they cannot show polkit problems on a real install; `tests/test_deploy_policy.py` and `deploy/check-deploy.sh` guard the owner annotation instead (see [safety.md](safety.md)). `tests/test_imports.py` pins which modules must import without PyGObject, and `tests/test_docs_links.py` checks the links in the Markdown files. Fans and battery are tested against `FakeSysfs` (`tests/test_cooling.py`, and over D-Bus in `tests/test_dbus.py`), and `tests/test_sysfs_helper.py` runs the root helper against it.

`deploy/check-deploy.sh` checks shell syntax (and shellcheck when installed), the udev rule, the systemd unit and its hardening keys and helper lines, the polkit owner annotation on every action, the XML and desktop files, the icons, that every source in both nfpm files exists, the DKMS definition and the module's `Makefile`. Tools that are not installed are skipped with a message; `mise exec -- deploy/check-deploy.sh` brings shellcheck along.

The kernel module builds against the running kernel with `make -C kmod` (headers needed, nothing installed).

## The kernel module submodule

`kmod/` is a git submodule, so this repository records only which commit of the module it uses, not the module's history. It points at the fork [andremmfaria/qc71_laptop](https://github.com/andremmfaria/qc71_laptop), branch `avell-control`: upstream [pobrn/qc71_laptop](https://github.com/pobrn/qc71_laptop) plus the kernel 7.0 build fix sent as pobrn/qc71_laptop#24. Once that is merged, the submodule can point at upstream instead (`git submodule set-url kmod https://github.com/pobrn/qc71_laptop.git`).

```text
git clone --recurse-submodules git@github.com:andremmfaria/avell-control.git
git submodule update --init                    # in an existing clone
git submodule update --remote kmod             # move to the tip of the fork's avell-control branch
git add kmod && git commit                     # record the new module commit
```

Changes to the module itself are made in the fork, on a branch based on upstream `master`, and sent upstream from there; then the fork's `avell-control` branch picks them up and the submodule moves. Nothing under `kmod/` is edited in this repository. Our DKMS definition is `deploy/dkms/dkms.conf`; it replaces upstream's `dkms.conf` in the package.

## Hardware test

`tests/hardware/hw-test-installed.py` is an interactive script for a laptop with the real keyboard. See [../tests/hardware/README.md](../tests/hardware/README.md). The results so far, and the test plan for fans and battery, are in [hardware.md](hardware.md). Update `docs/protocol.md` (verified or unverified, with the evidence file name) and the constants in `protocol.py` from what a run shows, and nowhere else.

## Protocol rules

- Protocol constants live in `protocol.py` only. Everything above it uses user values (speed 0 to 10, higher is faster).
- The code was written from public protocol facts and the project's own hardware test. No code is copied from ite8291r3-ctl or tuxedo-drivers, which are GPL licensed.
- Firmware writes are not implemented and must not be added (see [safety.md](safety.md)).

## Packaging

Two nfpm files build architecture independent `.deb` and `.rpm` packages: `nfpm.yaml` for `avell-control`, `nfpm-dkms.yaml` for `avell-control-dkms`. The code is installed under `/usr/lib/avell-control` with launchers that set `PYTHONPATH`, and the module sources under `/usr/src/qc71_laptop-avell/` for DKMS (see [install.md](install.md)). The documentation is installed to `/usr/share/doc/avell-control/`. Build locally with nfpm:

```text
for config in nfpm.yaml nfpm-dkms.yaml; do
  for packager in deb rpm; do
    VERSION=0.2.0 mise exec -- nfpm package --config $config --packager $packager --target dist/
  done
done
deploy/check-packages.sh dist
```

`deploy/check-packages.sh` inspects the built packages: payload paths and modes, the documentation files, dependency names and relations (`Replaces`, `Conflicts`, `Recommends`), and maintainer scripts. It needs `dpkg-deb`, and runs the rpm checks only if `rpm` is installed. Build from a clean tree: a `__pycache__` directory left by a test run gets packaged and fails the check. When you add a file to `docs/`, add it to `nfpm.yaml` and to the list in `check-packages.sh`.

## Continuous integration and releases

| Workflow | Runs | Does |
|---|---|---|
| `ci.yml` (CI) | Push and pull requests to main | Job `test`: ruff format and check, mypy, `deploy/check-deploy.sh` and pytest under Xvfb. Job `portable`: pytest on Python 3.10 to 3.14 without PyGObject |
| `package.yml` (Package) | Called by Tag Release, on `v*` tags, and manually | Builds the `.deb` and `.rpm` of both packages with nfpm, runs `deploy/check-packages.sh`, lints the `.deb` with lintian (informational), uploads artifacts and attaches the four files to the GitHub release |
| `tag-release.yml` (Tag Release) | Every push to main | Reads the version from `pyproject.toml`, creates or force-moves the tag `v<version>` to the new commit, then calls Package |

Releasing: change `version` in `pyproject.toml` and push to main. Tag Release creates the new `v<version>` tag, and Package builds and attaches the packages. If the version is unchanged, a push to main moves the existing tag to the new commit and rebuilds that release's assets in place. Update the `VERSION=` examples in `nfpm.yaml` and this page when you bump.

## Icons

The master icon is `deploy/io.github.andremmfaria.AvellControl.svg`. It shows an open laptop: a temperature gauge running from cool green to hot red on the screen, and the four keyboard zone colours on the base. The PNGs from 16 to 512 pixels in `deploy/icons/` are generated from it with `deploy/render-icons.sh`, which uses librsvg through PyGObject (packages `gir1.2-rsvg-2.0` and `python3-gi`, nothing to install with pip), and are committed. Run it again after any change to the SVG. `nfpm.yaml` installs the SVG and the PNGs into the hicolor theme.

## Related documentation

- [../tests/hardware/README.md](../tests/hardware/README.md): the interactive hardware test.
- [../todo.md](../todo.md): open items and roadmap.
- [protocol.md](protocol.md): the protocol and the evidence for it.
- [dbus-interface.md](dbus-interface.md): the daemon contract.
- [install.md](install.md): what the package installs.
- [safety.md](safety.md): permissions and what is never sent.
- [hardware.md](hardware.md): hardware results.
- [troubleshooting.md](troubleshooting.md): running into problems on an installed system.
