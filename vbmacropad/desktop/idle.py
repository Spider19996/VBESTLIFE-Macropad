"""Is the PC being used? Asks the compositor through the Wayland protocol ext-idle-notify-v1.

The compositor only says "no input for a moment" and "input again"; which keys or where the mouse is stays unknown.
A few messages of the wire protocol are enough, so no Wayland library is needed.
"""
import os
import socket
import struct

NOTIFIER = "ext_idle_notifier_v1"
DISPLAY, REGISTRY, SYNC, SEAT, MANAGER, NOTIFICATION = 1, 2, 3, 4, 5, 6      # our object ids


def _string(text):
    data = text.encode() + b"\0"
    return struct.pack("=I", len(data)) + data + b"\0" * (-len(data) % 4)


class IdleWatch:
    """.idle is True after `timeout_ms` without input. Call read() whenever fileno() has data.

    With `blockers`, the PC also counts as used while a program blocks standby (a video, a presentation)."""

    def __init__(self, timeout_ms=1000, blockers=False):
        self.blockers = blockers
        """OSError if there is no Wayland compositor with this protocol."""
        self.idle = False
        self._data = b""
        name = os.environ.get("WAYLAND_DISPLAY") or "wayland-0"
        path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), name)       # an absolute name stays as it is
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.settimeout(1)
            self.sock.connect(path)
            self._setup(timeout_ms)
            self.sock.setblocking(False)
        except OSError:
            self.sock.close()
            raise

    def _send(self, obj, opcode, body):
        self.sock.sendall(struct.pack("=II", obj, (8 + len(body)) << 16 | opcode) + body)

    def _messages(self):
        """Complete messages received so far; OSError if the connection is gone."""
        while len(self._data) >= 8:
            obj, word = struct.unpack_from("=II", self._data)
            size = word >> 16
            if size < 8:
                raise OSError("broken Wayland message")
            if len(self._data) < size:
                return
            body, self._data = self._data[8:size], self._data[size:]
            if obj == DISPLAY and word & 0xFFFF == 0:
                raise OSError("Wayland protocol error")
            yield obj, word & 0xFFFF, body

    def _receive(self):
        chunk = self.sock.recv(4096)
        if not chunk:
            raise OSError("Wayland connection closed")
        self._data += chunk

    def _setup(self, timeout_ms):
        self._send(DISPLAY, 1, struct.pack("=I", REGISTRY))                    # wl_display.get_registry
        self._send(DISPLAY, 0, struct.pack("=I", SYNC))                        # answered after all globals
        found, done = {}, False
        while not done:
            self._receive()
            for obj, opcode, body in self._messages():
                if obj == REGISTRY and opcode == 0:
                    number, length = struct.unpack_from("=II", body)
                    version = struct.unpack_from("=I", body, len(body) - 4)[0]
                    found.setdefault(body[8:8 + length - 1].decode(errors="replace"), (number, version))
                elif obj == SYNC:
                    done = True
        if "wl_seat" not in found or NOTIFIER not in found:
            raise OSError("compositor without " + NOTIFIER)
        # version 2 can watch the input alone. Version 1 stays "active" as long as any program blocks standby.
        version = min(found[NOTIFIER][1], 2)
        for interface, new_id, wanted in (("wl_seat", SEAT, 1), (NOTIFIER, MANAGER, version)):   # wl_registry.bind
            self._send(REGISTRY, 0, struct.pack("=I", found[interface][0]) + _string(interface)
                       + struct.pack("=II", wanted, new_id))
        opcode = 2 if version == 2 and not self.blockers else 1     # input alone, or with standby blockers
        self._send(MANAGER, opcode, struct.pack("=III", NOTIFICATION, timeout_ms, SEAT))

    def fileno(self):
        return self.sock.fileno()

    def read(self):
        """Take over what the compositor reported; OSError if the connection is gone."""
        try:
            self._receive()
        except BlockingIOError:
            return
        for obj, opcode, _body in self._messages():
            if obj == NOTIFICATION:
                self.idle = opcode == 0                                        # 0 idled, 1 resumed

    def close(self):
        self.sock.close()
