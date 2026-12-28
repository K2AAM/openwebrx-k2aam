"""Daily UTC weather fax broadcast windows and per-source decoder reconciliation.

Station times are published first/last chart start times, not exact RF sign-off
times. Padding is applied to keep the decoder on through the last chart.
NOAA sources checked 2026-12-27:
https://www.weather.gov/marine/uscg_broadcasts
https://www.weather.gov/media/marine/rfax.pdf (Boston and New Orleans)
https://www.weather.gov/marine/faq (USB tuning convention)
"""

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re

from owrx.faxconfig import parse_fax_frequencies

logger = logging.getLogger(__name__)
DAY_SECONDS = 24 * 60 * 60

# Actual USB dial frequencies in Hz, i.e. assigned frequencies minus 1900 Hz.
# Do not subtract the offset again.
STATIONS = {
    "NMF": {
        "label": "NMF Boston — 4233.1, 6338.6, 9108.1, 12748.1 kHz",
        "windows": (
            ((4233100, 6338600, 9108100), "0230", "0452"),
            ((4233100, 6338600, 9108100), "0745", "1039"),
            ((6338600, 9108100, 12748100), "1400", "1600"),
            # Successive 1720/1900 slots are effectively continuous.
            ((6338600, 9108100, 12748100), "1720", "2239"),
        ),
    },
    "NMG": {
        "label": "NMG New Orleans — 4316, 8502, 12788, 17144.5 kHz",
        "windows": (
            ((4316000, 8502000, 12788000), "0000", "0245"),
            ((4316000, 8502000, 12788000), "0600", "0845"),
            ((4316000, 8502000, 12788000, 17144500), "1200", "1445"),
            ((4316000, 8502000, 12788000, 17144500), "1800", "2045"),
        ),
    },
}


def parse_time(value):
    if not re.fullmatch(r"[0-9]{4}", value):
        raise ValueError("Times must be UTC HHMM, e.g. 0230.")
    hour, minute = int(value[:2]), int(value[2:])
    if hour > 23 or minute > 59:
        raise ValueError("Times must be between 0000 and 2359 UTC.")
    return (hour * 60 + minute) * 60


@dataclass(frozen=True)
class FaxWindow:
    frequency: int
    start: int
    last: int

    def contains(self, second, lead_minutes, tail_minutes):
        # Circular seconds-of-day interval handles buffer crossing midnight
        # and custom slots that begin one day and end the following day.
        duration = (self.last - self.start) % DAY_SECONDS + (lead_minutes + tail_minutes) * 60
        if duration >= DAY_SECONDS:
            return True
        return (second - self.start + lead_minutes * 60) % DAY_SECONDS < duration


def parse_custom_windows(value):
    """Entries: '6338.6 0230-0452; 9108.1 2350-0030'."""
    if not isinstance(value, str):
        raise ValueError("Enter semicolon-separated fax broadcast windows.")
    windows = []
    for entry in re.split(r"[;\n]+", value.strip()):
        if not entry.strip():
            continue
        fields = entry.split()
        if len(fields) != 2 or not re.fullmatch(r"[0-9]{4}-[0-9]{4}", fields[1]):
            raise ValueError("Use dial-kHz HHMM-HHMM; for example 6338.6 0230-0452.")
        frequencies = parse_fax_frequencies(fields[0])
        if len(frequencies) != 1:
            raise ValueError("Enter one USB dial frequency per custom window.")
        start, last = map(parse_time, fields[1].split("-"))
        windows.append(FaxWindow(frequencies[0], start, last))
    return windows


def station_windows(stations):
    if not isinstance(stations, (list, tuple)):
        raise ValueError("Select station presets from the list.")
    return [
        FaxWindow(frequency, parse_time(start), parse_time(last))
        for station in stations if isinstance(station, str) and station in STATIONS
        for frequencies, start, last in STATIONS[station]["windows"]
        for frequency in frequencies
    ]


