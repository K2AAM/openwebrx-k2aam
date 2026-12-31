"""Daily UTC weather fax broadcast windows and per-source decoder reconciliation.

Station times are published first/last chart start times, not exact RF sign-off
times. Padding is applied to keep the decoder on through the last chart.
Schedule sources checked 2026-12-28:
https://www.weather.gov/marine/uscg_broadcasts
https://www.weather.gov/media/marine/rfax.pdf (worldwide; Northwood and existing US presets)
https://www.weather.gov/marine/faq (USB tuning convention)
https://ocean.weather.gov/shtml/pacsch.php (Point Reyes)
https://ocean.weather.gov/shtml/AKpacsch.php (Kodiak)
https://tgftp.nws.noaa.gov/fax/hfhi.txt (Honolulu)
https://www.dwd.de/EN/specialusers/shipping/broadcast_en/broadcast_fax_052023_summer.pdf
(Pinneberg; conservative blocks also cover the NOAA worldwide edition).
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
    "NMC": {
        "label": "NMC Point Reyes — 4344.1, 8680.1, 12784.1, 17149.3, 22525.1 kHz",
        "windows": (
            ((4344100, 8680100, 12784100, 17149300), "0140", "0408"),
            ((4344100, 8680100, 12784100, 17149300), "0655", "1009"),
            ((4344100, 8680100, 12784100, 17149300), "1120", "1228"),
            ((4344100, 8680100, 12784100, 17149300), "1400", "1608"),
            # The detailed schedule begins at 1820; 22527 kHz assigned joins at 1840.
            ((8680100, 12784100, 17149300), "1820", "2214"),
            ((22525100,), "1840", "2214"),
            ((8680100, 12784100, 17149300, 22525100), "2320", "2356"),
        ),
    },
    "NOJ": {
        "label": "NOJ Kodiak — 2052.1, 4296.1, 8457.1, 12410.6 kHz",
        "windows": (
            ((2052100, 4296100, 8457100, 12410600), "0340", "0558"),
            ((2052100, 4296100, 8457100, 12410600), "0950", "1159"),
            ((2052100, 4296100, 8457100, 12410600), "1540", "1808"),
            ((2052100, 4296100, 8457100, 12410600), "2150", "0018"),
        ),
    },
    "KVM70": {
        "label": "KVM70 Honolulu — 9980.6, 11088.1, 16133.1 kHz",
        "windows": (
            ((9980600, 11088100), "0519", "1556"),
            ((11088100, 16133100), "1719", "0356"),
        ),
    },
    "DWD": {
        "label": "DWD Pinneberg (DDH3/DDK3/DDK6) — 3853.1, 7878.1, 13880.6 kHz",
        "windows": (
            # Allow for seasonal/special products and the differing published editions.
            ((3853100, 7878100, 13880600), "0430", "0525"),
            ((3853100, 7878100, 13880600), "0638", "1144"),
            ((3853100, 7878100, 13880600), "1236", "1540"),
            ((3853100, 7878100, 13880600), "1636", "1636"),
            ((3853100, 7878100, 13880600), "1800", "1939"),
            ((3853100, 7878100, 13880600), "2035", "2240"),
        ),
    },
    "GYA": {
        "label": "GYA Northwood — 2616.6, 4608.1, 8038.1, 11084.6 kHz",
        "windows": (
            # 8040 kHz assigned is an alternative, not guaranteed simultaneous.
            ((4608100, 8038100), "0000", "2348"),
            ((2616600,), "2200", "0448"),
            ((11084600,), "0600", "1948"),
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


def _covered_windows(config, frequency_range, low_cut, high_cut, continuous):
    """Configured windows inside the running SDR's complete passband."""
    if not config["fax_schedule_enabled"]:
        return []
    windows = station_windows(config["fax_schedule_stations"])
    windows += parse_custom_windows(config["fax_schedule_custom"])
    allowed = set(parse_fax_frequencies(config["fax_schedule_allowlist"]))
    low, high = frequency_range
    return [
        window for window in windows
        if (not allowed or window.frequency in allowed)
        and window.frequency not in continuous
        and low <= window.frequency
        and window.frequency + low_cut >= low
        and window.frequency + high_cut <= high
    ]


def scheduled_frequencies(config, now, frequency_range, low_cut, high_cut, continuous=()):
    """Return unique active dial Hz in the running SDR's complete passband."""
    windows = _covered_windows(config, frequency_range, low_cut, high_cut, continuous)
    if not windows:
        return set()
    lead = config["fax_schedule_lead"]
    tail = config["fax_schedule_tail"]
    if type(lead) is not int or not 1 <= lead <= 15 or type(tail) is not int or not 1 <= tail <= 60:
        raise ValueError("Lead must be 1–15 minutes and tail 1–60 minutes.")
    if now.tzinfo is None:
        raise ValueError("The broadcast schedule requires a timezone-aware time.")
    now = now.astimezone(timezone.utc)
    second = now.hour * 3600 + now.minute * 60 + now.second
    return {window.frequency for window in windows if window.contains(second, lead, tail)}


def fax_groups(config, frequency_range, low_cut, high_cut, max_span, continuous=()):
    """Map each configured dial Hz to the (lowest, highest) dial of its group.

    Uses every configured frequency whatever the time of day, so a group keeps
    its shape while the decoders in it come and go.
    """
    windows = _covered_windows(config, frequency_range, low_cut, high_cut, continuous)
    groups = []
    for frequency in sorted({window.frequency for window in windows}):
        if groups and frequency - groups[-1][0] <= max_span:
            groups[-1].append(frequency)
        else:
            groups.append([frequency])
    return {frequency: (group[0], group[-1]) for group in groups for frequency in group}


class ScheduledFaxServices:
    """Keep unchanged channels running across overlapping broadcast windows.

    The caller serializes operations and owns the source lifecycle and timer.
    """

    def __init__(self, start_service, release_service=lambda frequency: None):
        self.start_service = start_service
        # Called once a decoder is stopped, or could not be started.
        self.release_service = release_service
        self.services = {}

    def reconcile(self, frequencies):
        for freq in sorted(self.services.keys() - frequencies):
            service = self.services.pop(freq)
            try:
                service.stop()
                logger.info("Scheduled fax decoder stopped at %d Hz", freq)
            except Exception:
                logger.exception("Error stopping scheduled fax at %d Hz", freq)
            self._release(freq)
        for freq in sorted(frequencies - self.services.keys()):
            service = None
            try:
                service = self.start_service(freq)
                if service is not None:
                    self.services[freq] = service
                    logger.info("Scheduled fax decoder started at %d Hz", freq)
            except Exception:
                # The next poll retries this channel; other decoders continue.
                logger.exception("Error starting scheduled fax at %d Hz", freq)
            if service is None:
                self._release(freq)

    def _release(self, freq):
        try:
            self.release_service(freq)
        except Exception:
            logger.exception("Error releasing scheduled fax at %d Hz", freq)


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
