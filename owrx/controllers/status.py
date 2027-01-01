from .receiverid import ReceiverIdController
from owrx.version import openwebrx_version
from owrx.sdr import SdrService
from owrx.client import ClientRegistry
from owrx.config import Config
from owrx.jsons import Encoder
import json

import logging

logger = logging.getLogger(__name__)


class StatusController(ReceiverIdController):
    def getProfileStats(self, profile):
        return {
            "name": profile["name"],
            "center_freq": profile["center_freq"],
            "sample_rate": profile["samp_rate"],
        }

    def getReceiverStats(self, receiver):
        stats = {
            "name": receiver.getName(),
            # TODO would be better to have types from the config here
            "type": type(receiver).__name__,
            "profiles": [self.getProfileStats(p) for p in receiver.getProfiles().values()],
        }
        try:
            # which profile is on, for the K2AAM Fleet page
            stats["active_profile"] = receiver.getProfileName()
            stats["running"] = receiver.isAvailable()
            people = [c for c in self.getListeners() if getattr(c, "sdr", None) is receiver]
            stats["listeners"] = len(people)
            stats["modes"] = {}
            for mode in map(self.getMode, people):
                stats["modes"][mode] = stats["modes"].get(mode, 0) + 1
        except Exception:
            logger.exception("could not tell the state of %s", receiver.getName())
        try:
            from owrx.service import Services
            scheduler = Services.schedulers.get(receiver.getId())
            # The last selection can predate a listener joining or a day/night boundary.
            schedule = scheduler.schedule if scheduler and scheduler.source is receiver else None
            entry = schedule.getCurrentEntry() if schedule else None
            stats["active_profile_id"] = receiver.getProfileId()
            if entry is not None:
                target = entry.getProfile()
                profiles = receiver.getProfiles()
                stats["scheduled_profile_id"] = target
                if target in profiles:
                    stats["scheduled_profile"] = profiles[target]["name"]
        except Exception:
            logger.debug("Schedule unavailable for %s", receiver.getName(), exc_info=True)
        return stats

    def getListeners(self):
        return [c for c in ClientRegistry.getSharedInstance().clients.copy()
                if not getattr(getattr(c, "conn", None), "k2aam_tool", False)]

    def getMode(self, client):
        dsp = getattr(client, "dsp", None)
        for key in ("secondary_mod", "mod"):
            if dsp is not None and key in dsp.props and dsp.props[key]:
                return str(dsp.props[key])
        return "?"

    def indexAction(self):
        pm = Config.get()
        status = {
            "receiver": {
                "name": pm["receiver_name"],
                "admin": pm["receiver_admin"],
                "gps": pm["receiver_gps"],
                "asl": pm["receiver_asl"],
                "location": pm["receiver_location"],
            },
            "max_clients": pm["max_clients"],
            "version": openwebrx_version,
            "sdrs": [self.getReceiverStats(r) for r in SdrService.getActiveSources().values()],
            "listeners": len(self.getListeners()),
            "failed": [s.getName() for s in SdrService.getAllSources().values() if s.isEnabled() and s.isFailed()],
        }
        self.send_response(json.dumps(status, cls=Encoder), content_type="application/json")
