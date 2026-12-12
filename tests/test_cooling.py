"""Fan and battery control against a fake sysfs tree (tests/conftest.py FakeSysfs)."""

from __future__ import annotations

from pathlib import Path

import pytest

from avell_control import cooling
from avell_control.cooling import (
    CoolingConfig,
    CoolingController,
    CoolingStore,
    SysfsHardware,
    curve_percent,
    norm_curve,
    parse_curve_text,
)
from avell_control.state import InvalidArgument

from .conftest import A62_MODEL, FakeScheduler, FakeSysfs

ALLOW = {"allow_unverified": True}
# A rise counts once every reading in the smoothing window has seen it; a fall counts at once.
RISE = cooling.TICK_SECONDS * cooling.SMOOTH_SAMPLES


class CoolingRig:
    def __init__(self, tmp_path: Path, sysfs: FakeSysfs) -> None:
        self.sysfs = sysfs
        self.scheduler = FakeScheduler()
        self.store = CoolingStore(tmp_path / "state")
        self.changes = 0
        self.controller = self.make()

    def make(self) -> CoolingController:
        controller = CoolingController(self.store, self.scheduler, SysfsHardware(self.sysfs.root))
        controller.listeners.append(self._changed)
        return controller

    def _changed(self) -> None:
        self.changes += 1

    def pwm(self, name: str) -> str:
        return self.sysfs.read(self.sysfs.pwm / name)

    def manual_control(self) -> str:
        return self.sysfs.read(self.sysfs.platform / "manual_control")


@pytest.fixture
def full(sysfs: FakeSysfs) -> FakeSysfs:
    sysfs.add_qc71()
    sysfs.add_cpu(50)
    sysfs.add_battery(limit=0)
    sysfs.set_model(A62_MODEL)
    return sysfs


@pytest.fixture
def crig(tmp_path: Path, full: FakeSysfs) -> CoolingRig:
    rig = CoolingRig(tmp_path, full)
    rig.controller.startup()
    return rig


# --- pure helpers -------------------------------------------------------------------------
def test_curve_interpolates_and_is_flat_outside() -> None:
    points = [(40, 30), (60, 50), (80, 100)]
    assert curve_percent(points, 20) == 30
    assert curve_percent(points, 50) == 40
    assert curve_percent(points, 70) == 75
    assert curve_percent(points, 95) == 100


@pytest.mark.parametrize(
    "points",
    [
        [(50, 30)],  # too few
        [(50, 30)] * 9,  # too many
        [(50, 30), (50, 40)],  # temperature not rising
        [(50, 40), (60, 30)],  # percent falling
        [(50, 10), (60, 30)],  # below the 25 % floor
        [(20, 30), (60, 40)],  # temperature below 30
        [(50, 30), (99, 40)],  # temperature above 95
        [(50, 30, 1), (60, 40)],  # not a pair
        [(50, 30), (60, 101)],  # above 100 %
    ],
)
def test_bad_curves_are_rejected(points: list[tuple[int, ...]]) -> None:
    with pytest.raises(InvalidArgument):
        norm_curve(points)


def test_curve_text_and_presets() -> None:
    assert parse_curve_text("45:25,60:40, 70:60") == [(45, 25), (60, 40), (70, 60)]
    assert parse_curve_text("quiet") == cooling.PRESETS["quiet"]
    for preset in cooling.PRESETS.values():
        assert norm_curve(preset) == preset
    with pytest.raises(InvalidArgument):
        parse_curve_text("45-25,60:40")
    with pytest.raises(InvalidArgument):
        parse_curve_text("45:x,60:40")


def test_pwm_percent_round_trip() -> None:
    assert cooling.percent_to_pwm(100) == 255
    assert cooling.percent_to_pwm(25) == 64
    assert cooling.pwm_to_percent(cooling.percent_to_pwm(50)) == 50


# --- discovery ----------------------------------------------------------------------------
def test_discovers_qc71(full: FakeSysfs) -> None:
    found = SysfsHardware(full.root).discover()
    assert found.driver == "qc71_laptop"
    assert found.can_control_fans
    assert found.platform is not None and found.platform.name == "qc71_laptop"
    assert found.charge_limit_file is not None
    assert found.model == A62_MODEL
    hw = SysfsHardware(full.root)
    assert hw.fan_rpms(found) == [2600, 2400]
    assert hw.temperatures(found) == {"cpu": 50.0, "fan1_temp": 55.0, "fan2_temp": 50.0}
    assert hw.charge_limit(found) == 100  # the EC stores 100 % as 0


