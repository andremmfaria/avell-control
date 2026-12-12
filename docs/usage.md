# Usage

The `avell-ctl` command and the `avell-control-gui` app are both clients of the `avell-ctld` daemon, which drives the keyboard, the fans and the battery charge limit. See [install.md](install.md) for setting it up and [hardware.md](hardware.md) for what the hardware can and cannot do. Changing the keyboard needs an active local session; changing fans or the charge limit also asks for an administrator password, explained in [safety.md](safety.md).

## Keyboard concepts

- **Zones.** The keyboard has 4 colour zones, numbered 1 to 4 from far left to far right. Keys are not individually addressable.
- **Colours.** Six hex digits, `rrggbb`, with an optional leading `#`.
- **Brightness.** 0 to 50. 0 is no backlight.
- **Speed.** 0 to 10, higher is faster, default 5. The firmware works the other way round; the software inverts it in one place (see [protocol.md](protocol.md)). Speed 9 and 10 send the same wire value, so they run at the same speed on this firmware: wire speed 0 is invalid and makes effects glitch and stop, so the fastest valid value is used for both. Speed 0 is the slowest; its behaviour on its own is not yet tested (see [hardware.md](hardware.md)).
- **Direction.** 0 to 4. Only wave with 1 (left to right, which is the default for wave) is verified. Other effects default to 0. Other values are accepted but their meaning is unknown.
- **State.** The daemon stores the current state and re-applies it at start, after resume from suspend, and while retrying a missing keyboard (see [troubleshooting.md](troubleshooting.md)). The keyboard forgets its state at power off; the daemon restores it.

## Command line

```text
avell-ctl [--version] [--bus {system,session}] COMMAND ...
```

`--bus session` is for development against a daemon on the session bus (see [development.md](development.md)). `avell-ctl --help` and `avell-ctl COMMAND --help` list everything; there is no man page. The keyboard commands are below; fans and battery have their own sections.

| Command | What it does |
|---|---|
| `status` | Shows daemon version, keyboard connection and device path, power, mode, brightness, zones, the current effect, the software effect and the last error |
| `set RRGGBB [RRGGBB ...]` | Sets the zone colours: 4 colours (zone 1 to 4), or 1 colour for all zones. Switches to static mode |
| `zone ZONE RRGGBB` | Sets one zone (1 to 4) and switches to static mode |
| `brightness VALUE` | Sets brightness 0 to 50. Values outside the range are clamped, with a message on stderr |
| `on` | Turns the backlight on by re-applying the stored state |
| `off` | Turns the backlight off; the colours are kept |
| `effect NAME [options]` | Starts a firmware effect, or `static` to return to plain colours |
| `identify ZONE` | Flashes one zone white about three times, then restores the previous output |
| `profile save NAME` | Saves the whole current state under a name; an existing name is overwritten |
| `profile load NAME` | Loads and applies a profile |
| `profile delete NAME` | Deletes a profile |
| `profile list` | Lists profile names |
| `software-effect start NAME [--fps N] [-o KEY=VALUE ...]` | Starts a daemon driven effect |
| `software-effect stop` | Stops it and returns to the last static state |
| `software-effect list` | Lists software effect names |

Options of `effect`:

| Option | Meaning |
|---|---|
| `NAME` | One of `static`, `breathing`, `wave`, `rainbow`, `flashing`, `gradient` |
| `--speed N` | 0 to 10, higher is faster, default 5. Out of range values are clamped with a message |
| `--palette RRGGBB ...` | Up to 7 colours; if omitted, the firmware palette is used |
| `--direction N` | 0 to 4, see Keyboard concepts above. Clamped like speed |
| `--allow-unverified` | Allows `raindrop`, which does nothing on rev 0.02. Not listed in the help |

Examples:

```text
avell-ctl set ff0000 00ff00 0000ff ffffff
avell-ctl set 3366ff
avell-ctl zone 2 ff8800
avell-ctl brightness 30
avell-ctl effect wave --speed 8
avell-ctl effect breathing --palette ff0000 0000ff
avell-ctl effect static
avell-ctl off
avell-ctl profile save work
avell-ctl profile load work
avell-ctl software-effect start cpu-temp -o min_temp=45 -o max_temp=85
avell-ctl software-effect stop
avell-ctl identify 3
avell-ctl status
```

