"""Fans and battery charge limit, through the sysfs files of the qc71_laptop kernel module.

No D-Bus or GLib here, so this runs in the portable test job. Two layers:

- SysfsHardware finds the driver by its hwmon names and reads and writes the files. The sysfs
  root is a parameter, so the tests use a fake tree.
- CoolingController holds the stored settings (cooling.json) and runs the fan curve on a timer.

Safety rules, also listed in docs/safety.md:

- Any failure (no temperature, a write that fails, the driver vanishing) hands the fans back to
  the firmware's automatic control.
- A fan speed below MIN_PERCENT is never written. Fans are never stopped by this software.
- At or above the full speed temperature the fans run at 100 %, whatever the mode says.
- When the firmware takes control back (pwm1_enable is no longer 1), manual mode is re-applied.
- Manual fan modes are refused on models not in VERIFIED_FAN_MODELS unless the caller passes
  allow_unverified, the same way the keyboard treats raindrop.

Platform settings, applied at start, after resume and whenever the module appears again:

- Performance mode ("office" or "gaming"), where the module offers performance_mode. The EC
  sets the CPU power limits and its own fan table from it (35/35 W and 50/55 W on the A62).
  The key beside the power button toggles it in the EC; the daemon adopts that as the stored
  choice, so a resume does not undo it.
- Fan boost is the EC's own full speed state, the "boost" fan mode. In "auto" the daemon leaves
  it alone if something else turned it on.
- Super key lock (the Windows key), where the module offers super_key_lock.
"""

from __future__ import annotations

import contextlib
import json
import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any, Protocol

from .state import InvalidArgument, check_range, write_json_atomic

log = logging.getLogger(__name__)

QC71_FAN_HWMON = "qc71_laptop.hwmon.fan"
QC71_PWM_HWMON = "qc71_laptop.hwmon.pwm"
UNIWILL_HWMON = "uniwill"
CPU_HWMON_NAMES = ("coretemp", "k10temp", "zenpower")
FAN_COUNT = 2

# hwmon pwm1_enable values as qc71_laptop implements them.
PWM_ENABLE_FULL = 0
PWM_ENABLE_MANUAL = 1
PWM_ENABLE_AUTO = 2
PWM_MAX = 255

MODES = ("auto", "boost", "fixed", "curve")
PERFORMANCE_MODES = ("office", "gaming")
# TUXEDO's driver refuses fan-on speeds under 25 %: lower values stall or fail to spin up.
MIN_PERCENT = 25
MAX_PERCENT = 100
CURVE_TEMP_MIN = 30
CURVE_TEMP_MAX = 95
CURVE_MIN_POINTS = 2
CURVE_MAX_POINTS = 8
FULL_SPEED_TEMP_MIN = 70
FULL_SPEED_TEMP_MAX = 95
DEFAULT_FULL_SPEED_TEMP = 90
DEFAULT_FIXED_PERCENT = 50
HYSTERESIS_C = 4
CHARGE_LIMIT_MIN = 50
CHARGE_LIMIT_MAX = 100

TICK_SECONDS = 2.0
RETRY_SECONDS = 10.0
# The performance key beside the power button switches the EC's mode with no event, so the daemon
# looks every PLATFORM_POLL_SECONDS and takes a change as the user's new choice.
PLATFORM_POLL_SECONDS = 5.0
# Single CPU cores jump 20 C or more for about a second on short bursts of work (measured on the
# A62: 47 C to 62 C and back). The fan policy uses the lowest of the last SMOOTH_SAMPLES readings,
# so a rise counts only once it has lasted (SMOOTH_SAMPLES - 1) * TICK_SECONDS = 4 s, and a fall
# counts at once. The full speed temperature is held back by the same 4 s at most.
SMOOTH_SAMPLES = 3

PRESETS: dict[str, list[tuple[int, int]]] = {
    "quiet": [(50, 25), (65, 35), (75, 55), (85, 80)],
    "balanced": [(45, 25), (60, 40), (70, 60), (80, 85)],
    "performance": [(40, 35), (55, 55), (65, 75), (75, 100)],
}
DEFAULT_CURVE = PRESETS["balanced"]

# DMI product names on which manual fan control passed the hardware test (results and date in
# docs/hardware.md).
VERIFIED_FAN_MODELS: tuple[str, ...] = ("Avell G1555 MUV / A62 MUV",)


class HardwareError(OSError):
    """The driver is missing or a sysfs read or write failed."""


# --- validation ---------------------------------------------------------------------------
def norm_percent(label: str, value: int) -> int:
    return check_range(label, value, MIN_PERCENT, MAX_PERCENT)