def test_discovers_uniwill_read_only(sysfs: FakeSysfs) -> None:
    sysfs.add_uniwill()
    found = SysfsHardware(sysfs.root).discover()
    assert found.driver == "uniwill"
    assert not found.can_control_fans
    assert SysfsHardware(sysfs.root).fan_rpms(found) == [2600, 2400]


def test_nothing_loaded(sysfs: FakeSysfs) -> None:
    found = SysfsHardware(sysfs.root).discover()
    assert found.driver == ""
    assert not found.can_control_fans
    assert found.charge_limit_file is None


# --- fan modes ----------------------------------------------------------------------------
def test_default_is_auto_and_touches_nothing(crig: CoolingRig) -> None:
    assert crig.controller.config.mode == "auto"
    assert crig.pwm("pwm1_enable") == "2"
    assert crig.manual_control() == "0"
    assert crig.scheduler.pending == 0


def test_unverified_model_needs_allow(crig: CoolingRig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cooling, "VERIFIED_FAN_MODELS", ())
    with pytest.raises(InvalidArgument, match="not verified"):
        crig.controller.set_fixed(50, {})
    assert crig.controller.config.mode == "auto"
    assert crig.pwm("pwm1_enable") == "2"


def test_verified_model_needs_no_allow(crig: CoolingRig) -> None:
    # The A62 / G1555 MUV passed the hardware test on 2026-12-12.
    assert A62_MODEL in cooling.VERIFIED_FAN_MODELS
    crig.controller.set_fixed(50, {})
    assert crig.pwm("pwm1_enable") == "1"


def test_fixed_mode_writes_both_fans(crig: CoolingRig) -> None:
    crig.controller.set_fixed(50, ALLOW)
    assert crig.manual_control() == "1"
    assert crig.pwm("pwm1_enable") == "1"
    assert crig.pwm("pwm1") == crig.pwm("pwm2") == str(cooling.percent_to_pwm(50))
    assert crig.controller.manual_active
    snap = crig.controller.cooling_snapshot()
    assert snap["mode"] == "fixed" and snap["target_percent"] == 50


def test_floor_and_unknown_options(crig: CoolingRig) -> None:
    with pytest.raises(InvalidArgument):
        crig.controller.set_fixed(10, ALLOW)
    with pytest.raises(InvalidArgument):
        crig.controller.set_fixed(50, {"allow_unverified": True, "boost": 1})
    with pytest.raises(InvalidArgument):
        crig.controller.set_fixed(50, {"allow_unverified": "yes"})


def test_curve_follows_hottest_sensor(crig: CoolingRig, full: FakeSysfs) -> None:
    curve = [(40, 30), (60, 50), (80, 100)]
    crig.controller.set_curve(curve, ALLOW)
    full.set_temps(cpu=45, fan1=70, fan2=50)
    crig.scheduler.advance(RISE)
    assert crig.controller.target_percent == curve_percent(curve, 70)
    assert crig.pwm("pwm1") == str(cooling.percent_to_pwm(curve_percent(curve, 70)))


def test_curve_hysteresis(crig: CoolingRig, full: FakeSysfs) -> None:
    curve = [(40, 30), (60, 50), (80, 100)]
    crig.controller.set_curve(curve, ALLOW)
    full.set_temps(cpu=70, fan1=40, fan2=40)
    crig.scheduler.advance(RISE)
    high = crig.controller.target_percent
    assert high == curve_percent(curve, 70)
    # A small drop keeps the speed.
    full.set_temps(cpu=70 - cooling.HYSTERESIS_C + 1, fan1=40, fan2=40)
    crig.scheduler.advance(cooling.TICK_SECONDS)
    assert crig.controller.target_percent == high
    # A drop beyond the hysteresis lowers it, to the curve value HYSTERESIS_C higher.
    full.set_temps(cpu=60, fan1=40, fan2=40)
    crig.scheduler.advance(cooling.TICK_SECONDS)
    assert crig.controller.target_percent == curve_percent(curve, 60 + cooling.HYSTERESIS_C)
    # Rising again follows the curve directly.
    full.set_temps(cpu=75, fan1=40, fan2=40)
    crig.scheduler.advance(RISE)
    assert crig.controller.target_percent == curve_percent(curve, 75)


