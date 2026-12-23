"""Second copies of the backups, and somebody who watches this machine, on two of the other receivers."""
import hashlib
import json
import os
import time

HELPERS = 2         # how many receivers help
EVERY = 3600


class Mirror:
    def __init__(self, home, backups, ask, fetch):
        """ask(receiver, word, stdin=None, **more) -> (answer, error); fetch(receiver, name, file) -> bytes"""
        self.home, self.backups, self.ask, self.fetch = home, backups, ask, fetch
        self.state = {}         # helper -> {at, plan, error, copies}
        try:
            with open(home + "/mirror.json") as f:
                self.met = set(json.load(f))
        except (OSError, ValueError):
            self.met = set()    # helpers whose copies have been looked at once

    def mine(self):
        """Every backup here: name -> files."""
        return {name: [f["file"] for f in self.backups.files(name)]
                for name in sorted(os.listdir(self.backups.home)) if self.backups.files(name)}

    def step(self, helper, rank, plan, changed, copies=True):
        """Bring one helper up to date. plan: what it needs to raise the alarm for us."""
        one = self.state.setdefault(helper["name"], {"at": 0, "plan": "", "error": "", "copies": 0})
        plan = dict(plan, wait=600 + 300 * rank)
        mark = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
        if one["plan"] != mark:
            answer, error = self.ask(helper, "guard", stdin=json.dumps(plan).encode())
            one["error"] = error or ("" if answer.get("ok") else str(answer.get("error")))
            if one["error"]:
                return
            one["plan"] = mark
        if not copies or time.time() - one["at"] < EVERY and not changed:
            return
        kept, error = self.ask(helper, "kept")
        if error:
            one["error"] = error
            return
        if helper["name"] not in self.met:
            # A new control machine finds the copies of the old one, before it says which ones to keep
            for name, files in kept.items():
                for file in files:
                    if file not in [f["file"] for f in self.backups.files(name)]:
                        self.backups.adopt(name, file, self.fetch(helper, name, file))
            self.met.add(helper["name"])
            with open(self.home + "/mirror.new", "w") as f:
                json.dump(sorted(self.met), f)
            os.replace(self.home + "/mirror.new", self.home + "/mirror.json")
        mine = self.mine()
        for name, files in mine.items():
            for file in files:
                if file not in kept.get(name, []):
                    answer, error = self.ask(helper, "keep", stdin=self.backups.read(name, file), name=name, file=file)
                    if error or not answer.get("ok"):
                        one["error"] = error or answer.get("error")
                        return
        answer, error = self.ask(helper, "keep-only", files=mine)
        one.update(error=error or "", at=time.time() if not error else one["at"], copies=sum(map(len, mine.values())))

    def forget(self, name):
        self.state.pop(name, None)

    def about(self):
        return {name: {k: one[k] for k in ("at", "error", "copies")} for name, one in self.state.items()}