def norm_curve(points: Any) -> list[tuple[int, int]]:
    """Validate a fan curve: 2 to 8 (temperature C, percent) points, rising in both."""
    if not isinstance(points, (list, tuple)) or not (
        CURVE_MIN_POINTS <= len(points) <= CURVE_MAX_POINTS
    ):
        raise InvalidArgument(f"a fan curve needs {CURVE_MIN_POINTS} to {CURVE_MAX_POINTS} points")
    result: list[tuple[int, int]] = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise InvalidArgument("each curve point is a (temperature, percent) pair")
        temp = check_range("curve temperature", point[0], CURVE_TEMP_MIN, CURVE_TEMP_MAX)
        percent = norm_percent("curve percent", point[1])
        if result and temp <= result[-1][0]:
            raise InvalidArgument("curve temperatures must strictly increase")
        if result and percent < result[-1][1]:
            raise InvalidArgument("curve percentages must not decrease")
        result.append((temp, percent))
    return result


def parse_curve_text(text: str) -> list[tuple[int, int]]:
    """'45:25,60:40,70:60' or a preset name to a validated curve."""
    if text in PRESETS:
        return list(PRESETS[text])
    points: list[tuple[int, int]] = []
    for item in text.replace(" ", ",").split(","):
        if not item:
            continue
        temp, sep, percent = item.partition(":")
        if not sep:
            raise InvalidArgument(f"curve point {item!r} must look like TEMP:PERCENT")
        try:
            points.append((int(temp), int(percent)))
        except ValueError:
            raise InvalidArgument(f"curve point {item!r} must be two whole numbers") from None
    return norm_curve(points)


def norm_performance_mode(value: Any) -> str:
    if value not in PERFORMANCE_MODES:
        raise InvalidArgument(
            f"unknown performance mode {value!r}; use one of {', '.join(PERFORMANCE_MODES)}"
        )
    return str(value)


def curve_percent(points: list[tuple[int, int]], temp: float) -> int:
    """Fan percent at `temp` by linear interpolation; flat outside the points."""
    if temp <= points[0][0]:
        return points[0][1]
    for (t0, p0), (t1, p1) in pairwise(points):
        if temp <= t1:
            return round(p0 + (p1 - p0) * (temp - t0) / (t1 - t0))
    return points[-1][1]


def percent_to_pwm(percent: int) -> int:
    return round(percent * PWM_MAX / 100)


def pwm_to_percent(pwm: int) -> int:
    return round(pwm * 100 / PWM_MAX)


# --- settings ---------------------------------------------------------------------------
@dataclass
class CoolingConfig:
    mode: str = "auto"
    fixed_percent: int = DEFAULT_FIXED_PERCENT
    curve: list[tuple[int, int]] = field(default_factory=lambda: list(DEFAULT_CURVE))
    full_speed_temp: int = DEFAULT_FULL_SPEED_TEMP
    allow_unverified: bool = False
    charge_limit: int | None = None
    performance_mode: str | None = None  # None: leave the firmware's mode as it is
    super_key_lock: bool | None = None  # None: leave the firmware's setting as it is

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "fixed_percent": self.fixed_percent,
            "curve": [list(p) for p in self.curve],
            "full_speed_temp": self.full_speed_temp,
            "allow_unverified": self.allow_unverified,
            "charge_limit": self.charge_limit,
            "performance_mode": self.performance_mode,
            "super_key_lock": self.super_key_lock,
        }

    @classmethod
    def from_dict(cls, data: Any) -> CoolingConfig:
        if not isinstance(data, dict):
            raise InvalidArgument("cooling settings must be an object")
        mode = data.get("mode", "auto")
        if mode not in MODES:
            raise InvalidArgument(f"unknown fan mode {mode!r}")
        allow = data.get("allow_unverified", False)
        if not isinstance(allow, bool):
            raise InvalidArgument("allow_unverified must be a boolean")
        limit = data.get("charge_limit")
        if limit is not None:
            limit = check_range("charge limit", limit, CHARGE_LIMIT_MIN, CHARGE_LIMIT_MAX)
        performance = data.get("performance_mode")
        if performance is not None:
            performance = norm_performance_mode(performance)
        super_key = data.get("super_key_lock")
        if super_key is not None and not isinstance(super_key, bool):
            raise InvalidArgument("super_key_lock must be a boolean")
        return cls(
            mode=mode,
            fixed_percent=norm_percent(
                "fixed percent", data.get("fixed_percent", DEFAULT_FIXED_PERCENT)
            ),
            curve=norm_curve(data.get("curve", DEFAULT_CURVE)),
            full_speed_temp=check_range(
                "full speed temperature",
                data.get("full_speed_temp", DEFAULT_FULL_SPEED_TEMP),
                FULL_SPEED_TEMP_MIN,
                FULL_SPEED_TEMP_MAX,
            ),
            allow_unverified=allow,
            charge_limit=limit,
            performance_mode=performance,
            super_key_lock=super_key,
        )