def test_full_speed_temperature_overrides_mode(crig: CoolingRig, full: FakeSysfs) -> None:
    crig.controller.set_fixed(30, ALLOW)
    crig.controller.set_full_speed_temp(80)
    full.set_temps(cpu=81)
    crig.scheduler.advance(RISE)
    assert crig.controller.forced_full
    assert crig.pwm("pwm1") == crig.pwm("pwm2") == "255"
    full.set_temps(cpu=60)
    crig.scheduler.advance(cooling.TICK_SECONDS)
    assert not crig.controller.forced_full
    assert crig.pwm("pwm1") == str(cooling.percent_to_pwm(30))


def test_snapshot_reports_duty_under_manual_control(crig: CoolingRig) -> None:
    crig.controller.set_fixed(40, ALLOW)
    snap = crig.controller.cooling_snapshot()
    assert snap["pwm_enable"] == 1
    assert snap["fan_percent"] == [40, 40]


def test_short_spike_does_not_move_the_fans(crig: CoolingRig, full: FakeSysfs) -> None:
    # Measured on the A62: one core jumps from 47 C to 62 C or more for about a second.
    crig.controller.set_curve([(40, 30), (60, 50), (80, 100)], ALLOW)
    crig.controller.set_full_speed_temp(75)
    full.set_temps(cpu=50, fan1=40, fan2=40)
    crig.scheduler.advance(RISE)
    steady = crig.controller.target_percent
    assert steady is not None
    full.set_temps(cpu=85, fan1=40, fan2=40)
    crig.scheduler.advance(cooling.TICK_SECONDS)
    full.set_temps(cpu=50, fan1=40, fan2=40)
    crig.scheduler.advance(RISE)
    assert not crig.controller.forced_full
    assert crig.controller.target_percent == steady
    assert crig.pwm("pwm1") == str(cooling.percent_to_pwm(steady))


def test_sustained_heat_reaches_full_speed_within_the_window(
    crig: CoolingRig, full: FakeSysfs
) -> None:
    crig.controller.set_fixed(30, ALLOW)
    crig.controller.set_full_speed_temp(75)
    full.set_temps(cpu=80)
    for _ in range(cooling.SMOOTH_SAMPLES - 1):
        crig.scheduler.advance(cooling.TICK_SECONDS)
        assert not crig.controller.forced_full
    crig.scheduler.advance(cooling.TICK_SECONDS)
    assert crig.controller.forced_full
    assert crig.pwm("pwm1") == "255"


def test_full_speed_temperature_range(crig: CoolingRig) -> None:
    for bad in (60, 99, True):
        with pytest.raises(InvalidArgument):
            crig.controller.set_full_speed_temp(bad)  # type: ignore[arg-type]


def test_lost_temperature_hands_fans_back(crig: CoolingRig, full: FakeSysfs) -> None:
    crig.controller.set_fixed(50, ALLOW)
    (full.cpu / "temp1_input").unlink()
    for name in ("temp1_input", "temp2_input"):
        (full.fan / name).unlink()
    crig.scheduler.advance(cooling.TICK_SECONDS)
    assert crig.pwm("pwm1_enable") == "2"
    assert crig.manual_control() == "0"
    assert not crig.controller.manual_active
    assert "no temperature" in crig.controller.fan_error
    # The temperature comes back: the retry resumes manual control.
    full.set_temps(cpu=50, fan1=50, fan2=50)
    crig.scheduler.advance(cooling.RETRY_SECONDS)
    assert crig.pwm("pwm1_enable") == "1"
    assert crig.controller.fan_error == ""


def test_write_failure_hands_fans_back(crig: CoolingRig, full: FakeSysfs) -> None:
    (full.pwm / "pwm2").unlink()
    (full.pwm / "pwm2").mkdir()  # writing to a directory fails like a refused sysfs write
    crig.controller.set_fixed(50, ALLOW)
    assert crig.pwm("pwm1_enable") == "2"
    assert crig.manual_control() == "0"
    assert "pwm2" in crig.controller.fan_error


