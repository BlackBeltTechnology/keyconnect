"""Spike 2.15 (throwaway): minimal org.kde.StatusNotifierWatcher that also claims a host is present,
standing in for a desktop tray (KDE / GNOME AppIndicator extension) inside Xvfb."""

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

IFACE = "org.kde.StatusNotifierWatcher"


class Watcher(dbus.service.Object):
    def __init__(self, bus):
        self.items = []
        name = dbus.service.BusName(IFACE, bus)
        super().__init__(name, "/StatusNotifierWatcher")

    @dbus.service.method(IFACE, in_signature="s", sender_keyword="sender")
    def RegisterStatusNotifierItem(self, service, sender=None):  # noqa: N802
        item = service if service.startswith(":") or "." in service else f"{sender}{service}"
        if service.startswith("/"):
            item = f"{sender}{service}"
        self.items.append(item)
        print(f"WATCHER item registered {item}", flush=True)
        self.StatusNotifierItemRegistered(item)

    @dbus.service.method(IFACE, in_signature="s")
    def RegisterStatusNotifierHost(self, service):  # noqa: N802
        pass

    @dbus.service.signal(IFACE, signature="s")
    def StatusNotifierItemRegistered(self, item):  # noqa: N802
        pass

    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="ss", out_signature="v")
    def Get(self, iface, prop):  # noqa: N802
        return self.GetAll(iface)[prop]

    @dbus.service.method(dbus.PROPERTIES_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, iface):  # noqa: N802
        return {
            "RegisteredStatusNotifierItems": dbus.Array(self.items, signature="s"),
            "IsStatusNotifierHostRegistered": True,
            "ProtocolVersion": dbus.Int32(0),
        }


DBusGMainLoop(set_as_default=True)
Watcher(dbus.SessionBus())
print("WATCHER up", flush=True)
GLib.MainLoop().run()
