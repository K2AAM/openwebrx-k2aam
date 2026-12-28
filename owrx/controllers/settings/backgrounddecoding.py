from owrx.controllers.settings import SettingsFormController
from owrx.form.section import Section
from owrx.form.input import CheckboxInput, ServicesCheckboxInput, TextInput, MultiCheckboxInput, Option, NumberInput
from owrx.breadcrumb import Breadcrumb, BreadcrumbItem
from owrx.controllers.settings import SettingsBreadcrumb
from owrx.faxconfig import parse_fax_frequencies
from owrx.faxschedule import STATIONS, parse_custom_windows
from owrx.form.input.validator import Validator, RangeValidator
from owrx.form.error import ValidationError


class FaxFrequenciesValidator(Validator):
    def validate(self, key, value):
        try:
            parse_fax_frequencies(value)
        except ValueError as e:
            raise ValidationError(key, str(e)) from e


class FaxWindowsValidator(Validator):
    def validate(self, key, value):
        try:
            parse_custom_windows(value)
        except ValueError as e:
            raise ValidationError(key, str(e)) from e


class BackgroundDecodingController(SettingsFormController):
    def getTitle(self):
        return "Background decoding"

    def get_breadcrumb(self) -> Breadcrumb:
        return SettingsBreadcrumb().append(BreadcrumbItem("Background decoding", "settings/backgrounddecoding"))

    def getSections(self):
        return [
            Section(
                "Background decoding",
                CheckboxInput(
                    "services_enabled",
                    "Enable background decoding services",
                ),
                ServicesCheckboxInput("services_decoders", "Enabled services"),
                TextInput(
                    "fax_service_frequencies",
                    "Continuous fax USB dial frequencies (kHz)",
                    infotext="Comma- or space-separated USB dial frequencies, e.g. 4233.1, 6338.6, 9108.1. "
                    "Use dial frequencies (normally 1.9 kHz below the published assigned frequency). "
                    "Requires the Fax service above and a profile covering the entire USB passband. "
                    "Leave blank for scheduled recording only (except fax channels in your bandplan).",
                    validator=FaxFrequenciesValidator(),
                ),
            ),
            Section(
                "Weather fax broadcast scheduler",
                CheckboxInput(
                    "fax_schedule_enabled",
                    "Enable scheduled weather fax decoding",
                    infotext="Also enable background decoding and the Fax service above. Only in-range "
                    "channels on running SDR profiles are started; the scheduler never retunes a receiver.",
                ),
                MultiCheckboxInput(
                    "fax_schedule_stations",
                    "Station presets",
                    [Option(key, station["label"]) for key, station in STATIONS.items()],
                    infotext="Daily UTC broadcast blocks based on "
                    '<a href="https://www.weather.gov/media/marine/rfax.pdf" target="_blank" '
                    'rel="noopener">NOAA worldwide schedules</a> and DWD published schedules. '
                    "Times are estimates, not live transmitter status. Frequencies shown are USB dial values. "
                    "Additional stations are optional; select only the ones you want to monitor.",
                ),
                TextInput(
                    "fax_schedule_allowlist",
                    "Limit scheduled USB dial frequencies (kHz)",
                    infotext="Optional: e.g. 6338.6, 9108.1. Leave blank to monitor every selected "
                    "station frequency within the running SDR profile.",
                    validator=FaxFrequenciesValidator(),
                ),
                TextInput(
                    "fax_schedule_custom",
                    "Additional broadcast windows (UTC)",
                    infotext="Semicolon-separated USB dial kHz and start–last chart start (HHMM-HHMM), "
                    "e.g. 6338.6 0230-0452; 9108.1 2350-0030. Overnight windows are supported.",
                    validator=FaxWindowsValidator(),
                ),
                NumberInput(
                    "fax_schedule_lead", "Start before broadcast", append="min",
                    validator=RangeValidator(1, 15),
                ),
                NumberInput(
                    "fax_schedule_tail", "Continue after last chart starts", append="min",
                    infotext="Allow the final chart to complete and tolerate schedule drift.",
                    validator=RangeValidator(1, 60),
                ),
            ),
        ]
