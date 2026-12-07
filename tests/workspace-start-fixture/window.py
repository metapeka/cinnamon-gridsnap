import sys
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
def create():
    win = Gtk.Window(title=sys.argv[2])
    win.set_wmclass("test", sys.argv[1])
    win.set_default_size(190, 120)
    win.add(Gtk.Label(label=sys.argv[2]))
    win.show_all()
    win.connect("destroy", Gtk.main_quit)
    create.win = win
    return False
GLib.timeout_add(int(sys.argv[3]), create)
GLib.timeout_add_seconds(65, lambda: (Gtk.main_quit(), False)[1])
Gtk.main()
