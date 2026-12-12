# D-Bus interface

This is the contract between the daemon (`avell-ctld`) and its clients (`avell-ctl`, `avell-control-gui`, anything else). It is independent of the implementation language: the daemon could be rewritten without touching the clients. A test checks that the XML below is identical to the one the daemon exports.

## Names

| Item | Value |
|---|---|
| Bus | system bus (`--bus session` exists for development and tests only) |
| Well-known name | `io.github.andremmfaria.AvellControl` |
| Object path | `/io/github/andremmfaria/AvellControl` |
| Interfaces | `io.github.andremmfaria.AvellControl.Keyboard1`, `io.github.andremmfaria.AvellControl.Cooling1` (fans), `io.github.andremmfaria.AvellControl.Battery1`, all on the one object path |
| Polkit actions | `io.github.andremmfaria.AvellControl.keyboard` for `Keyboard1`; `io.github.andremmfaria.AvellControl.hardware` for `Cooling1` and `Battery1` |

## Conventions

- Colours are strings of six hex digits, `rrggbb`, with an optional leading `#`. The daemon always returns them lower case without `#`.
- The keyboard has 4 zones. Zone numbers are 1 to 4, left to right.
- Brightness is 0 to 50. Speed is 0 to 10. Out of range values are rejected with `io.github.andremmfaria.AvellControl.Error.InvalidArgument`; they are never clamped silently on the bus (the CLI and GUI clamp before sending).
- Profile names match `[A-Za-z0-9_.-]{1,64}` and may not start with a dot.
- Read-only members (properties, `List*`, `GetState`, `GetCoolingState`, `GetBatteryState`) need no authorisation. Every method that changes the keyboard or its stored state is authorised with polkit action `io.github.andremmfaria.AvellControl.keyboard`, which is granted without a prompt to the active local session and denied otherwise. Every method that changes the fans or the charge limit is authorised with `io.github.andremmfaria.AvellControl.hardware`, which asks the active local session for an administrator password (kept for a few minutes) and is denied otherwise.
- In the `a{sv}` snapshots, whole numbers are sent as `u`, or as `i` when negative, so read them as plain integers whatever the type. A number that cannot be read is `-1`.

## Interface XML

```xml
<node>
  <interface name="io.github.andremmfaria.AvellControl.Keyboard1">
    <method name="SetZones">
      <arg type="as" name="colors" direction="in"/>
    </method>
    <method name="SetZone">
      <arg type="u" name="zone" direction="in"/>
      <arg type="s" name="color" direction="in"/>
    </method>
    <method name="SetBrightness">
      <arg type="u" name="brightness" direction="in"/>
    </method>
    <method name="SetPower">
      <arg type="b" name="on" direction="in"/>
    </method>
    <method name="SetEffect">
      <arg type="s" name="name" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
    </method>
    <method name="IdentifyZone">
      <arg type="u" name="zone" direction="in"/>
    </method>
    <method name="StartSoftwareEffect">
      <arg type="s" name="name" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
    </method>
    <method name="StopSoftwareEffect"/>
    <method name="ListEffects">
      <arg type="as" name="firmware" direction="out"/>
      <arg type="as" name="software" direction="out"/>
    </method>
    <method name="SaveProfile">
      <arg type="s" name="name" direction="in"/>
    </method>
    <method name="LoadProfile">
      <arg type="s" name="name" direction="in"/>
    </method>
    <method name="DeleteProfile">
      <arg type="s" name="name" direction="in"/>
    </method>
    <method name="ListProfiles">
      <arg type="as" name="names" direction="out"/>
    </method>
    <method name="GetState">
      <arg type="a{sv}" name="state" direction="out"/>
    </method>
    <property name="Version" type="s" access="read"/>
    <property name="DeviceConnected" type="b" access="read"/>
    <property name="Power" type="b" access="read"/>
    <property name="Brightness" type="u" access="read"/>
    <property name="Zones" type="as" access="read"/>
    <property name="Mode" type="s" access="read"/>
    <property name="SoftwareEffect" type="s" access="read"/>
    <signal name="StateChanged"/>
  </interface>
  <interface name="io.github.andremmfaria.AvellControl.Cooling1">
    <method name="SetFanAuto"/>
    <method name="SetFanBoost"/>
    <method name="SetFanFixed">
      <arg type="u" name="percent" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
    </method>
    <method name="SetFanCurve">
      <arg type="a(uu)" name="points" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
    </method>
    <method name="SetFanPreset">
      <arg type="s" name="name" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
    </method>
    <method name="SetFullSpeedTemperature">
      <arg type="u" name="celsius" direction="in"/>
    </method>
    <method name="ListFanPresets">
      <arg type="as" name="names" direction="out"/>
    </method>
    <method name="GetCoolingState">
      <arg type="a{sv}" name="state" direction="out"/>
    </method>
    <method name="SetPerformanceMode">
      <arg type="s" name="mode" direction="in"/>
    </method>
    <method name="SetSuperKeyLock">
      <arg type="b" name="locked" direction="in"/>
    </method>
    <signal name="Changed"/>
  </interface>
  <interface name="io.github.andremmfaria.AvellControl.Battery1">
    <method name="SetChargeLimit">
      <arg type="u" name="percent" direction="in"/>
    </method>
    <method name="GetBatteryState">
      <arg type="a{sv}" name="state" direction="out"/>
    </method>
    <signal name="Changed"/>
  </interface>
</node>
```