def test_firmware_taking_over_is_undone(crig: CoolingRig, full: FakeSysfs) -> None:
    crig.controller.set_fixed(50, ALLOW)
    (full.pwm / "pwm1_enable").write_text("2\n")
    crig.scheduler.advance(cooling.TICK_SECONDS)
    assert crig.pwm("pwm1_enable") == "1"


def test_back_to_auto_stops_the_loop(crig: CoolingRig) -> None:
    crig.controller.set_fixed(50, ALLOW)
    assert crig.scheduler.pending == 1
    crig.controller.set_auto()
    assert crig.pwm("pwm1_enable") == "2"
    assert crig.manual_control() == "0"
    assert crig.scheduler.pending == 0


def test_shutdown_and_suspend_hand_fans_back(crig: CoolingRig) -> None:
    crig.controller.set_fixed(50, ALLOW)
    crig.controller.suspend()
    assert crig.pwm("pwm1_enable") == "2"
    assert crig.scheduler.pending == 0
    crig.controller.resume()
    assert crig.pwm("pwm1_enable") == "1"
    crig.controller.shutdown()
    assert crig.pwm("pwm1_enable") == "2"
    assert crig.manual_control() == "0"
    assert crig.scheduler.pending == 0


def test_startup_releases_a_leftover_manual_mode(tmp_path: Path, full: FakeSysfs) -> None:
    (full.pwm / "pwm1_enable").write_text("1\n")
    (full.platform / "manual_control").write_text("1\n")
    rig = CoolingRig(tmp_path, full)
    rig.controller.startup()
    assert rig.pwm("pwm1_enable") == "2"
    assert rig.manual_control() == "0"


def test_no_pwm_files_means_no_fan_control(tmp_path: Path, sysfs: FakeSysfs) -> None:
    sysfs.add_qc71(pwm=False)
    sysfs.add_cpu()
    rig = CoolingRig(tmp_path, sysfs)
    rig.controller.startup()
    rig.controller.set_fixed(50, ALLOW)
    assert "no fan control" in rig.controller.fan_error
    assert rig.controller.cooling_snapshot()["control_available"] is False


def test_waits_for_the_module(tmp_path: Path, sysfs: FakeSysfs) -> None:
    sysfs.add_cpu()
    rig = CoolingRig(tmp_path, sysfs)
    rig.store.save(CoolingConfig(mode="fixed", fixed_percent=40, allow_unverified=True))
    rig.controller = rig.make()
    rig.controller.startup()
    assert "not loaded" in rig.controller.fan_error
    assert rig.scheduler.pending == 1
    sysfs.add_qc71()
    rig.scheduler.advance(cooling.RETRY_SECONDS)
    assert rig.pwm("pwm1_enable") == "1"
    assert rig.pwm("pwm1") == str(cooling.percent_to_pwm(40))


def test_finds_a_module_loaded_after_startup_in_auto_mode(tmp_path: Path, sysfs: FakeSysfs) -> None:
    # At boot udev may load qc71_laptop after the daemon started: the status must still show it.
    sysfs.add_cpu()
    rig = CoolingRig(tmp_path, sysfs)
    rig.controller.startup()
    assert rig.controller.found.driver == ""
    assert rig.scheduler.pending == 1
    changes = rig.changes
    rig.scheduler.advance(cooling.RETRY_SECONDS)
    assert rig.changes == changes  # nothing new, no change signal
    assert rig.scheduler.pending == 1
    sysfs.add_qc71()
    rig.scheduler.advance(cooling.RETRY_SECONDS)
    assert rig.controller.found.driver == "qc71_laptop"
    assert rig.controller.cooling_snapshot()["control_available"] is True
    assert rig.changes > changes
    assert rig.scheduler.pending == 0
    assert rig.pwm("pwm1_enable") == "2"  # auto mode leaves the fans to the firmware


# --- persistence --------------------------------------------------------------------------
def test_settings_persist(crig: CoolingRig, tmp_path: Path) -> None:
    crig.controller.set_curve("performance", ALLOW)
    crig.controller.set_full_speed_temp(85)
    crig.controller.set_charge_limit(80)
    loaded = CoolingStore(tmp_path / "state").load()
    assert loaded.mode == "curve"
    assert loaded.curve == cooling.PRESETS["performance"]
    assert loaded.full_speed_temp == 85
    assert loaded.charge_limit == 80
    assert loaded.allow_unverified is True


