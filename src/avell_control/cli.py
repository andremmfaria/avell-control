"""avell-ctl: command line client for the avell-ctld daemon (keyboard, fans, battery)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from typing import Any

from . import __version__, cooling, protocol
from .state import InvalidArgument

EPILOG = """\
examples:
  avell-ctl set ff0000 00ff00 0000ff ffffff   four zone colours, left to right
  avell-ctl set 3366ff                        all zones the same colour
  avell-ctl zone 2 ff8800                     change one zone
  avell-ctl brightness 30                     0 to 50
  avell-ctl effect wave --speed 8             firmware effect, speed 0 to 10, higher is faster
  avell-ctl effect breathing --palette ff0000 0000ff
  avell-ctl effect static                     back to plain colours
  avell-ctl off | on
  avell-ctl profile save work | load work | list | delete work
  avell-ctl software-effect start cpu-temp -o min_temp=45 -o max_temp=85
  avell-ctl software-effect start fade -o period=60 -o colors=ff0000,0000ff
  avell-ctl software-effect stop
  avell-ctl identify 3                        flash zone 3
  avell-ctl status

fans and battery (need the qc71_laptop kernel module, package avell-control-dkms):
  avell-ctl fan status                        speeds, temperatures, mode
  avell-ctl fan auto                          firmware control (the default)
  avell-ctl fan boost                         the firmware's full speed (the fan boost key)
  avell-ctl fan fixed 50 --allow-unverified   both fans at 50 %, 25 to 100
  avell-ctl fan preset quiet --allow-unverified
  avell-ctl fan curve 45:25 60:40 70:60 80:85 --allow-unverified
  avell-ctl fan full-speed-temp 85            100 % at or above 85 C, 70 to 95
  avell-ctl performance gaming                CPU power limits and fan table: office or gaming
  avell-ctl superkey lock                     disable the Windows key (unlock to enable it)
  avell-ctl battery limit 80                  stop charging at 80 %, 50 to 100
  avell-ctl battery unmanaged                 leave the charge limit to the firmware
