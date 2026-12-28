"""Web Push: notifications on phones and computers that asked for them, without anybody's app or account.
The message is encrypted for the one device (RFC 8291); Apple, Google or Mozilla only pass it on."""
import base64
import hashlib
import hmac
import json
import os
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    READY = True
except ImportError:         # python3-cryptography is missing; the page says so
    READY = False

# Where browsers' push services live. Nothing else is ever contacted.
SERVICES = ("push.apple.com", "fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com")


def enc(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def dec(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def point(key):
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def derive(salt, secret, info, size):
    first = hmac.new(salt, secret, hashlib.sha256).digest()
    return hmac.new(first, info + b"\x01", hashlib.sha256).digest()[:size]


def encrypt(text, device, auth, salt=None, own=None):
    """RFC 8291 with one record."""
    salt, own = salt or os.urandom(16), own or ec.generate_private_key(ec.SECP256R1())
    shared = own.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), device))
    mine = point(own.public_key())
    secret = derive(auth, shared, b"WebPush: info\x00" + device + mine, 32)
    key = derive(salt, secret, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = derive(salt, secret, b"Content-Encoding: nonce\x00", 12)
    return salt + struct.pack(">IB", 4096, len(mine)) + mine + AESGCM(key).encrypt(nonce, text + b"\x02", None)


class Push:
    def __init__(self, home):
        self.path, self.lock, self.devices, self.key = home + "/push.json", threading.Lock(), [], None
        if not READY:
            return
        try:
            with open(self.path) as f:
                saved = json.load(f)
            self.key = ec.derive_private_key(int.from_bytes(dec(saved["key"]), "big"), ec.SECP256R1())
            self.devices = saved["devices"]
        except (OSError, ValueError, KeyError):
            self.key = ec.generate_private_key(ec.SECP256R1())
            self.save()

    def save(self):
        number = self.key.private_numbers().private_value.to_bytes(32, "big")
        with open(os.open(self.path + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"key": enc(number), "devices": self.devices}, f)
        os.replace(self.path + ".new", self.path)

    def plan(self, allowed):
        """What another machine needs to send an alert in our place."""
        if not READY:
            return {"key": "", "devices": []}
        with self.lock:
            return {"key": enc(self.key.private_numbers().private_value.to_bytes(32, "big")),
                    "devices": [d for d in self.devices if d["who"] in allowed]}

    def public(self):
        return enc(point(self.key.public_key())) if READY else None

    def mine(self, who):
        with self.lock:
            return [{"id": self.ident(d), "name": d["name"], "at": d["at"]} for d in self.devices if d["who"] == who]

    @staticmethod
    def ident(device):
        return hashlib.sha256(device["endpoint"].encode()).hexdigest()[:16]

    def add(self, who, subscription, name):
        address = urllib.parse.urlparse(subscription["endpoint"])
        if address.scheme != "https" or not any(address.hostname == s or address.hostname.endswith("." + s) for s in SERVICES):
            raise ValueError("This browser uses a push service RadioOps does not know.")
        device = {"who": who, "endpoint": subscription["endpoint"], "name": str(name)[:60], "at": int(time.time()),
                  "p256dh": subscription["keys"]["p256dh"], "auth": subscription["keys"]["auth"]}
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), dec(device["p256dh"]))
        with self.lock:
            self.devices = [d for d in self.devices if d["endpoint"] != device["endpoint"]][-30:] + [device]
            self.save()
        return self.ident(device)

    def remove(self, who, ident):
        with self.lock:
            self.devices = [d for d in self.devices if not (d["who"] == who and self.ident(d) == ident)]
            self.save()

    def one(self, device, message):
        """Returns None, or why it did not work."""
        host = urllib.parse.urlparse(device["endpoint"])
        head = enc(b'{"typ":"JWT","alg":"ES256"}')
        body = enc(json.dumps({"aud": "https://" + host.netloc, "exp": int(time.time()) + 43200,
                               "sub": "https://github.com/K2AAM/openwebrx-k2aam"}).encode())
        r, s = utils.decode_dss_signature(self.key.sign((head + "." + body).encode(), ec.ECDSA(hashes.SHA256())))
        token = "%s.%s.%s" % (head, body, enc(r.to_bytes(32, "big") + s.to_bytes(32, "big")))
        request = urllib.request.Request(device["endpoint"], method="POST",
                                         data=encrypt(json.dumps(message).encode(), dec(device["p256dh"]), dec(device["auth"])),
                                         headers={"Authorization": "vapid t=%s, k=%s" % (token, self.public()), "TTL": "86400",
                                                  "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "Urgency": "high"})
        try:
            urllib.request.urlopen(request, timeout=20).close()
            return None
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):        # the device took the permission back
                with self.lock:
                    self.devices = [d for d in self.devices if d["endpoint"] != device["endpoint"]]
                    self.save()
                return "This device no longer takes notifications. Turn them on again."
            return "%s answered %d %s" % (host.hostname, e.code, e.read(200).decode(errors="replace").strip())
        except OSError as e:
            return "%s: %s" % (host.hostname, getattr(e, "reason", e))

    def send(self, title, text, allowed, only=None, tag=""):
        """To every device of the people allowed now. Tries for a quarter of an hour if the internet is away."""
        if not READY:
            return "python3-cryptography is missing"
        message = {"title": title, "body": text, "tag": tag or title}
        with self.lock:
            devices = [d for d in self.devices if d["who"] in allowed and (only is None or self.ident(d) == only)]
        if only is not None:
            return self.one(devices[0], message) if devices else "This device is not registered."

        def deliver(device):
            for wait in (0, 20, 60, 300, 600):
                time.sleep(wait)
                error = self.one(device, message)
                if error is None:
                    return
                print("push:", error, flush=True)
                if "answered" in error and " 5" not in error or "Turn them on" in error:
                    return
        for device in devices:
            threading.Thread(target=deliver, args=(device,), daemon=True).start()
        return None