def scheduled_frequencies(config, now, frequency_range, low_cut, high_cut, continuous=()):
    """Return unique active dial Hz in the running SDR's complete passband."""
    if not config["fax_schedule_enabled"]:
        return set()
    windows = station_windows(config["fax_schedule_stations"])
    windows += parse_custom_windows(config["fax_schedule_custom"])
    allowed = set(parse_fax_frequencies(config["fax_schedule_allowlist"]))
    lead = config["fax_schedule_lead"]
    tail = config["fax_schedule_tail"]
    if type(lead) is not int or not 1 <= lead <= 15 or type(tail) is not int or not 1 <= tail <= 60:
        raise ValueError("Lead must be 1–15 minutes and tail 1–60 minutes.")
    if now.tzinfo is None:
        raise ValueError("The broadcast schedule requires a timezone-aware time.")
    now = now.astimezone(timezone.utc)
    second = now.hour * 3600 + now.minute * 60 + now.second
    low, high = frequency_range
    return {
        window.frequency for window in windows
        if (not allowed or window.frequency in allowed)
        and window.frequency not in continuous
        and low <= window.frequency
        and window.frequency + low_cut >= low
        and window.frequency + high_cut <= high
        and window.contains(second, lead, tail)
    }


class ScheduledFaxServices:
    """Keep unchanged channels running across overlapping broadcast windows.

    The caller serializes operations and owns the source lifecycle and timer.
    """

    def __init__(self, start_service):
        self.start_service = start_service
        self.services = {}

    def reconcile(self, frequencies):
        for freq in sorted(self.services.keys() - frequencies):
            service = self.services.pop(freq)
            try:
                service.stop()
                logger.info("Scheduled fax decoder stopped at %d Hz", freq)
            except Exception:
                logger.exception("Error stopping scheduled fax at %d Hz", freq)
        for freq in sorted(frequencies - self.services.keys()):
            try:
                service = self.start_service(freq)
                if service is not None:
                    self.services[freq] = service
                    logger.info("Scheduled fax decoder started at %d Hz", freq)
            except Exception:
                # The next poll retries this channel; other decoders continue.
                logger.exception("Error starting scheduled fax at %d Hz", freq)


def broadcast_status(config, now):
    """Upcoming/active UTC windows, independent of SDR coverage.

    Group equal windows so several parallel station frequencies are one row.
    These are expected broadcast windows, not confirmation of a received signal.
    """
    from datetime import timedelta

    now = now.astimezone(timezone.utc)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    allowed = set(parse_fax_frequencies(config["fax_schedule_allowlist"]))
    lead, tail = config["fax_schedule_lead"], config["fax_schedule_tail"]
    if type(lead) is not int or not 1 <= lead <= 15 or type(tail) is not int or not 1 <= tail <= 60:
        raise ValueError("Invalid broadcast padding")
    sources = [(code, station_windows([code])) for code in config["fax_schedule_stations"] if code in STATIONS]
    sources.append((None, parse_custom_windows(config["fax_schedule_custom"])))
    grouped = {}
    for station, windows in sources:
        for window in windows:
            if allowed and window.frequency not in allowed:
                continue
            for day in (-1, 0, 1):
                first = midnight + timedelta(days=day, seconds=window.start)
                end = first + timedelta(seconds=(window.last-window.start) % DAY_SECONDS, minutes=tail)
                start = first - timedelta(minutes=lead)
                if end <= now or start > now + timedelta(days=1):
                    continue
                key = (station, first, start, end)
                grouped.setdefault(key, set()).add(window.frequency)
    results = [{"station": station, "broadcast_at": first.isoformat(timespec="seconds"),
                "decoder_start": start.isoformat(timespec="seconds"), "decoder_end": end.isoformat(timespec="seconds"),
                "active": start <= now < end, "frequencies_hz": sorted(frequencies)}
               for (station, first, start, end), frequencies in sorted(grouped.items(),
                   key=lambda item: (item[0][2], item[0][0] or ""))]
    return results
