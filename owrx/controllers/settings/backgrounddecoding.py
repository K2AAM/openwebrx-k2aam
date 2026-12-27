from owrx.controllers.settings import SettingsFormController
from owrx.form.section import Section
from owrx.form.input import CheckboxInput, ServicesCheckboxInput, TextInput
from owrx.breadcrumb import Breadcrumb, BreadcrumbItem
from owrx.controllers.settings import SettingsBreadcrumb
from owrx.faxconfig import parse_fax_frequencies
from owrx.form.input.validator import Validator
from owrx.form.error import ValidationError


class FaxFrequenciesValidator(Validator):
    def validate(self, key, value):
        try:
            parse_fax_frequencies(value)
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
                    "Fax USB dial frequencies (kHz)",
                    infotext="Comma- or space-separated USB dial frequencies, e.g. 4235, 6340.5, 9110. "
                    "Use dial frequencies (normally 1.9 kHz below the published carrier). "
                    "Requires the Fax service above and a profile covering the entire USB passband. "
                    "Leave blank to use only any fax channels in your bandplan.",
                    validator=FaxFrequenciesValidator(),
                ),
            ),
        ]