"""


def _range_int(low: int, high: int, label: str) -> Any:
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{label} must be a whole number") from None
        if not low <= value <= high:
            print(f"avell-ctl: {label} {value} clamped to {low}..{high}", file=sys.stderr)
        return max(low, min(high, value))

    return parse


def _color(text: str) -> str:
    try:
        return protocol.format_color(protocol.parse_color(text))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def _zone(text: str) -> int:
    try:
        zone = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("zone must be 1 to 4") from None
    if not 1 <= zone <= protocol.ZONE_COUNT:
        raise argparse.ArgumentTypeError("zone must be 1 to 4")
    return zone


def _option(text: str) -> tuple[str, Any]:
    if "=" not in text:
        raise argparse.ArgumentTypeError("expected key=value")
    key, value = text.split("=", 1)
    if "," in value:
        return key, [v for v in value.split(",") if v]
    try:
        return key, int(value)
    except ValueError:
        return key, value


def _curve_point(text: str) -> tuple[int, int]:
    temp, sep, percent = text.partition(":")
    try:
        if not sep:
            raise ValueError
        return int(temp), int(percent)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not TEMP:PERCENT") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="avell-ctl",
        description="Control the keyboard backlight, fans and battery charge limit through the "
        "avell-ctld daemon.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "--bus",
        choices=("system", "session"),
        default="system",
        help="D-Bus to use (default: system)",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    sub.add_parser("status", help="show daemon and keyboard state")

    p = sub.add_parser("set", help="set zone colours (4 colours, or 1 for all zones)")
    p.add_argument("colors", nargs="+", type=_color, metavar="RRGGBB")

    p = sub.add_parser("zone", help="set one zone")
    p.add_argument("zone", type=_zone)
    p.add_argument("color", type=_color, metavar="RRGGBB")

    p = sub.add_parser("brightness", help="set brightness 0 to 50")
    p.add_argument(
        "value", type=_range_int(protocol.BRIGHTNESS_MIN, protocol.BRIGHTNESS_MAX, "brightness")
    )

    sub.add_parser("on", help="turn the backlight on (re-apply stored state)")
    sub.add_parser("off", help="turn the backlight off")

    p = sub.add_parser("effect", help="firmware effect, or 'static' for plain colours")
    # raindrop is accepted here so the daemon can explain why it is refused; it is
    # not listed in the help and only goes through with --allow-unverified.
    p.add_argument(
        "name",
        choices=("static", *protocol.FIRMWARE_EFFECTS, *protocol.UNSUPPORTED_EFFECTS),
        metavar="{" + ",".join(("static", *protocol.FIRMWARE_EFFECTS)) + "}",
    )
    p.add_argument(
        "--speed",
        type=_range_int(protocol.SPEED_MIN, protocol.SPEED_MAX, "speed"),
        help="0 to 10, higher is faster (default 5)",
    )
    p.add_argument("--palette", nargs="+", type=_color, metavar="RRGGBB", help="up to 7 colours")
    p.add_argument(
        "--direction",
        type=_range_int(protocol.DIRECTION_MIN, protocol.DIRECTION_MAX, "direction"),
        help="0 to 4; only wave with 1 (left to right, the wave default) is verified",
    )
    p.add_argument(
        "--allow-unverified",
        action="store_true",
        help="allow an effect that does nothing on rev 0.02 (raindrop)",
    )

    p = sub.add_parser("identify", help="flash one zone to tell which is which")
    p.add_argument("zone", type=_zone)

    p = sub.add_parser("profile", help="named profiles")
    psub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    for action in ("save", "load", "delete"):
        pp = psub.add_parser(action, help=f"{action} a profile")
        pp.add_argument("name")
    psub.add_parser("list", help="list profiles")

    p = sub.add_parser(
        "software-effect", help="effects driven by the daemon (cpu-temp, battery, fade)"
    )
    ssub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    pp = ssub.add_parser("start", help="start an effect")
    pp.add_argument("name")
    pp.add_argument(
        "--fps", type=_range_int(1, 20, "fps"), help="updates per second, 1 to 20 (default 10)"
    )
    pp.add_argument(
        "-o",
        "--option",
        action="append",
        default=[],
        type=_option,
        metavar="KEY=VALUE",
        help="effect option, repeatable; lists use commas",
    )
    ssub.add_parser("stop", help="stop the running effect")
    ssub.add_parser("list", help="list effect names")

    p = sub.add_parser("fan", help="fan mode, curve and status")
    fsub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    fsub.add_parser("status", help="fan speeds, temperatures and the active mode")
    fsub.add_parser("auto", help="hand the fans to the firmware (the default)")
    fsub.add_parser("boost", help="the firmware's full speed mode, as the fan boost key")
    fsub.add_parser("presets", help="list curve presets")
    allow_help = "allow manual fan control on a model where it is not verified yet"
    pp = fsub.add_parser("fixed", help="both fans at one speed")
    pp.add_argument("percent", type=int, help=f"{cooling.MIN_PERCENT} to {cooling.MAX_PERCENT}")
    pp.add_argument("--allow-unverified", action="store_true", help=allow_help)
    pp = fsub.add_parser("preset", help="a named curve")
    pp.add_argument("name", choices=list(cooling.PRESETS))
    pp.add_argument("--allow-unverified", action="store_true", help=allow_help)
    pp = fsub.add_parser("curve", help="your own curve of TEMP:PERCENT points")
    pp.add_argument("points", nargs="+", type=_curve_point, metavar="TEMP:PERCENT")
    pp.add_argument("--allow-unverified", action="store_true", help=allow_help)
    pp = fsub.add_parser("full-speed-temp", help="temperature that forces 100 %%")
    pp.add_argument(
        "celsius",
        type=int,
        help=f"{cooling.FULL_SPEED_TEMP_MIN} to {cooling.FULL_SPEED_TEMP_MAX}",
    )

    p = sub.add_parser("performance", help="performance mode (power limits and fan table)")
    psub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    psub.add_parser("status", help="the active and the stored mode")
    for name, text in (
        ("office", "lower CPU power limits, quieter fan table"),
        ("gaming", "higher CPU power limits"),
    ):
        psub.add_parser(name, help=text)

    p = sub.add_parser("superkey", help="lock or unlock the Windows (super) key")
    ksub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    ksub.add_parser("status", help="whether the key is locked")
    ksub.add_parser("lock", help="disable the key")
    ksub.add_parser("unlock", help="enable the key")

    p = sub.add_parser("battery", help="battery charge limit")
    bsub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    bsub.add_parser("status", help="charge, status and limit")
    pp = bsub.add_parser("limit", help="stop charging at this percentage")
    pp.add_argument(
        "percent", type=int, help=f"{cooling.CHARGE_LIMIT_MIN} to {cooling.CHARGE_LIMIT_MAX}"
    )
    bsub.add_parser("unmanaged", help="stop managing the limit, leave the firmware's value")
    return parser


def _format_status(state: dict[str, Any]) -> str:
    lines = [
        f"daemon version : {state.get('version', '?')}",
        f"keyboard       : {'connected' if state.get('device_connected') else 'NOT connected'}"
        + (f" ({state['device_path']})" if state.get("device_path") else ""),
        f"power          : {'on' if state.get('power') else 'off'}",
        f"mode           : {state.get('mode')}",
        f"brightness     : {state.get('brightness')} / {protocol.BRIGHTNESS_MAX}",
        f"zones          : {' '.join(state.get('zones', []))}",
    ]
    if state.get("effect"):
        e = state["effect"]
        lines.append(
            f"effect         : {e.get('name')} speed={e.get('speed')} "
            f"direction={e.get('direction')}"
        )
    if state.get("software_effect"):
        lines.append(
            f"software effect: {state['software_effect']} {state.get('software_options', {})}"
        )
    if state.get("last_error"):
        lines.append(f"last error     : {state['last_error']}")
    return "\n".join(lines)


def _known(value: int, suffix: str = "") -> str:
    return "?" if value is None or value < 0 else f"{value}{suffix}"


def _format_cooling(state: dict[str, Any]) -> str:
    driver = state.get("driver") or "none (is the qc71_laptop module loaded?)"
    mode = state.get("mode", "?")
    if mode == "fixed":
        mode += f" {state.get('fixed_percent')} %"
    elif mode == "curve":
        mode += " " + " ".join(f"{t}:{p}" for t, p in state.get("curve", []))
    enable = {0: "full speed", 1: "manual", 2: "firmware"}.get(state.get("pwm_enable", -1), "?")
    boost = state.get("fan_boost", -1)
    if boost == 1 and mode == "auto":
        mode += " (fan boost on, from the key)"
    lines = [
        f"driver          : {driver}",
        "fan control     : "
        + ("available" if state.get("control_available") else "not offered by the driver")
        + ("" if state.get("verified") else " (not verified on this model)"),
        f"mode            : {mode}",
        f"full speed at   : {state.get('full_speed_temp')} C",
        f"fans driven by  : {enable}",
    ]
    if state.get("performance_mode"):
        lines.append(f"performance     : {state['performance_mode']}")
    if state.get("super_key_lock", -1) >= 0:
        lines.append(f"super key       : {'locked' if state['super_key_lock'] else 'unlocked'}")
    if state.get("target_percent", -1) >= 0:
        forced = " (forced: full speed temperature)" if state.get("forced_full") else ""
        lines.append(f"target          : {state['target_percent']} %{forced}")
    rpms = state.get("fan_rpm", [])
    percents = state.get("fan_percent", [])
    for index, rpm in enumerate(rpms):
        percent = percents[index] if index < len(percents) else -1
        duty = f", {percent} %" if percent >= 0 else ""
        lines.append(f"fan {index + 1}           : {_known(rpm, ' rpm')}{duty}")
    for label, value in sorted(state.get("temperatures", {}).items()):
        lines.append(f"{label:<16}: {value:.0f} C")
    if state.get("last_error"):
        lines.append(f"last error      : {state['last_error']}")
    if state.get("platform_error"):
        lines.append(f"platform error  : {state['platform_error']}")
    return "\n".join(lines)


def _format_performance(state: dict[str, Any]) -> str:
    if not state.get("performance_modes"):
        return "performance     : not offered by the driver on this model"
    stored = state.get("configured_performance_mode") or "unmanaged (the firmware's choice)"
    return "\n".join(
        [
            f"performance     : {state.get('performance_mode') or '?'}",
            f"stored          : {stored}",
            f"modes           : {', '.join(state['performance_modes'])}",
        ]
    )


def _format_battery(state: dict[str, Any]) -> str:
    if not state.get("present"):
        return "battery         : not found"
    configured = state.get("configured_limit", 0)
    lines = [
        f"charge          : {_known(state.get('capacity', -1), ' %')} "
        f"{state.get('status', '')}".rstrip(),
        "limit control   : "
        + ("available" if state.get("limit_available") else "not offered by the driver"),
        f"limit set       : {configured} %" if configured else "limit set       : unmanaged",
    ]
    if state.get("current_limit"):
        lines.append(f"limit in effect : {state['current_limit']} %")
    if state.get("last_error"):
        lines.append(f"last error      : {state['last_error']}")
    return "\n".join(lines)


def _run_fan(args: argparse.Namespace, client: Any) -> None:
    options = {"allow_unverified": True} if getattr(args, "allow_unverified", False) else {}
    if args.action == "status":
        print(_format_cooling(client.get_cooling_state()))
    elif args.action == "auto":
        client.set_fan_auto()
    elif args.action == "boost":
        client.set_fan_boost()
    elif args.action == "presets":
        for name in client.list_fan_presets():
            print(name)
    elif args.action == "fixed":
        client.set_fan_fixed(args.percent, options)
    elif args.action == "preset":
        client.set_fan_preset(args.name, options)
    elif args.action == "curve":
        try:
            points = cooling.norm_curve(args.points)
        except InvalidArgument as exc:
            raise SystemExit(f"avell-ctl: {exc}") from None
        client.set_fan_curve(points, options)
    else:
        client.set_full_speed_temperature(args.celsius)


def _run_performance(args: argparse.Namespace, client: Any) -> None:
    if args.action == "status":
        print(_format_performance(client.get_cooling_state()))
    else:
        client.set_performance_mode(args.action)


def _run_superkey(args: argparse.Namespace, client: Any) -> None:
    if args.action == "status":
        value = client.get_cooling_state().get("super_key_lock", -1)
        print({1: "locked", 0: "unlocked"}.get(value, "not offered by the driver"))
    else:
        client.set_super_key_lock(args.action == "lock")


def _run_battery(args: argparse.Namespace, client: Any) -> None:
    if args.action == "status":
        print(_format_battery(client.get_battery_state()))
    elif args.action == "limit":
        client.set_charge_limit(args.percent)
    else:
        client.set_charge_limit(0)


def run(args: argparse.Namespace, client: Any) -> int:
    cmd = args.command
    if cmd == "status":
        print(_format_status(client.get_state()))
    elif cmd == "set":
        colors = args.colors
        if len(colors) == 1:
            colors = colors * protocol.ZONE_COUNT
        if len(colors) != protocol.ZONE_COUNT:
            print("avell-ctl: give 1 colour or exactly 4", file=sys.stderr)
            return 2
        client.set_zones(colors)
    elif cmd == "zone":
        client.set_zone(args.zone, args.color)
    elif cmd == "brightness":
        client.set_brightness(args.value)
    elif cmd == "on":
        client.set_power(True)
    elif cmd == "off":
        client.set_power(False)
    elif cmd == "effect":
        options: dict[str, Any] = {}
        if args.speed is not None:
            options["speed"] = args.speed
        if args.palette:
            options["palette"] = args.palette
        if args.direction is not None:
            options["direction"] = args.direction
        if args.allow_unverified:
            options["allow_unverified"] = True
        client.set_effect(args.name, options)
    elif cmd == "identify":
        client.identify_zone(args.zone)
    elif cmd == "profile":
        if args.action == "list":
            for name in client.list_profiles():
                print(name)
        else:
            getattr(client, f"{args.action}_profile")(args.name)
    elif cmd == "fan":
        _run_fan(args, client)
    elif cmd == "battery":
        _run_battery(args, client)
    elif cmd == "performance":
        _run_performance(args, client)
    elif cmd == "superkey":
        _run_superkey(args, client)
    elif cmd == "software-effect":
        if args.action == "start":
            options = dict(args.option)
            if args.fps is not None:
                options["fps"] = args.fps
            client.start_software_effect(args.name, options)
        elif args.action == "stop":
            client.stop_software_effect()
        else:
            for name in client.list_effects()[1]:
                print(name)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from .dbus_client import Client, ClientError

    try:
        return run(args, Client(args.bus))
    except ClientError as exc:
        print(f"avell-ctl: {exc.kind}: {exc.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
