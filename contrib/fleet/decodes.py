"""Listens to what the receivers decode, over the MQTT brokers they already report to."""
import json
import os
import socket
import ssl
import struct
import threading
import time

SKIP = ("CLIENT", "RX", "RDS", "CPU")         # listeners' addresses, chat and radio events are not decodes


def where(settings, host):
    """(address, port, topic, user, password, tls) from a receiver's own settings, or None."""
    if not settings.get("mqtt_enabled"):
        return None
    broker = str(settings.get("mqtt_host") or "localhost")
    tls = bool(settings.get("mqtt_use_ssl"))
    address, _, port = broker.partition(":")
    if address in ("localhost", "127.0.0.1", "::1"):
        address = "127.0.0.1" if host == "local" else host
    return (address, int(port) if port.isdigit() else 8883 if tls else 1883, str(settings.get("mqtt_topic") or "openwebrx"),
            settings.get("mqtt_user") or None, settings.get("mqtt_password") or None, tls)


def text(value):
    data = value.encode()
    return struct.pack(">H", len(data)) + data


def packet(kind, body):
    size, length = len(body), b""
    while True:
        size, digit = size >> 7, size & 127
        length += bytes([digit | (128 if size else 0)])
        if not size:
            return bytes([kind]) + length + body


class Listener(threading.Thread):
    """One receiver's decodes. MQTT 3.1.1, reading only."""

    def __init__(self, name, broker, take):
        super().__init__(daemon=True)
        self.name_, self.broker, self.take, self.going = name, broker, take, True
        self.state, self.count, self.last = "connecting", 0, 0

    def run(self):
        wait = 5
        while self.going:
            try:
                began = time.time()
                self.listen()
            except (OSError, ValueError, EOFError) as e:
                self.state = str(getattr(e, "strerror", None) or e) or "no answer"
            if time.time() - began > 300:
                wait = 5
            time.sleep(wait)
            wait = min(300, wait * 2)

    def exact(self, sock, n):
        data = b""
        while len(data) < n:
            piece = sock.recv(n - len(data))
            if not piece:
                raise EOFError("the broker closed the connection")
            data += piece
        return data

    def listen(self):
        address, port, topic, user, password, tls = self.broker
        with socket.create_connection((address, port), timeout=15) as sock:
            if tls:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=address)
            flags = 2 | (128 if user else 0) | (64 if user and password else 0)
            body = text("MQTT") + bytes([4, flags]) + struct.pack(">H", 60) + text("k2aam-fleet-" + os.urandom(4).hex())
            sock.sendall(packet(0x10, body + (text(user) if user else b"") + (text(password) if user and password else b"")))
            sock.settimeout(30)
            quiet = 0
            while self.going:
                try:
                    first = self.exact(sock, 1)[0]
                except socket.timeout:
                    quiet += 1
                    if quiet > 3:
                        raise EOFError("the broker went silent")
                    sock.sendall(packet(0xC0, b""))
                    continue
                quiet, size, shift = 0, 0, 0
                while True:
                    digit = self.exact(sock, 1)[0]
                    size |= (digit & 127) << shift
                    shift += 7
                    if not digit & 128:
                        break
                    if shift > 21:
                        raise ValueError("the broker sent nonsense")
                if size > 1 << 20:
                    raise ValueError("the broker sent something too big")
                data = self.exact(sock, size)
                if first >> 4 == 2:
                    if data[1]:
                        raise ValueError("the broker refused us: " + {4: "wrong password", 5: "not allowed"}.get(data[1], str(data[1])))
                    sock.sendall(packet(0x82, b"\0\1" + text(topic + "/#") + b"\0"))
                elif first >> 4 == 9:
                    if data[-1] == 128:
                        raise ValueError("the broker does not let us read " + topic)
                    self.state = "connected"
                elif first >> 4 == 3:
                    n = struct.unpack(">H", data[:2])[0]
                    end = 2 + n + (2 if first & 6 else 0)
                    self.message(data[2:2 + n].decode(errors="replace"), data[end:])

    def message(self, topic, data):
        try:
            spot = json.loads(data)
        except ValueError:
            return
        if not isinstance(spot, dict) or spot.get("mode", topic.rsplit("/", 1)[-1]) in SKIP:
            return
        self.count, self.last = self.count + 1, time.time()
        self.take(self.name_, spot)


class Decodes:
    def __init__(self, history):
        self.history, self.listeners = history, {}

    def follow(self, wanted):
        """wanted: name -> broker. Starts, stops and changes the listeners to match."""
        for name in list(self.listeners):
            if wanted.get(name) != self.listeners[name].broker:
                self.listeners.pop(name).going = False
        for name, broker in wanted.items():
            if name not in self.listeners:
                self.listeners[name] = Listener(name, broker, self.take)
                self.listeners[name].start()

    def take(self, name, spot):
        def pick(*keys):
            return next((str(spot[k])[:40] for k in keys if spot.get(k) not in (None, "")), "")
        t = spot.get("timestamp")
        t = t / 1000 if isinstance(t, (int, float)) and t > 1e12 else time.time()
        if abs(t - time.time()) > 900:
            t = time.time()
        number = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        words = spot.get("msg") or spot.get("message") or spot.get("comment") or ""
        self.history.spot((round(t, 1), name, str(spot.get("mode", "?"))[:16], pick("callsign", "flight", "aircraft", "icao", "source", "address", "id"),
                           pick("locator"), number(spot.get("freq") or spot.get("frequency")), number(spot.get("db")), pick("country"),
                           (words if isinstance(words, str) else json.dumps(words))[:160]))

    def about(self):
        return {name: {"broker": "%s:%d" % one.broker[:2], "topic": one.broker[2], "state": one.state, "count": one.count, "last": one.last}
                for name, one in self.listeners.items()}