def test_corrupt_settings_fall_back_to_auto(tmp_path: Path) -> None:
    store = CoolingStore(tmp_path)
    store.path.write_text('{"mode": "turbo"}')
    assert store.load().mode == "auto"
    assert store.path.with_suffix(".bad").exists()


# --- battery ------------------------------------------------------------------------------
def test_charge_limit(crig: CoolingRig, full: FakeSysfs) -> None:
    limit_file = full.battery / "charge_control_end_threshold"
    crig.controller.set_charge_limit(80)
    assert full.read(limit_file) == "80"
    snap = crig.controller.battery_snapshot()
    assert snap["configured_limit"] == 80 and snap["current_limit"] == 80
    assert snap["capacity"] == 80 and snap["status"] == "Discharging"
    # 0 stops managing it and leaves the firmware value alone.
    crig.controller.set_charge_limit(0)
    assert crig.controller.config.charge_limit is None
    assert full.read(limit_file) == "80"
    for bad in (40, 101, True):
        with pytest.raises(InvalidArgument):
            crig.controller.set_charge_limit(bad)  # type: ignore[arg-type]


def test_charge_limit_reapplied_at_start(tmp_path: Path, full: FakeSysfs) -> None:
    rig = CoolingRig(tmp_path, full)
    rig.store.save(CoolingConfig(charge_limit=60))
    rig.controller = rig.make()
    rig.controller.startup()
    assert full.read(full.battery / "charge_control_end_threshold") == "60"


def test_charge_limit_not_offered(tmp_path: Path, sysfs: FakeSysfs) -> None:
    sysfs.add_qc71()
    sysfs.add_cpu()
    sysfs.add_battery(limit=None)
    rig = CoolingRig(tmp_path, sysfs)
    rig.controller.startup()
    rig.controller.set_charge_limit(80)
    snap = rig.controller.battery_snapshot()
    assert snap["limit_available"] is False
    assert "no battery charge limit" in snap["last_error"]


def test_snapshot_shapes(crig: CoolingRig) -> None:
    snap = crig.controller.cooling_snapshot()
    assert snap["driver"] == "qc71_laptop"
    assert snap["fan_rpm"] == [2600, 2400]
    # Firmware control: the EC does not keep the duty registers current, so none is reported.
    assert snap["fan_percent"] == [-1, -1]
    assert snap["pwm_enable"] == 2
    assert snap["target_percent"] == -1
    assert snap["verified"] is True  # the A62 / G1555 MUV is verified
    assert isinstance(snap["temperatures"]["cpu"], float)


# --- performance mode, fan boost, super key lock ------------------------------------------
@pytest.fixture
def prig(tmp_path: Path, sysfs: FakeSysfs) -> CoolingRig:
    sysfs.add_qc71(platform=True)
    sysfs.add_cpu(50)
    sysfs.set_model(A62_MODEL)
    rig = CoolingRig(tmp_path, sysfs)
    rig.controller.startup()
    return rig


def platform_file(rig: CoolingRig, name: str) -> str:
    return rig.sysfs.read(rig.sysfs.platform / name)


def test_performance_mode_is_stored_and_reapplied(prig: CoolingRig, tmp_path: Path) -> None:
    assert platform_file(prig, "performance_mode") == "office"  # untouched while unmanaged
    prig.controller.set_performance_mode("gaming")
    assert platform_file(prig, "performance_mode") == "gaming"
    snap = prig.controller.cooling_snapshot()
    assert snap["performance_modes"] == ["office", "gaming"]
    assert snap["performance_mode"] == "gaming"
    assert snap["configured_performance_mode"] == "gaming"
    # The EC starts in its default mode after a reboot or a resume; the daemon puts it back.
    (prig.sysfs.platform / "performance_mode").write_text("office\n")
    prig.controller = prig.make()
    prig.controller.startup()
    assert platform_file(prig, "performance_mode") == "gaming"
    with pytest.raises(InvalidArgument):
        prig.controller.set_performance_mode("turbo")


def test_performance_mode_not_offered(crig: CoolingRig) -> None:
    with pytest.raises(InvalidArgument, match="no performance mode"):
        crig.controller.set_performance_mode("gaming")
    snap = crig.controller.cooling_snapshot()
    assert snap["performance_modes"] == [] and snap["performance_mode"] == ""
    assert snap["fan_boost_available"] is False and snap["fan_boost"] == -1
    assert snap["super_key_lock"] == -1