Errors from the daemon are printed as `avell-ctl: KIND: message` and the exit status is 1. Argument errors, such as a bad colour or zone, are rejected by the CLI before anything is sent.

## Effects

Firmware effects run on the keyboard itself: `breathing`, `wave`, `rainbow`, `flashing` and `gradient`. They use a palette of up to 7 colours, sent before the effect starts. Rainbow showed only four colour regions in the hardware test; see [hardware.md](hardware.md). `raindrop` is rejected unless `--allow-unverified` is given.

Software effects run in the daemon, which computes the 4 zone colours and writes them. They never run faster than their `fps` (1 to 20, default 10), identical frames are not re-sent, and they are paused while the backlight is off. Options are given with `-o KEY=VALUE`; a value with commas becomes a list; unknown options are rejected.

| Effect | Behaviour | Options |
|---|---|---|
| `cpu-temp` | The whole keyboard goes green, yellow, red between a minimum and a maximum CPU temperature. Blue if no sensor is found | `min_temp` (default 40, 0 to 120), `max_temp` (default 90, 1 to 130, must be above `min_temp`) |
| `battery` | The 4 zones are a charge bar, in steps of 25 percent. Red below 20, orange below 50, green otherwise. A charging battery makes the top lit zone pulse. Blue if there is no battery | none |
| `fade` | A slow colour cycle; each zone is a quarter of a period behind its neighbour | `period` seconds (default 30, 2 to 3600), `colors` (1 to 16 colours, default red, blue, green) |

Setting colours, setting a firmware effect or running `effect static` stops a running software effect.

## Profiles

A profile is a named snapshot of the whole state: power, brightness, zones, the firmware effect and the software effect. Profiles are stored as JSON files in `/var/lib/avell-control/profiles`. Names match `[A-Za-z0-9_.-]`, up to 64 characters, and cannot start with a dot.

## Fans

Fan control needs the `qc71_laptop` kernel module (package `avell-control-dkms`, see [install.md](install.md)). Without it, `avell-ctl fan status` says the driver is not loaded and changes are refused.

| Command | What it does |
|---|---|
| `fan status` | Driver and model, mode, full speed temperature, who drives the fans, the current target, each fan's speed and, in a manual mode, its duty (the firmware does not keep the duty current under automatic control), every temperature, and the last error |
| `fan auto` | Hands the fans to the firmware. This is the default. It also ends fan boost |
| `fan boost` | The firmware's own full speed mode (about 5500 rpm on the A62) |
| `fan fixed PERCENT` | Both fans at one speed, 25 to 100 |
| `fan preset NAME` | One of the preset curves: `quiet`, `balanced`, `performance` |
| `fan curve TEMP:PERCENT ...` | Your own curve of 2 to 8 points |
| `fan full-speed-temp CELSIUS` | The temperature (70 to 95, default 90) at or above which the fans run at 100 % in any manual mode |
| `fan presets` | Lists the preset names |

`fixed`, `preset` and `curve` take `--allow-unverified`. Manual fan control is verified on the A62 / G1555 MUV, where the flag is not needed; on other models these commands are refused without it (see [hardware.md](hardware.md)). The choice is stored, so you give it once.

How the modes work:

- **Curve.** Each point is a temperature (30 to 95 °C) and a speed (25 to 100 %). Temperatures must rise from point to point and speeds must not fall. Between points the speed is interpolated; below the first point it is the first speed, above the last point the last speed. The curve follows the hottest of the CPU and the two fan sensors, checked every 2 seconds. A rise counts once it has lasted 4 seconds (the lowest of the last three readings is used), so the one-second jumps of a single CPU core on short bursts of work do not make the fans surge; a fall counts at once.
- **Hysteresis.** When the temperature falls, the speed only drops once it is 4 °C below the point that raised it, so the fans do not hunt up and down around one temperature.
- **Safety.** The fans never run below 25 % in a manual mode, run at 100 % at the full speed temperature, and go back to the firmware on any error, before suspend and when the daemon stops. The full list is in [safety.md](safety.md).

| Preset | Points (°C:%) |
|---|---|
| `quiet` | 50:25, 65:35, 75:55, 85:80 |
| `balanced` | 45:25, 60:40, 70:60, 80:85 |
| `performance` | 40:35, 55:55, 65:75, 75:100 |

