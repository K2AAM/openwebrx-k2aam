"""Read-only public Weather Fax gallery and versioned JSON API."""

from datetime import datetime, timezone
from html import escape
import json
import logging
from urllib.parse import urlencode

from owrx.config import Config
from owrx.controllers import Controller
from owrx.controllers.template import WebpageController
from owrx.faxschedule import STATIONS, broadcast_status
from owrx.weatherfax import WeatherFaxStore, archive_limits, utc_string

logger = logging.getLogger(__name__)


def query_filters(query):
    def value(key, default=None):
        return query.get(key, [default])[0]

    limit, offset = int(value("limit", 24)), int(value("offset", 0))
    if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
        raise ValueError("Invalid pagination")
    station, source = value("station"), value("source")
    frequency = value("frequency_hz")
    if station and station != "unknown" and station not in STATIONS:
        raise ValueError("Unknown station")
    if source and source not in ("scheduled", "continuous", "interactive"):
        raise ValueError("Unknown capture source")
    if frequency:
        frequency = int(frequency)
        if not 1 <= frequency <= 100000000000:
            raise ValueError("Invalid frequency")
    return dict(limit=limit, offset=offset, station=station or None,
                frequency=frequency or None, source=source or None)


def status_data(store, config, active_services, now=None):
    now = now or datetime.now(timezone.utc)
    active = [{"sdr": item["sdr"], "profile": item["band"], "frequency_hz": item["freq"],
               "source": "scheduled" if item["scheduled"] else "continuous"}
              for item in active_services if item["mode"] == "fax"]
    count, days, mib = archive_limits(config)
    scheduled = bool(config["fax_schedule_enabled"])
    background = bool(config["services_enabled"] and "fax" in config["services_decoders"])
    return {"api_version": 1, "utc": utc_string(now), "scheduler_enabled": scheduled,
            "background_enabled": background, "archive_enabled": bool(config["fax_archive_enabled"]),
            "limits": {"max_files": count, "max_age_days": days, "max_mib": mib},
            "archive": store.stats(now), "active_decoders": active,
            "windows": broadcast_status(config, now) if scheduled else []}


def active_services():
    # Native SDR dependencies are not needed by the archive itself.
    from owrx.service import Services
    return Services.listAll()


def add_links(result):
    for item in result["captures"]:
        item["image_path"] = "/api/weatherfax/v1/image/" + item["id"]
    result["api_version"] = 1
    return result


class WeatherFaxApiController(Controller):
    def reply(self, data, code=200):
        self.send_response(json.dumps(data), code=code, content_type="application/json",
                           headers={"Cache-Control": "no-store"})

    def indexAction(self):
        try:
            filters = query_filters(self.request.query)
        except (ValueError, TypeError, OverflowError):
            self.reply({"error": "Invalid filter or pagination"}, 400)
            return
        try:
            self.reply(add_links(WeatherFaxStore.current().list(**filters)))
        except Exception:
            logger.exception("Could not read weather fax archive")
            self.reply({"error": "Archive unavailable"}, 503)

    def status(self):
        try:
            self.reply(status_data(WeatherFaxStore.current(), Config.get(), active_services()))
        except Exception:
            logger.exception("Could not read weather fax status")
            self.reply({"error": "Status unavailable"}, 503)

    def image(self):
        capture_id = self.request.matches.group(1)
        try:
            result = WeatherFaxStore.current().image(capture_id)
        except Exception:
            logger.exception("Could not read weather fax image")
            self.reply({"error": "Archive unavailable"}, 503)
            return
        if result is None:
            self.reply({"error": "Capture not found"}, 404)
            return
        fmt, data = result
        if fmt not in ("png", "bmp"):
            self.reply({"error": "Unsupported stored image"}, 404)
            return
        self.send_response(data, content_type="image/" + fmt,
                           headers={"Cache-Control": "private, max-age=300",
                                    "X-Content-Type-Options": "nosniff"})


def esc(value):
    return escape(str(value), quote=True) if value is not None else ""


def card(item):
    image = "api/weatherfax/v1/image/" + item["id"]
    when = item["received_at"].replace("T", " ").replace("+00:00", " UTC")
    frequency = item["frequency_hz"] / 1000
    station = item["station_hint"] or "Unknown station"
    context = " · ".join(str(item[key]) for key in ("receiver", "sdr", "profile", "antenna") if item[key])
    completion = {"end_marker": "End marker", "length_limit": "Length limit",
                  "new_header": "New page", "retuned": "Retuned", "interrupted": "Interrupted"}
    filename = "FAX-" + item["received_at"][:19].replace(":", "").replace("-", "").replace("T", "-") + "-" + str(item["frequency_hz"]) + "." + item["format"]
    return (
        '<article class="fax-card"><a class="fax-preview" href="' + image +
        '" target="_blank" rel="noopener"><img loading="lazy" src="' + image + '" alt="Received weather fax"></a>'
        '<div class="fax-details"><div class="fax-title">' + esc(station) + ' <span>' + esc(f"{frequency:.3f}".rstrip("0").rstrip(".")) +
        ' kHz USB</span></div><div>' + esc(when) + '</div><div class="fax-muted">' + esc(context) +
        '</div><div class="fax-muted">' + esc(item["source"].capitalize()) + ' · IOC ' + esc(item["ioc"]) +
        ' · ' + esc(item["lpm"]) + ' LPM · ' + esc(item["width"]) + ' × ' + esc(item["height"]) +
        '</div><div class="fax-muted">' + esc(completion.get(item["completion"], item["completion"])) +
        ' · ' + esc(item["format"].upper()) + '</div><a class="fax-download" href="' + image +
        '" download="' + esc(filename) + '">Download chart</a></div></article>'
    )


def select_options(options, selected):
    return "".join('<option value="' + esc(value) + '"' + (" selected" if value == selected else "") +
                   ">" + esc(label) + "</option>" for value, label in options)


class WeatherFaxController(WebpageController):
    def indexAction(self):
        try:
            filters = query_filters(self.request.query)
        except (ValueError, TypeError, OverflowError):
            self.send_response("Invalid weather fax filter", code=400, content_type="text/plain")
            return
        try:
            result = WeatherFaxStore.current().list(**filters)
        except Exception:
            logger.exception("Could not render weather fax archive")
            self.send_response("Weather fax archive unavailable", code=503, content_type="text/plain")
            return
        rows = "".join(card(item) for item in result["captures"])
        if not rows:
            rows = '<p class="fax-empty">No matching charts yet. New saved weather faxes will appear here.</p>'
        total, offset, limit = result["total"], result["offset"], result["limit"]
        query = {k: v for k, v in (("station", filters["station"]), ("frequency_hz", filters["frequency"]),
                                     ("source", filters["source"]), ("limit", limit)) if v is not None}
        def page_link(label, start):
            return '<a href="weatherfax?' + esc(urlencode(dict(query, offset=start))) + '">' + label + '</a>'
        pages = (page_link("← Newer", max(0, offset-limit)) if offset else "") + (
            page_link("Older →", offset+limit) if offset+limit < total else "")
        self.serve_template("weatherfax.html", **dict(self.template_variables(), rows=rows, pages=pages,
            count=esc(f"{total} matching charts"), freq=esc(filters["frequency"]),
            station_options=select_options([("", "All stations")] +
                [(code, station["label"].split(" — ", 1)[0]) for code, station in STATIONS.items()] +
                [("unknown", "Unknown")], filters["station"] or ""),
            source_options=select_options([("", "All sources"), ("scheduled", "Scheduled"),
                                            ("continuous", "Continuous"), ("interactive", "Interactive")], filters["source"] or "")))
