"""Listens for radio beacons at night, on every receiver at the same moment, and knows who they are."""
import csv
import json
import math
import os
import time

REACH = 3500                # km; beacons farther away are not looked for
HOURS = (20, 22, 0, 2, 4, 6)    # by the clock of the control machine
MORNING = 8


def distance(a, b):
    """km and compass bearing from a to b."""
    la, lo, lb, lp = map(math.radians, (a[0], a[1], b[0], b[1]))
    km = 6371 * math.acos(max(-1, min(1, math.sin(la) * math.sin(lb) + math.cos(la) * math.cos(lb) * math.cos(lo - lp))))
    turn = math.degrees(math.atan2(math.sin(lp - lo) * math.cos(lb), math.cos(la) * math.sin(lb) - math.sin(la) * math.cos(lb) * math.cos(lp - lo)))
    return km, "N NE E SE S SW W NW".split()[round(turn % 360 / 45) % 8]


class Beacons:
    def __init__(self, path, home, history):
        self.path, self.history, self.known = home + "/beacons.json", history, []
        with open(path, newline="") as f:
            for khz, ident, lat, lon, name, country in csv.reader(line for line in f if not line.startswith("#")):
                self.known.append((float(khz), ident, float(lat), float(lon), name, country))
        self.running, self.state = False, {"slot": "", "told": "", "places": {}}
        try:
            with open(self.path) as f:
                self.state.update(json.load(f))
        except (OSError, ValueError):
            pass
        self.places = self.state["places"]

    def save(self):
        with open(self.path + ".new", "w") as f:
            json.dump(self.state, f)
        os.replace(self.path + ".new", self.path)

    def near(self, place):
        return [b for b in self.known if distance(place, b[2:4])[0] <= REACH]

    def who(self, khz, ident, place):
        """The nearest beacon with this ident and frequency."""
        found = [(distance(place, b[2:4]), b) for b in self.known if b[0] == khz and b[1] == ident] if place else []
        if not found:
            return {}
        (km, way), b = min(found, key=lambda f: f[0][0])
        return {"place": b[4], "country": b[5], "km": round(km), "way": way}

    def slot(self, now=None):
        """The name of the listening time it is now, or nothing."""
        t = time.localtime(now or time.time())
        return time.strftime("%Y-%m-%d ", t) + str(t.tm_hour) if t.tm_hour in HOURS and t.tm_min < 45 else ""

    def night(self, now=None):
        """Start and end of the night that is on, or of the one before."""
        now = now or time.time()
        t = time.localtime(now)
        start = time.mktime((t.tm_year, t.tm_mon, t.tm_mday - (0 if t.tm_hour >= 19 else 1), 19, 0, 0, 0, 0, -1))
        return start, start + 14 * 3600

    def summary(self, names, place):
        """One line for the morning, or nothing."""
        since, until = self.night()
        heard, runs = self.history.beacons(names, since, until)
        heard = [b for b in heard if b["certain"]]
        if not any(r["worked"] for r in runs.values()):
            return ""
        for b in heard:
            b.update(self.who(b["khz"], b["ident"], place))
        text = "Heard %d beacon%s last night" % (len(heard), "" if len(heard) == 1 else "s")
        far = max(heard, key=lambda b: b.get("km", 0), default=None)
        if far and far.get("km"):
            miles = min(self.known, key=lambda b: distance(place, b[2:4])[0])[5] == "US"
            text += ". Farthest: %s, %s, %s" % (far["ident"], far["place"], "%d miles" % round(far["km"] / 1.609) if miles else "%d km" % far["km"])
        new = [b["ident"] for b in heard if b["first"] >= since]
        if new and len(new) < len(heard):
            text += ". New: " + ", ".join(new[:6]) + (" and %d more" % (len(new) - 6) if len(new) > 6 else "")
        return text + "."