class CoolingStore:
    """cooling.json next to the keyboard's state.json."""

    def __init__(self, directory: Path) -> None:
        self.path = Path(directory) / "cooling.json"

    def load(self) -> CoolingConfig:
        """Stored settings, or defaults (automatic fans) when missing or corrupt."""
        try:
            with open(self.path) as handle:
                return CoolingConfig.from_dict(json.load(handle))
        except FileNotFoundError:
            return CoolingConfig()
        except (OSError, ValueError) as exc:
            log.warning("ignoring unreadable %s: %s", self.path, exc)
            with contextlib.suppress(OSError):
                self.path.replace(self.path.with_suffix(".bad"))
            return CoolingConfig()

    def save(self, config: CoolingConfig) -> None:
        write_json_atomic(self.path, config.to_dict())


# --- hardware ---------------------------------------------------------------------------
@dataclass
class Discovered:
    driver: str = ""  # "qc71_laptop", "uniwill" or "" when neither is loaded
    fan_hwmon: Path | None = None
    pwm_hwmon: Path | None = None
    platform: Path | None = None
    battery: Path | None = None
    cpu_hwmon: Path | None = None
    model: str = ""

    @property
    def can_control_fans(self) -> bool:
        return self.pwm_hwmon is not None

    def _platform_file(self, name: str) -> Path | None:
        if self.platform is None:
            return None
        path = self.platform / name
        return path if path.exists() else None

    @property
    def performance_mode_file(self) -> Path | None:
        return self._platform_file("performance_mode")

    @property
    def fan_boost_file(self) -> Path | None:
        return self._platform_file("fan_boost")

    @property
    def super_key_lock_file(self) -> Path | None:
        return self._platform_file("super_key_lock")

    @property
    def charge_limit_file(self) -> Path | None:
        if self.battery is None:
            return None
        path = self.battery / "charge_control_end_threshold"
        return path if path.exists() else None


