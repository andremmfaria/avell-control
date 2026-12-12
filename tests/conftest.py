"""Shared fakes: manual scheduler and clock, recording transport, fake sysfs."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from avell_control.controller import Controller
from avell_control.effects import Sensors
from avell_control.hidraw import DeviceError
from avell_control.state import StateStore


class FakeScheduler:
    """Manual timers. `advance(dt)` moves time and runs everything that became due."""

    def __init__(self) -> None:
        self.now = 1000.0
        self._timers: list[tuple[float, int, Callable[[], None]]] = []
        self._next = 1

    def clock(self) -> float:
        return self.now

    def call_later(self, seconds: float, fn: Callable[[], None]) -> object:
        handle = self._next
        self._next += 1
        self._timers.append((self.now + seconds, handle, fn))
        return handle

    def cancel(self, handle: object) -> None:
        self._timers = [t for t in self._timers if t[1] != handle]

    def advance(self, seconds: float) -> None:
        end = self.now + seconds
        while True:
            due = sorted(t for t in self._timers if t[0] <= end)
            if not due:
                break
            when, handle, fn = due[0]
            self._timers = [t for t in self._timers if t[1] != handle]
            self.now = max(self.now, when)
            fn()
        self.now = end

    @property
    def pending(self) -> int:
        return len(self._timers)


class FakeTransport:
    """Records every 8 byte frame. `fail` makes the next sends raise DeviceError."""

    def __init__(self, path: Path, log: list[bytes], state: dict[str, bool]) -> None:
        self.path = path
        self._log = log
        self._state = state

    def open(self) -> None:
        pass

    def close(self) -> None:
        pass

    def send(self, frames: list[bytes]) -> None:
        if self._state["fail"]:
            raise DeviceError("simulated write failure")
        self._log.extend(frames)


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.scheduler = FakeScheduler()
        self.frames: list[bytes] = []
        self.flags = {"fail": False, "present": True}
        self.hwmon = tmp_path / "hwmon"
        self.power = tmp_path / "power"
        self.hwmon.mkdir()
        self.power.mkdir()
        self.store = StateStore(tmp_path / "state")
        self.controller = Controller(
            self.store,
            self.scheduler,
            finder=lambda: Path("/dev/hidraw-fake") if self.flags["present"] else None,
            transport_factory=lambda p: FakeTransport(p, self.frames, self.flags),
            clock=self.scheduler.clock,
            sensors=Sensors(self.hwmon, self.power, self.scheduler.clock),
        )

    def take(self) -> list[bytes]:
        out = list(self.frames)
        self.frames.clear()
        return out

    def set_cpu_temp(self, celsius: float) -> None:
        chip = self.hwmon / "hwmon0"
        chip.mkdir(exist_ok=True)
        (chip / "name").write_text("coretemp\n")
        (chip / "temp1_input").write_text(f"{int(celsius * 1000)}\n")


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


A62_MODEL = "Avell G1555 MUV / A62 MUV"


class FakeSysfs:
    """A /sys tree laid out like the real one with qc71_laptop loaded.

    /sys/class/hwmon/hwmonN are symlinks into /sys/devices/platform/qc71_laptop/hwmon/, as on
    the real system. Writes simply land in the files; `pwm1_enable` keeps what was written, so a
    test simulates the firmware taking control back by writing 2 to it.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.hwmon_class = root / "class" / "hwmon"
        self.hwmon_class.mkdir(parents=True)
        self.platform = root / "devices" / "platform" / "qc71_laptop"
        self.battery = root / "class" / "power_supply" / "BAT0"
        self._count = 0

    def _chip(self, name: str, parent: Path, files: dict[str, str]) -> Path:
        chip = parent / f"hwmon{self._count}"
        chip.mkdir(parents=True)
        (chip / "name").write_text(name + "\n")
        for file, value in files.items():
            (chip / file).write_text(value + "\n")
        (self.hwmon_class / chip.name).symlink_to(chip)
        self._count += 1
        return chip

    def add_qc71(self, *, pwm: bool = True, platform: bool = False) -> None:
        """platform adds the files of the avell-control fork: performance mode, fan boost and
        super key lock."""
        self.platform.mkdir(parents=True)
        (self.platform / "manual_control").write_text("0\n")
        if platform:
            (self.platform / "performance_mode").write_text("office\n")
            (self.platform / "fan_boost").write_text("0\n")
            (self.platform / "super_key_lock").write_text("0\n")
        self.fan = self._chip(
            "qc71_laptop.hwmon.fan",
            self.platform / "hwmon",
            {
                "fan1_input": "2600",
                "fan2_input": "2400",
                "temp1_input": "55000",
                "temp1_label": "fan1_temp",
                "temp2_input": "50000",
                "temp2_label": "fan2_temp",
            },
        )
        if pwm:
            self.pwm = self._chip(
                "qc71_laptop.hwmon.pwm",
                self.platform / "hwmon",
                {"pwm1_enable": "2", "pwm1": "77", "pwm2": "77"},
            )

    def add_uniwill(self) -> None:
        self.fan = self._chip(
            "uniwill",
            self.root / "devices" / "platform" / "uniwill" / "hwmon",
            {"fan1_input": "2600", "fan2_input": "2400", "pwm1": "77", "pwm2": "77"},
        )

    def add_cpu(self, celsius: float = 50.0) -> None:
        self.cpu = self._chip(
            "coretemp",
            self.root / "devices" / "platform" / "coretemp.0" / "hwmon",
            {"temp1_input": str(int(celsius * 1000))},
        )

    def add_battery(self, *, limit: int | None = None) -> None:
        self.battery.mkdir(parents=True)
        (self.battery / "capacity").write_text("80\n")
        (self.battery / "status").write_text("Discharging\n")
        if limit is not None:
            (self.battery / "charge_control_end_threshold").write_text(f"{limit}\n")

    def set_model(self, name: str) -> None:
        dmi = self.root / "class" / "dmi" / "id"
        dmi.mkdir(parents=True, exist_ok=True)
        (dmi / "product_name").write_text(name + "\n")

    def set_temps(self, cpu: float, fan1: float | None = None, fan2: float | None = None) -> None:
        (self.cpu / "temp1_input").write_text(f"{int(cpu * 1000)}\n")
        if fan1 is not None:
            (self.fan / "temp1_input").write_text(f"{int(fan1 * 1000)}\n")
        if fan2 is not None:
            (self.fan / "temp2_input").write_text(f"{int(fan2 * 1000)}\n")

    def read(self, path: Path) -> str:
        return path.read_text().strip()


@pytest.fixture
def sysfs(tmp_path: Path) -> FakeSysfs:
    return FakeSysfs(tmp_path / "sys")
