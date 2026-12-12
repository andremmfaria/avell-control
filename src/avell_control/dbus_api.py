"""The D-Bus contract: names and interface XML. Must match docs/dbus-interface.md."""

BUS_NAME = "io.github.andremmfaria.AvellControl"
OBJECT_PATH = "/io/github/andremmfaria/AvellControl"
INTERFACE = "io.github.andremmfaria.AvellControl.Keyboard1"
COOLING_INTERFACE = "io.github.andremmfaria.AvellControl.Cooling1"
BATTERY_INTERFACE = "io.github.andremmfaria.AvellControl.Battery1"

# Two polkit actions: the keyboard is harmless, fans and the charge limit are not.
POLKIT_ACTION = "io.github.andremmfaria.AvellControl.keyboard"
POLKIT_ACTION_HARDWARE = "io.github.andremmfaria.AvellControl.hardware"
POLKIT_ACTIONS = {
    INTERFACE: POLKIT_ACTION,
    COOLING_INTERFACE: POLKIT_ACTION_HARDWARE,
    BATTERY_INTERFACE: POLKIT_ACTION_HARDWARE,
}

ERR_INVALID = "io.github.andremmfaria.AvellControl.Error.InvalidArgument"
ERR_NOT_AUTHORIZED = "io.github.andremmfaria.AvellControl.Error.NotAuthorized"
ERR_DEVICE = "io.github.andremmfaria.AvellControl.Error.DeviceUnavailable"
ERR_NOT_FOUND = "io.github.andremmfaria.AvellControl.Error.NotFound"

# Methods that need no polkit authorisation, on any interface.
READ_ONLY_METHODS = frozenset(
    {
        "ListEffects",
        "ListProfiles",
        "GetState",
        "GetCoolingState",
        "ListFanPresets",
        "GetBatteryState",
    }
)

INTERFACE_XML = """<node>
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
</node>"""