## Keyboard1 methods

| Method | Behaviour |
|---|---|
| `SetZones(as colors)` | Exactly 4 colours, zone 1 to 4. Switches to static (direct) mode, stops any software effect. |
| `SetZone(u zone, s color)` | Changes one zone and switches to static mode, stops any software effect. |
| `SetBrightness(u)` | 0 to 50. Applies to static mode, firmware effects and software effects. |
| `SetPower(b)` | `false` sends the off frame and keeps the colour state; `true` re-applies the stored state. A running software effect is paused while off. |
| `SetEffect(s name, a{sv} options)` | Starts a firmware effect: `breathing`, `wave`, `rainbow`, `flashing`, `gradient`. Option keys: `speed` (u, 0 to 10, default 5, higher is faster; the inversion the firmware needs is done inside the daemon), `palette` (as, up to 7 colours, default is the firmware palette), `direction` (u, 0 to 4; the default is 1 for `wave`, which moves left to right and is verified, and 0 for the others; other values are unverified), `allow_unverified` (b, default false). `raindrop` did nothing on ITE 8291 rev 0.02 in the hardware test, so it is not listed by `ListEffects` and is rejected with `InvalidArgument` (message says it is unsupported) unless `allow_unverified` is true; with the flag the frame is sent as is, with no promise it does anything. Use `static` as the name to go back to static colours. Stops any software effect. |
| `IdentifyZone(u zone)` | Flashes the given zone about three times in white, then restores the previous output. |
| `StartSoftwareEffect(s name, a{sv} options)` | Starts a daemon driven effect: `cpu-temp`, `battery`, `fade`. Common option `fps` (u, 1 to 20, default 10). Others are per effect and documented in the CLI help. |
| `StopSoftwareEffect()` | Stops the software effect and returns to the last static state. |
| `ListEffects()` | Returns the firmware and software effect names. |
| `SaveProfile(s)` / `LoadProfile(s)` / `DeleteProfile(s)` / `ListProfiles()` | Named snapshots of the whole state (power, brightness, zones, effect, software effect) stored under `/var/lib/avell-control/profiles`. Saving an existing name overwrites it. Loading applies it at once. |
| `GetState()` | Returns the same data as the properties plus `effect` options, `software_options`, `device_path` and `last_error`, as `a{sv}`. |

## Keyboard1 properties and signals

All properties are read only. `Mode` is `static`, `off` or a firmware effect name. `SoftwareEffect` is the empty string when none runs. `StateChanged` is emitted after any change; clients should then re-read the properties or call `GetState`. `org.freedesktop.DBus.Properties.PropertiesChanged` is emitted as well.

## Cooling1 methods

Fan control needs the `qc71_laptop` kernel module (see [embedded-controller.md](embedded-controller.md)). Settings are validated and stored even when the module is missing; they apply when it appears. Hardware problems never fail a call: they show up in `GetCoolingState` as `last_error`, and the fans go back to the firmware.