Examples:

```text
avell-ctl fan status
avell-ctl fan preset balanced --allow-unverified
avell-ctl fan curve 45:25 60:40 70:60 80:85 --allow-unverified
avell-ctl fan fixed 60 --allow-unverified
avell-ctl fan full-speed-temp 85
avell-ctl fan auto
```

Settings are stored in `/var/lib/avell-control/cooling.json` and re-applied at start and after resume.

The key beside the power button (called "Turbo Booster" in Avell's manual) switches the performance mode, not the fans: see below.

## Performance mode and the Windows key

These need the module from the `avell-control-dkms` package (its `performance_mode`, `fan_boost` and `super_key_lock` files).

| Command | What it does |
|---|---|
| `performance status` | The active mode, the stored one and the modes the firmware offers |
| `performance office` | Lower CPU power limits and the firmware's quieter fan table (35/35 W on the A62) |
| `performance gaming` | Higher CPU power limits (50/55 W on the A62) |
| `superkey lock` / `superkey unlock` | Disables or enables the Windows (super) key |
| `superkey status` | Whether the key is locked |

The key beside the power button toggles between the two modes in the firmware; the daemon notices within 5 seconds and keeps the new mode as the stored one. The firmware sets the power limits itself; the mode only chooses between its two settings. The mode holds in every fan mode: with a manual fan speed or curve, office mode still keeps the CPU at the office limits. Both settings are stored and re-applied at start and after resume, because the firmware starts in its own default mode (office on the A62). Until you choose one, the daemon leaves the firmware's mode alone.

Measured on the A62 under a full load on all threads: gaming held 55 W for the 55 second window at up to 84 °C, office about 40 W at 2.6 GHz.

## Battery

| Command | What it does |
|---|---|
| `battery status` | Charge, charging status, whether the driver offers a limit, the stored limit and the one in effect |
| `battery limit PERCENT` | Stops charging at 50 to 100 % |
| `battery unmanaged` | Stops managing the limit and leaves the firmware's current value alone |

Keeping the battery below full most of the time slows its wear; 80 % is a common choice for a laptop that stays plugged in. The limit is stored and re-applied at every start, because the firmware may forget it. Whether the driver offers it depends on the firmware (see [embedded-controller.md](embedded-controller.md)). The A62's firmware (BIOS N.1.02) has no charge limit at all: writing the register had no effect in a test (see [hardware.md](hardware.md)).

## The app

Start `avell-control-gui` from the application menu (Avell Control) or a terminal. A sidebar on the left switches between four pages; in a narrow window the sidebar and the page take turns, with a back button.

- **Overview.** Tiles for the CPU temperature, both fans and the battery, refreshed every 2 seconds. Temperatures are green, yellow from 65 °C and red from 85 °C. Below, one row per settings page with a summary; click it to open the page.
- **Keyboard.** A keyboard outline with four bands: click a band to select that zone, then use the colour button. The Flash button blinks the selected zone. Then the backlight switch and brightness, the keyboard effect and its speed, the software effect with Start and Stop, and the profiles.
- **Fans.** The driver and model, each fan's speed and duty, the performance mode (office or gaming) and the Windows key lock, every temperature, and the controls: the mode (automatic, full speed through fan boost, fixed speed, a preset curve, or a custom curve set with the CLI), the fixed speed, the full speed temperature, the current target and the last problem. On a model that is not verified (any but the A62 / G1555 MUV), the "Allow manual fan control" switch has to be on before a manual mode is accepted.
- **Battery.** The charge and status, and the charge limit: a switch and the percentage.

A banner shows when the daemon is not running (see [troubleshooting.md](troubleshooting.md)). The app has no controls for the keyboard effect palette or direction, or for editing a curve point by point; use the CLI for those.

## Related documentation

- [install.md](install.md): installing the package.
- [hardware.md](hardware.md): limits of the supported keyboard and test results.
- [safety.md](safety.md): ranges, clamping and permissions.
- [troubleshooting.md](troubleshooting.md): when a command fails.
- [dbus-interface.md](dbus-interface.md): the same operations as D-Bus methods.
- [protocol.md](protocol.md): how speed and effects map to frames.
- [embedded-controller.md](embedded-controller.md): what is behind the fan and battery settings.
