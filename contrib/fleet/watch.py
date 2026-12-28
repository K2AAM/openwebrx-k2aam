"""Looks after the receivers: notices trouble, tries to fix it, and tells people."""
import json
import os
import threading
import time

# kind -> seconds it must last before it counts
HOLD = {"offline": 180, "down": 120, "broken": 90, "radio": 120, "hot": 300, "disk": 300, "service": 120}
TRIES, WINDOW = 4, 6 * 3600         # repairs per receiver
AFTER = 100                         # seconds a repair gets to work


class Watch:
    def __init__(self, home, history, tell, repair, settings):
        """tell(name, text, tag) notifies people; repair(name, service) restarts something and returns an error or None."""
        self.path, self.history, self.tell, self.repair, self.settings = home + "/watch.json", history, tell, repair, settings
        self.lock = threading.RLock()
        self.quiet = {}         # name -> until when it is expected to misbehave
        self.trouble = {}       # name -> kind -> {since, told, text, tries, fixing}
        self.seen, self.repairs = {}, {}
        try:
            with open(self.path) as f:
                saved = json.load(f)
            self.trouble, self.seen, self.repairs = saved["trouble"], saved["seen"], saved["repairs"]
        except (OSError, ValueError, KeyError):
            pass
        for kinds in self.trouble.values():
            for one in kinds.values():
                one["fixing"] = 0

    def save(self):
        with open(self.path + ".new", "w") as f:
            json.dump({"trouble": self.trouble, "seen": self.seen, "repairs": self.repairs}, f)
        os.replace(self.path + ".new", self.path)

    def expect(self, name, seconds):
        with self.lock:
            self.quiet[name] = max(self.quiet.get(name, 0), time.time() + seconds)

    def forget(self, name):
        with self.lock:
            for store in (self.trouble, self.seen, self.repairs, self.quiet):
                store.pop(name, None)
            self.save()

    def find(self, name, data):
        """What is wrong now: kind -> text."""
        if data is None:
            return {"offline": "is offline"} if self.seen.get(name) else {}
        wrong = {}
        if data["service"] == "inactive":
            wrong["down"] = "is stopped"
        elif data["service"] != "active":
            wrong["down"] = "has stopped working"
        elif not data["web"]:
            wrong["down"] = "does not answer"
        elif data.get("broken"):
            wrong["broken"] = "lost its radio (%s failed)" % ", ".join(data["broken"])
        if data.get("radios") == 0 and self.seen[name].get("radio"):
            wrong["radio"] = "does not see the SDRplay on USB"
        limit = self.settings()["hot"]
        old = self.trouble.get(name, {}).get("hot")
        if data.get("temp") is not None and data["temp"] >= (limit - 8 if old and old["told"] else limit):
            wrong["hot"] = "runs hot: %d °C" % data["temp"]
        if data.get("disk", 0) >= 92:
            wrong["disk"] = "has a nearly full disk: %d%%" % data["disk"]
        for service in data.get("failed", []):
            if service != "openwebrx":
                wrong["service " + service] = "%s has failed" % service
        return wrong

    def see(self, name, data, busy=False):
        """Called with every answer (or None). busy: an update is running there."""
        now = time.time()
        with self.lock:
            if data is not None:
                was = self.seen.setdefault(name, {"radio": False})
                if data.get("radios") and not was["radio"]:
                    was["radio"] = True
                    self.save()
            if busy:
                self.expect(name, 150)
            kinds = self.trouble.setdefault(name, {})
            if now < self.quiet.get(name, 0):
                for one in kinds.values():      # the clock starts again afterwards
                    if not one["told"] and not one["fixing"]:
                        one["since"] = self.quiet[name]
                if data is None or self.find(name, data):
                    return
            wrong = self.find(name, data)
            changed = False
            for kind, text in wrong.items():
                if kind not in kinds:
                    kinds[kind] = {"since": now, "told": False, "text": text, "tries": 0, "fixing": 0}
                    changed = True
                kinds[kind]["text"] = text
            for kind in list(kinds):
                one = kinds[kind]
                if kind in wrong:
                    if one["told"] or now - one["since"] < HOLD[kind.split()[0]] or now < one["fixing"]:
                        continue
                    changed = True
                    if self.may_fix(name, kind, one, now):
                        one["tries"] += 1
                        one["fixing"] = now + AFTER + 90
                        self.repairs.setdefault(name, []).append(now)
                        self.expect(name, AFTER)
                        threading.Thread(target=self.fix, args=(name, kind, one), daemon=True).start()
                    else:
                        one["told"] = True
                        extra = ". Restarting it did not help" if one["tries"] else ""
                        self.say(name, one["text"] + extra, "bad", kind)
                elif data is not None:          # offline hides the rest, it does not end it
                    changed = True
                    del kinds[kind]
                    if one["told"]:
                        self.say(name, {"offline": "is back online", "down": "is running again", "broken": "has its radio back",
                                        "radio": "sees the SDRplay again", "hot": "has cooled down", "disk": "has room on its disk again"}
                                 .get(kind, kind.split()[-1] + " is running again"), "good", kind)
                    elif one["tries"]:
                        self.say(name, one["text"] + ". RadioOps restarted it, and it works again", "good", kind)
            if changed:
                self.save()

    def may_fix(self, name, kind, one, now):
        if kind not in ("down", "broken") or one["text"] == "is stopped":      # somebody stopped it on purpose
            return False
        recent = [t for t in self.repairs.get(name, []) if now - t < WINDOW]
        self.repairs[name] = recent
        return self.settings()["repairs"] and self.settings()["heal"].get(name, True) and one["tries"] < 2 and len(recent) < TRIES

    def fix(self, name, kind, one):
        # first the receiver; if that was not it, or it was the radio, the driver and then the receiver
        service = "openwebrx" if kind == "down" and one["tries"] == 1 else "sdrplay"
        error = self.repair(name, service)
        self.history.note(name, "fix", "RadioOps restarted %s because it %s%s" % (
            "OpenWebRX+" if service == "openwebrx" else "the SDRplay driver and OpenWebRX+", one["text"], ": " + error if error else ""))
        with self.lock:
            self.expect(name, AFTER)
            one["fixing"] = time.time() + AFTER

    def say(self, name, text, level, kind):
        self.history.note(name, level, text[0].upper() + text[1:])
        self.tell(name, text[0].upper() + text[1:], name + " " + kind)

    def now(self):
        with self.lock:
            return [{"name": name, "text": one["text"], "since": one["since"], "fixing": bool(one["fixing"] > time.time()), "told": one["told"]}
                    for name, kinds in self.trouble.items() for one in kinds.values() if one["told"] or one["fixing"] > time.time()]