| Method | Behaviour |
|---|---|
| `SetFanAuto()` | The firmware drives the fans. The default. Also ends fan boost, whether `SetFanBoost` or the fan boost key started it. |
| `SetFanBoost()` | The firmware's own full speed state, the same one the fan boost key toggles. Needs the module's `fan_boost` file (`fan_boost_available`); otherwise `InvalidArgument`. In `auto` mode the daemon leaves the key's choice alone. |
| `SetFanFixed(u percent, a{sv} options)` | Both fans at `percent`, 25 to 100. |
| `SetFanCurve(a(uu) points, a{sv} options)` | A curve of 2 to 8 (temperature, percent) points: temperatures 30 to 95 and strictly rising, percents 25 to 100 and never falling. It follows the hottest sensor, smoothed so a rise counts once it has lasted 4 seconds, with 4 °C of hysteresis on the way down. |
| `SetFanPreset(s name, a{sv} options)` | One of the names from `ListFanPresets`, applied as a curve. |
| `SetFullSpeedTemperature(u celsius)` | 70 to 95. At or above it on any sensor, manual modes run at 100 %. |
| `ListFanPresets()` | The preset names: `quiet`, `balanced`, `performance`. |
| `SetPerformanceMode(s mode)` | `office` or `gaming`: the EC sets the CPU power limits and its fan table from it (35/35 W and 50/55 W on the A62). Stored and re-applied at every start and after resume. Needs the module's `performance_mode` file; otherwise `InvalidArgument`. |
| `SetSuperKeyLock(b locked)` | Locks or unlocks the Windows (super) key. Stored and re-applied like the performance mode. Needs the module's `super_key_lock` file. |
| `GetCoolingState()` | `a{sv}` with `driver` (s, empty when no module), `model` (s), `control_available` (b), `verified` (b, the model is in the verified list), `mode` (s: `auto`, `boost`, `fixed`, `curve`), `fixed_percent` (integer), `curve` (av of two numbers each), `full_speed_temp` (integer), `allow_unverified` (b), `manual_active` (b), `pwm_enable` (integer: 0 full, 1 manual, 2 automatic), `target_percent` (integer, -1 in automatic mode), `forced_full` (b), `fan_rpm` and `fan_percent` (av of integers, -1 when unknown; `fan_percent` is all -1 while `pwm_enable` is 2, because the EC does not keep the duty current then), `temperatures` (a{sv} of doubles, `cpu` plus the EC sensors), `last_error` (s), `fan_boost_available` (b), `fan_boost` (integer: 1 on, 0 off, -1 unknown), `performance_modes` (as, empty when not offered), `performance_mode` (s, the active one, empty when unknown), `configured_performance_mode` (s, empty when unmanaged), `super_key_lock_available` (b), `super_key_lock` (integer: 1 locked, 0 unlocked, -1 unknown), `platform_error` (s, why a stored performance mode or super key lock could not be applied). |

The only option key is `allow_unverified` (b, default false). On a model that is not verified, `SetFanFixed`, `SetFanCurve` and `SetFanPreset` are rejected with `InvalidArgument` unless it is true; the value is stored with the settings.

## Battery1 methods

| Method | Behaviour |
|---|---|
| `SetChargeLimit(u percent)` | Stop charging at 50 to 100 %. `0` stops managing the limit and leaves the firmware's value alone. Stored and re-applied at every start. |
| `GetBatteryState()` | `a{sv}` with `present` (b), `limit_available` (b), `configured_limit` (integer, 0 when unmanaged), `current_limit` (integer, 0 when unknown), `capacity` (integer), `status` (s, as the kernel reports it) and `last_error` (s). |

## Cooling1 and Battery1 signals

Both interfaces emit `Changed` (no arguments) after a setting changes, when the fans go back to the firmware because of an error, and when the target fan speed changes. It is not emitted for every new temperature or fan speed reading: clients that show live readings call `GetCoolingState` and `GetBatteryState` on a timer (the app does every 2 seconds).

## Errors

| Error name | Meaning |
|---|---|
| `io.github.andremmfaria.AvellControl.Error.InvalidArgument` | Bad colour, zone, range, name, curve or option, or a manual fan mode on an unverified model without `allow_unverified`. |
| `io.github.andremmfaria.AvellControl.Error.NotAuthorized` | Polkit denied the caller. |
| `io.github.andremmfaria.AvellControl.Error.DeviceUnavailable` | The keyboard was not found or the write failed. The state is still stored and will be applied when the device returns. |
| `io.github.andremmfaria.AvellControl.Error.NotFound` | Unknown profile. |

## Daemon behaviour that clients can rely on

- Writes to the keyboard are serialised; clients never see interleaved frames.
- State is stored in `/var/lib/avell-control/state.json` and re-applied when the daemon starts, after resume from suspend (logind `PrepareForSleep(false)`), and retried every 5 seconds while the keyboard is missing or a write failed.
- Software effects never run faster than their `fps`, and identical frames are not re-sent.
- Fan settings are stored in `/var/lib/avell-control/cooling.json`. A manual mode is applied at start and after resume; before suspend and when the daemon stops, the fans go back to the firmware. The safety rules are in [safety.md](safety.md).

## Related documentation

- [usage.md](usage.md): the CLI and GUI, which are clients of this interface.
- [protocol.md](protocol.md): the frames the daemon sends for these calls.
- [safety.md](safety.md): the polkit actions, the fan safety rules and the permissions model.
- [embedded-controller.md](embedded-controller.md): where the fan and battery values come from.
- [development.md](development.md): the repository layout and tests, including the check of the XML above.
- [hardware.md](hardware.md): which effects and options are verified.