def _read_text(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError as exc:
        raise HardwareError(f"cannot read {path}: {exc.strerror or exc}") from exc


def _read_int(path: Path) -> int:
    text = _read_text(path)
    try:
        return int(text)
    except ValueError as exc:
        raise HardwareError(f"{path} holds {text!r}, not a number") from exc


def _write(path: Path, value: int) -> None:
    _write_text(path, str(value))


def _write_text(path: Path, value: str) -> None:
    try:
        path.write_text(f"{value}\n")
    except PermissionError as exc:
        raise HardwareError(
            f"no permission to write {path}: the avell-control udev rule or the daemon's "
            "ExecStartPre did not grant it (see docs/troubleshooting.md)"
        ) from exc
    except OSError as exc:
        raise HardwareError(f"cannot write {path}: {exc.strerror or exc}") from exc


class Hardware(Protocol):
    def discover(self) -> Discovered: ...
    def fan_rpms(self, found: Discovered) -> list[int | None]: ...
    def temperatures(self, found: Discovered) -> dict[str, float]: ...
    def pwm_enable(self, found: Discovered) -> int | None: ...
    def fan_percents(self, found: Discovered) -> list[int | None]: ...
    def set_manual(self, found: Discovered, percents: list[int]) -> None: ...
    def set_auto(self, found: Discovered) -> None: ...
    def charge_limit(self, found: Discovered) -> int | None: ...
    def set_charge_limit(self, found: Discovered, value: int) -> None: ...
    def battery_status(self, found: Discovered) -> tuple[int | None, str]: ...
    def performance_mode(self, found: Discovered) -> str | None: ...
    def set_performance_mode(self, found: Discovered, mode: str) -> None: ...
    def fan_boost(self, found: Discovered) -> bool | None: ...
    def set_fan_boost(self, found: Discovered, on: bool) -> None: ...
    def super_key_lock(self, found: Discovered) -> bool | None: ...
    def set_super_key_lock(self, found: Discovered, locked: bool) -> None: ...


class SysfsHardware:
    def __init__(self, root: Path = Path("/sys")) -> None:
        self.root = Path(root)

    def discover(self) -> Discovered:
        found = Discovered()
        hwmon_root = self.root / "class" / "hwmon"
        with contextlib.suppress(OSError):
            for chip in sorted(hwmon_root.glob("hwmon*")):
                try:
                    name = (chip / "name").read_text().strip()
                except OSError:
                    continue
                if name == QC71_FAN_HWMON:
                    found.driver, found.fan_hwmon = "qc71_laptop", chip
                elif name == QC71_PWM_HWMON:
                    found.driver, found.pwm_hwmon = "qc71_laptop", chip
                elif name == UNIWILL_HWMON and not found.driver:
                    found.driver, found.fan_hwmon = "uniwill", chip
                elif name in CPU_HWMON_NAMES and found.cpu_hwmon is None:
                    found.cpu_hwmon = chip
        if found.driver == "qc71_laptop":
            platform = self.root / "devices" / "platform" / "qc71_laptop"
            found.platform = platform if platform.is_dir() else None
        with contextlib.suppress(OSError):
            for supply in sorted((self.root / "class" / "power_supply").glob("BAT*")):
                found.battery = supply
                break
        with contextlib.suppress(OSError):
            found.model = (self.root / "class" / "dmi" / "id" / "product_name").read_text().strip()
        return found

    def fan_rpms(self, found: Discovered) -> list[int | None]:
        rpms: list[int | None] = []
        for index in range(1, FAN_COUNT + 1):
            path = found.fan_hwmon / f"fan{index}_input" if found.fan_hwmon else None
            try:
                rpms.append(_read_int(path) if path and path.exists() else None)
            except HardwareError:
                rpms.append(None)
        return rpms

    def temperatures(self, found: Discovered) -> dict[str, float]:
        """Celsius by label: 'cpu' (hottest coretemp sensor) and the EC's fan temperatures."""
        temps: dict[str, float] = {}
        if found.cpu_hwmon is not None:
            values = []
            for node in found.cpu_hwmon.glob("temp*_input"):
                with contextlib.suppress(HardwareError):
                    values.append(_read_int(node) / 1000.0)
            if values:
                temps["cpu"] = max(values)
        if found.fan_hwmon is not None:
            for node in sorted(found.fan_hwmon.glob("temp*_input")):
                label_file = node.with_name(node.name.replace("_input", "_label"))
                try:
                    label = _read_text(label_file) if label_file.exists() else node.stem
                    temps[label] = _read_int(node) / 1000.0
                except HardwareError:
                    continue
        return temps

    def pwm_enable(self, found: Discovered) -> int | None:
        if found.pwm_hwmon is None:
            return None
        return _read_int(found.pwm_hwmon / "pwm1_enable")

    def fan_percents(self, found: Discovered) -> list[int | None]:
        out: list[int | None] = []
        for index in range(1, FAN_COUNT + 1):
            hwmon = found.pwm_hwmon or found.fan_hwmon
            path = hwmon / f"pwm{index}" if hwmon else None
            try:
                out.append(pwm_to_percent(_read_int(path)) if path and path.exists() else None)
            except HardwareError:
                out.append(None)
        return out

    def set_manual(self, found: Discovered, percents: list[int]) -> None:
        if found.pwm_hwmon is None:
            raise HardwareError("the loaded driver offers no fan control (no pwm files)")
        # qc71_laptop: the EC follows pwm1/pwm2 only while its manual control bit is set.
        if found.platform is not None and (found.platform / "manual_control").exists():
            _write(found.platform / "manual_control", 1)
        _write(found.pwm_hwmon / "pwm1_enable", PWM_ENABLE_MANUAL)
        for index, percent in enumerate(percents, start=1):
            _write(found.pwm_hwmon / f"pwm{index}", percent_to_pwm(percent))

    def set_auto(self, found: Discovered) -> None:
        """Hand the fans back to the firmware. Tries every step even if one fails."""
        errors: list[str] = []
        if found.pwm_hwmon is not None:
            try:
                _write(found.pwm_hwmon / "pwm1_enable", PWM_ENABLE_AUTO)
            except HardwareError as exc:
                errors.append(str(exc))
        if found.platform is not None and (found.platform / "manual_control").exists():
            try:
                _write(found.platform / "manual_control", 0)
            except HardwareError as exc:
                errors.append(str(exc))
        if errors:
            raise HardwareError("; ".join(errors))

    def charge_limit(self, found: Discovered) -> int | None:
        path = found.charge_limit_file
        if path is None:
            return None
        value = _read_int(path)
        # qc71_laptop stores 100 % as 0 in the EC; report it as 100.
        return 100 if value == 0 else value

    def set_charge_limit(self, found: Discovered, value: int) -> None:
        path = found.charge_limit_file
        if path is None:
            raise HardwareError("the loaded driver offers no battery charge limit on this model")
        _write(path, value)

    def performance_mode(self, found: Discovered) -> str | None:
        path = found.performance_mode_file
        return None if path is None else _read_text(path)

    def set_performance_mode(self, found: Discovered, mode: str) -> None:
        path = found.performance_mode_file
        if path is None:
            raise HardwareError("the loaded driver offers no performance mode on this model")
        _write_text(path, mode)

    def fan_boost(self, found: Discovered) -> bool | None:
        path = found.fan_boost_file
        return None if path is None else _read_int(path) != 0

    def set_fan_boost(self, found: Discovered, on: bool) -> None:
        path = found.fan_boost_file
        if path is None:
            raise HardwareError("the loaded driver offers no fan boost on this model")
        _write(path, int(on))

    def super_key_lock(self, found: Discovered) -> bool | None:
        path = found.super_key_lock_file
        return None if path is None else _read_int(path) != 0

    def set_super_key_lock(self, found: Discovered, locked: bool) -> None:
        path = found.super_key_lock_file
        if path is None:
            raise HardwareError("the loaded driver offers no super key lock on this model")
        _write(path, int(locked))

    def battery_status(self, found: Discovered) -> tuple[int | None, str]:
        if found.battery is None:
            return (None, "")
        try:
            capacity = _read_int(found.battery / "capacity")
        except HardwareError:
            capacity = None
        try:
            status = _read_text(found.battery / "status")
        except HardwareError:
            status = ""
        return (capacity, status)


# --- policy ---------------------------------------------------------------------------
class Scheduler(Protocol):
    def call_later(self, seconds: float, fn: Callable[[], None]) -> object: ...
    def cancel(self, handle: object) -> None: ...


class CoolingController:
    def __init__(
        self,
        store: CoolingStore,
        scheduler: Scheduler,
        hardware: Hardware | None = None,
    ) -> None:
        self.store = store
        self._scheduler = scheduler
        self.hardware: Hardware = hardware or SysfsHardware()
        self.config = store.load()
        self.found = Discovered()
        self.listeners: list[Callable[[], None]] = []
        self.fan_error = ""
        self.battery_error = ""
        self.platform_error = ""
        self.manual_active = False
        self.target_percent: int | None = None
        self.forced_full = False
        self.hottest: float | None = None
        self._tick_handle: object | None = None
        self._retry_handle: object | None = None
        self._platform_handle: object | None = None
        self._seen_performance_mode: str | None = None
        self._recent: deque[float] = deque(maxlen=SMOOTH_SAMPLES)
        self._suspended = False
        self._last_logged: dict[str, str] = {}

    # --- lifecycle ------------------------------------------------------------------
    def startup(self) -> None:
        self._discover(announce=True)
        self.apply()

    def _discover(self, *, announce: bool = False) -> None:
        """Look for the driver again; log it when it is new, or always with announce."""
        previous = self.found.driver
        self.found = self.hardware.discover()
        if self.found.driver and (announce or self.found.driver != previous):
            log.info(
                "fan driver %s (fan control %s, charge limit %s, performance mode %s, "
                "fan boost %s)",
                self.found.driver,
                "available" if self.found.can_control_fans else "not offered",
                "available" if self.found.charge_limit_file else "not offered",
                "available" if self.found.performance_mode_file else "not offered",
                "available" if self.found.fan_boost_file else "not offered",
            )

    def shutdown(self) -> None:
        self._cancel_timers()
        self._release_fans()

    def suspend(self) -> None:
        """Before sleep: give the fans back to the firmware."""
        self._suspended = True
        self._cancel_timers()
        self._release_fans()

    def resume(self) -> None:
        self._suspended = False
        self.startup()

    def _cancel_timers(self) -> None:
        # The readings are only consecutive while the tick runs; start the window afresh.
        self._recent.clear()
        for name in ("_tick_handle", "_retry_handle", "_platform_handle"):
            handle = getattr(self, name)
            if handle is not None:
                self._scheduler.cancel(handle)
                setattr(self, name, None)

    def _notify(self) -> None:
        for listener in list(self.listeners):
            listener()

    # --- applying ---------------------------------------------------------------------
    def model_verified(self) -> bool:
        return self.found.model in VERIFIED_FAN_MODELS

    def apply(self) -> None:
        """Bring the hardware in line with the stored settings. Never raises."""
        if self._suspended:
            return
        self._cancel_timers()
        self._apply_charge_limit()
        self._apply_platform()
        self._apply_fans()
        self._schedule_platform_poll()
        if not self.found.driver:
            # The module may load after the daemon starts, even in auto mode, where the status
            # still has to show it: at boot udev loads it when the WMI device appears, with no
            # ordering against this service; later a DKMS build or a manual modprobe loads it.
            self._schedule_retry()
        self._notify()

    def _log_once(self, channel: str, message: str) -> None:
        """Log a warning once per distinct message, so a retry loop does not flood the log."""
        if self._last_logged.get(channel) != message:
            log.warning("%s", message)
            self._last_logged[channel] = message

    def _apply_charge_limit(self) -> None:
        self.battery_error = ""
        if self.config.charge_limit is None:
            return
        try:
            if self.hardware.charge_limit(self.found) != self.config.charge_limit:
                self.hardware.set_charge_limit(self.found, self.config.charge_limit)
            self._last_logged.pop("battery", None)
        except HardwareError as exc:
            self.battery_error = str(exc)
            self._log_once("battery", f"charge limit not applied: {exc}")

    def _apply_platform(self) -> None:
        """Performance mode and super key lock, when set and offered by the driver."""
        self.platform_error = ""
        if not self.found.driver:
            return
        errors = []
        mode = self.config.performance_mode
        if mode is not None:
            try:
                if self.hardware.performance_mode(self.found) != mode:
                    self.hardware.set_performance_mode(self.found, mode)
            except HardwareError as exc:
                errors.append(f"performance mode not applied: {exc}")
        locked = self.config.super_key_lock
        if locked is not None:
            try:
                if self.hardware.super_key_lock(self.found) != locked:
                    self.hardware.set_super_key_lock(self.found, locked)
            except HardwareError as exc:
                errors.append(f"super key lock not applied: {exc}")
        if errors:
            self.platform_error = "; ".join(errors)
            self._log_once("platform", self.platform_error)
        else:
            self._last_logged.pop("platform", None)

    def _apply_fans(self) -> None:
        self.fan_error = ""
        self.target_percent = None
        self.forced_full = False
        if self.config.mode == "auto":
            self._release_fans()
            return
        if self.config.mode == "boost":
            self._release_fans()
            if not self.found.driver:
                self.fan_error = "the qc71_laptop kernel module is not loaded"
                return
            try:
                if not self.hardware.fan_boost(self.found):
                    self.hardware.set_fan_boost(self.found, True)
                self._last_logged.pop("fans", None)
            except HardwareError as exc:
                self.fan_error = str(exc)
                self._log_once("fans", f"fan boost not applied: {exc}")
            return
        if not self.found.driver:
            self.fan_error = "the qc71_laptop kernel module is not loaded"
        elif not self.found.can_control_fans:
            self.fan_error = f"the {self.found.driver} driver offers no fan control on this model"
        elif not (self.model_verified() or self.config.allow_unverified):
            self.fan_error = "manual fan control is not verified on this model"
        if self.fan_error:
            self._log_once("fans", f"fans left on firmware control: {self.fan_error}")
            self._release_fans()
            return
        self._tick()

    def _release_fans(self) -> None:
        """Firmware control. Only touches the hardware if manual mode might be active."""
        needs = self.manual_active
        if not needs and self.found.can_control_fans:
            with contextlib.suppress(HardwareError):
                needs = self.hardware.pwm_enable(self.found) not in (PWM_ENABLE_AUTO, None)
        if not needs:
            return
        try:
            self.hardware.set_auto(self.found)
            log.info("fans handed back to the firmware")
        except HardwareError as exc:
            log.error("could not hand the fans back to the firmware: %s", exc)
            self.fan_error = str(exc)
        self.manual_active = False
        self.target_percent = None

    def _schedule_platform_poll(self) -> None:
        if (
            self._platform_handle is None
            and not self._suspended
            and self.found.performance_mode_file is not None
        ):
            with contextlib.suppress(HardwareError):
                self._seen_performance_mode = self.hardware.performance_mode(self.found)
            self._platform_handle = self._scheduler.call_later(
                PLATFORM_POLL_SECONDS, self._platform_poll
            )

    def _platform_poll(self) -> None:
        """Notice the performance key: adopt a mode changed on the laptop as the stored one."""
        self._platform_handle = None
        try:
            mode = self.hardware.performance_mode(self.found)
        except HardwareError:
            mode = None
        if mode in PERFORMANCE_MODES and mode != self._seen_performance_mode:
            self._seen_performance_mode = mode
            if self.config.performance_mode is not None and mode != self.config.performance_mode:
                log.info("performance mode changed on the laptop to %s, keeping it", mode)
                self.config.performance_mode = mode
                try:
                    self.store.save(self.config)
                except OSError as exc:
                    log.error("cannot store cooling settings: %s", exc)
            self._notify()
        self._schedule_platform_poll()

    def _schedule_retry(self) -> None:
        if self._retry_handle is None and not self._suspended:
            self._retry_handle = self._scheduler.call_later(RETRY_SECONDS, self._retry)

    def _retry(self) -> None:
        self._retry_handle = None
        previous = self.found
        self._discover()
        if not self.found.driver and self.found == previous:
            # Still no driver and nothing else changed: keep waiting without telling listeners,
            # so clients do not get a change signal every RETRY_SECONDS.
            self._schedule_retry()
            return
        self.apply()

    def _fail_safe(self, reason: str) -> None:
        self._log_once("fans", f"fan control stopped, firmware takes over: {reason}")
        self._release_fans()
        self.fan_error = reason
        # _retry rediscovers, in case the driver was reloaded and the hwmon paths moved.
        self._schedule_retry()
        self._notify()

    def _tick(self) -> None:
        self._tick_handle = None
        temps = self.hardware.temperatures(self.found)
        if not temps:
            self._fail_safe("no temperature reading")
            return
        self._recent.append(max(temps.values()))
        hottest = min(self._recent)
        self.hottest = hottest
        previous_forced = self.forced_full
        if hottest >= self.config.full_speed_temp:
            target = MAX_PERCENT
            self.forced_full = True
        else:
            self.forced_full = False
            if self.config.mode == "fixed":
                target = self.config.fixed_percent
            else:
                target = self._curve_target(hottest)
        target = max(MIN_PERCENT, min(MAX_PERCENT, target))
        try:
            firmware_took_over = (
                self.manual_active and self.hardware.pwm_enable(self.found) != PWM_ENABLE_MANUAL
            )
            if target != self.target_percent or not self.manual_active or firmware_took_over:
                if firmware_took_over:
                    log.info("firmware took the fans back, re-applying manual control")
                self.hardware.set_manual(self.found, [target] * FAN_COUNT)
                self.manual_active = True
                if self.hardware.pwm_enable(self.found) != PWM_ENABLE_MANUAL:
                    raise HardwareError("pwm1_enable did not switch to manual (1)")
        except HardwareError as exc:
            self._fail_safe(str(exc))
            return
        if self._last_logged.pop("fans", None):
            log.info("fan control running")
        changed = target != self.target_percent or previous_forced != self.forced_full
        self.target_percent = target
        if changed:
            self._notify()
        self._tick_handle = self._scheduler.call_later(TICK_SECONDS, self._tick)

    def _curve_target(self, temp: float) -> int:
        """The curve with hysteresis: speed drops only once the temperature is HYSTERESIS_C
        below the point where the current speed was reached."""
        rising = curve_percent(self.config.curve, temp)
        falling = curve_percent(self.config.curve, temp + HYSTERESIS_C)
        current = self.target_percent
        if current is None or rising > current:
            return rising
        if falling < current:
            return falling
        return current

    # --- commands -------------------------------------------------------------------------
    def _commit(self) -> None:
        try:
            self.store.save(self.config)
        except OSError as exc:
            log.error("cannot store cooling settings: %s", exc)
        self.apply()

    @staticmethod
    def _allow(options: dict[str, Any]) -> bool:
        unknown = set(options) - {"allow_unverified"}
        if unknown:
            raise InvalidArgument(f"unknown option(s): {', '.join(sorted(unknown))}")
        allow = options.get("allow_unverified", False)
        if not isinstance(allow, bool):
            raise InvalidArgument("allow_unverified must be a boolean")
        return allow

    def _check_manual_allowed(self, allow: bool) -> None:
        if not (self.model_verified() or allow):
            model = self.found.model or "this model"
            raise InvalidArgument(
                f"manual fan control is not verified on {model}; "
                "pass allow_unverified=true (avell-ctl: --allow-unverified) to use it anyway"
            )

    def set_auto(self) -> None:
        self.config.mode = "auto"
        self._commit()
        # Choosing automatic ends fan boost too, whatever turned it on.
        with contextlib.suppress(HardwareError):
            if self.hardware.fan_boost(self.found):
                self.hardware.set_fan_boost(self.found, False)
                self._notify()

    def set_boost(self) -> None:
        if not self.found.fan_boost_file:
            raise InvalidArgument("the loaded driver offers no fan boost on this model")
        self.config.mode = "boost"
        self._commit()

    def set_performance_mode(self, mode: str) -> None:
        value = norm_performance_mode(mode)
        if not self.found.performance_mode_file:
            raise InvalidArgument("the loaded driver offers no performance mode on this model")
        self.config.performance_mode = value
        self._commit()

    def set_super_key_lock(self, locked: bool) -> None:
        if not isinstance(locked, bool):
            raise InvalidArgument("super key lock must be true or false")
        if not self.found.super_key_lock_file:
            raise InvalidArgument("the loaded driver offers no super key lock on this model")
        self.config.super_key_lock = locked
        self._commit()

    def set_fixed(self, percent: int, options: dict[str, Any]) -> None:
        allow = self._allow(options)
        value = norm_percent("fixed percent", percent)
        self._check_manual_allowed(allow)
        self.config.mode = "fixed"
        self.config.fixed_percent = value
        self.config.allow_unverified = allow
        self._commit()

    def set_curve(self, points: Any, options: dict[str, Any]) -> None:
        allow = self._allow(options)
        curve = parse_curve_text(points) if isinstance(points, str) else norm_curve(points)
        self._check_manual_allowed(allow)
        self.config.mode = "curve"
        self.config.curve = curve
        self.config.allow_unverified = allow
        self._commit()

    def set_preset(self, name: str, options: dict[str, Any]) -> None:
        if name not in PRESETS:
            raise InvalidArgument(f"unknown fan preset {name!r}; use one of {', '.join(PRESETS)}")
        self.set_curve(list(PRESETS[name]), options)

    def set_full_speed_temp(self, celsius: int) -> None:
        self.config.full_speed_temp = check_range(
            "full speed temperature", celsius, FULL_SPEED_TEMP_MIN, FULL_SPEED_TEMP_MAX
        )
        self._commit()

    def set_charge_limit(self, value: int) -> None:
        """value 0 stops managing the limit (the firmware's own setting stays as it is)."""
        if value == 0 and not isinstance(value, bool):
            self.config.charge_limit = None
        else:
            self.config.charge_limit = check_range(
                "charge limit", value, CHARGE_LIMIT_MIN, CHARGE_LIMIT_MAX
            )
        self._commit()

    # --- queries ----------------------------------------------------------------------
    def presets(self) -> list[str]:
        return list(PRESETS)

    def cooling_snapshot(self) -> dict[str, Any]:
        found = self.found
        try:
            enable = self.hardware.pwm_enable(found)
        except HardwareError:
            enable = None
        return {
            "driver": found.driver,
            "model": found.model,
            "control_available": found.can_control_fans,
            "verified": self.model_verified(),
            "mode": self.config.mode,
            "fixed_percent": self.config.fixed_percent,
            "curve": [list(p) for p in self.config.curve],
            "full_speed_temp": self.config.full_speed_temp,
            "allow_unverified": self.config.allow_unverified,
            "manual_active": self.manual_active,
            "pwm_enable": -1 if enable is None else enable,
            "target_percent": -1 if self.target_percent is None else self.target_percent,
            "forced_full": self.forced_full,
            "fan_rpm": [-1 if v is None else v for v in self.hardware.fan_rpms(found)],
            # Under firmware control the EC does not keep the duty registers up to date (on the
            # A62, pwm2 keeps the last value written in manual mode), so no duty is reported.
            "fan_percent": (
                [-1] * FAN_COUNT
                if enable == PWM_ENABLE_AUTO
                else [-1 if v is None else v for v in self.hardware.fan_percents(found)]
            ),
            "temperatures": self.hardware.temperatures(found),
            "last_error": self.fan_error,
            "fan_boost_available": found.fan_boost_file is not None,
            "fan_boost": self._read_bool(self.hardware.fan_boost),
            "performance_modes": list(PERFORMANCE_MODES) if found.performance_mode_file else [],
            "performance_mode": self._read_str(self.hardware.performance_mode),
            "configured_performance_mode": self.config.performance_mode or "",
            "super_key_lock_available": found.super_key_lock_file is not None,
            "super_key_lock": self._read_bool(self.hardware.super_key_lock),
            "platform_error": self.platform_error,
        }

    def _read_bool(self, read: Callable[[Discovered], bool | None]) -> int:
        """-1 when unknown, else 0 or 1 (D-Bus has no optional booleans)."""
        try:
            value = read(self.found)
        except HardwareError:
            return -1
        return -1 if value is None else int(value)

    def _read_str(self, read: Callable[[Discovered], str | None]) -> str:
        try:
            return read(self.found) or ""
        except HardwareError:
            return ""

    def battery_snapshot(self) -> dict[str, Any]:
        found = self.found
        capacity, status = self.hardware.battery_status(found)
        try:
            limit = self.hardware.charge_limit(found)
        except HardwareError:
            limit = None
        return {
            "present": found.battery is not None,
            "limit_available": found.charge_limit_file is not None,
            "configured_limit": self.config.charge_limit or 0,
            "current_limit": limit or 0,
            "capacity": -1 if capacity is None else capacity,
            "status": status,
            "last_error": self.battery_error,
        }