def test_fan_boost_mode_and_back_to_auto(prig: CoolingRig) -> None:
    prig.controller.set_boost()
    assert prig.controller.config.mode == "boost"
    assert platform_file(prig, "fan_boost") == "1"
    assert prig.pwm("pwm1_enable") == "2"  # the EC drives the fans
    assert prig.controller.cooling_snapshot()["fan_boost"] == 1
    prig.controller.set_auto()
    assert platform_file(prig, "fan_boost") == "0"


def test_fan_boost_key_is_left_alone_in_auto(prig: CoolingRig) -> None:
    (prig.sysfs.platform / "fan_boost").write_text("1\n")  # the key was pressed
    prig.controller.apply()
    assert platform_file(prig, "fan_boost") == "1"
    # An explicit choice of automatic ends it.
    prig.controller.set_auto()
    assert platform_file(prig, "fan_boost") == "0"


def test_fan_boost_reapplied_and_manual_mode_takes_over(prig: CoolingRig) -> None:
    prig.controller.set_boost()
    (prig.sysfs.platform / "fan_boost").write_text("0\n")  # lost over a resume
    prig.controller.resume()
    assert platform_file(prig, "fan_boost") == "1"
    prig.controller.set_fixed(60, {})
    assert prig.pwm("pwm1_enable") == "1" and prig.manual_control() == "1"


def test_fan_boost_not_offered(crig: CoolingRig) -> None:
    with pytest.raises(InvalidArgument, match="no fan boost"):
        crig.controller.set_boost()


def test_super_key_lock(prig: CoolingRig) -> None:
    prig.controller.set_super_key_lock(True)
    assert platform_file(prig, "super_key_lock") == "1"
    assert prig.controller.cooling_snapshot()["super_key_lock"] == 1
    (prig.sysfs.platform / "super_key_lock").write_text("0\n")
    prig.controller.apply()
    assert platform_file(prig, "super_key_lock") == "1"
    with pytest.raises(InvalidArgument):
        prig.controller.set_super_key_lock(1)  # type: ignore[arg-type]


def test_platform_write_failure_is_reported(prig: CoolingRig) -> None:
    prig.controller.set_performance_mode("gaming")
    target = prig.sysfs.platform / "performance_mode"
    target.write_text("office\n")
    target.chmod(0o444)
    try:
        prig.controller.apply()
        snap = prig.controller.cooling_snapshot()
        assert "performance mode not applied" in snap["platform_error"]
        assert snap["last_error"] == ""  # the fans are not affected
    finally:
        target.chmod(0o644)


def test_platform_settings_persist(prig: CoolingRig) -> None:
    prig.controller.set_performance_mode("gaming")
    prig.controller.set_super_key_lock(True)
    loaded = prig.store.load()
    assert loaded.performance_mode == "gaming" and loaded.super_key_lock is True
    with pytest.raises(InvalidArgument):
        CoolingConfig.from_dict({"performance_mode": "turbo"})
    with pytest.raises(InvalidArgument):
        CoolingConfig.from_dict({"super_key_lock": "yes"})


def test_performance_key_change_is_adopted(prig: CoolingRig) -> None:
    prig.controller.set_performance_mode("gaming")
    changes = prig.changes
    # The key beside the power button switches the EC to office with no event.
    (prig.sysfs.platform / "performance_mode").write_text("office\n")
    prig.scheduler.advance(cooling.PLATFORM_POLL_SECONDS)
    assert prig.controller.config.performance_mode == "office"
    assert prig.store.load().performance_mode == "office"
    assert prig.changes > changes
    # A resume re-applies the adopted choice, not the old one.
    prig.controller.suspend()
    prig.controller.resume()
    assert platform_file(prig, "performance_mode") == "office"


def test_performance_key_change_while_unmanaged_only_notifies(prig: CoolingRig) -> None:
    changes = prig.changes
    (prig.sysfs.platform / "performance_mode").write_text("gaming\n")
    prig.scheduler.advance(cooling.PLATFORM_POLL_SECONDS)
    assert prig.controller.config.performance_mode is None
    assert prig.changes > changes


def test_platform_poll_stops_on_suspend(prig: CoolingRig) -> None:
    assert prig.scheduler.pending >= 1
    prig.controller.suspend()
    assert prig.scheduler.pending == 0
