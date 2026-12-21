"""Antenna switcher behaviour against the real OWRX property stack; SDR and clients are faked."""
import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from owrx import antenna_switcher as switcher
from owrx.property import PropertyLayer, PropertyStack


class Source:
    def __init__(self, driver='sdrplay'):
        self.profile = PropertyLayer(antenna='Antenna A')
        self.props = PropertyStack()
        self.props.addLayer(0, self.profile)
        self.driver, self.clients = driver, []
        self.monitor = self.controlSocket = object()

    def getId(self): return 'rspdx'
    def getDriver(self): return self.driver
    def getProps(self): return self.props
    def isEnabled(self): return True
    def isFailed(self): return False


class Client:
    def __init__(self, source, magic=''):
        self.sdr, self.stack, self.sent = source, {'magic_key': magic}, []
        source.clients.append(self)

    def send(self, message): self.sent.append(message)
    def last(self): return self.sent[-1]['value']


class SwitcherTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / 'antenna-switcher.json'
        self.original = switcher.CONFIG_PATH
        switcher.CONFIG_PATH = self.path
        self.addCleanup(setattr, switcher, 'CONFIG_PATH', self.original)
        self.source = Source()
        self.client = Client(self.source)

    def configure(self, access='public', ports=('A', 'C'), device='rspdx'):
        self.path.write_text(json.dumps({'access': access, 'devices': {device: {'antennas': [
            {'value': 'Antenna ' + p, 'label': p + ' port'} for p in ports]}}}))

    def set(self, antenna, client=None, **extra):
        client = client or self.client
        params = dict({'sdr_id': 'rspdx', 'antenna': antenna}, **extra)
        switcher.handle_antenna_message(client, {'type': 'setantenna', 'params': params})
        return client.last()

    def get(self):
        switcher.handle_antenna_message(self.client, {'type': 'getantenna'})
        return self.client.last()

    def test_missing_config_is_quietly_unsupported(self):
        with self.assertNoLogs(switcher._log, logging.WARNING):
            state = self.get()
        self.assertEqual(state, {'supported': False, 'sdr_id': 'rspdx'})

    def test_damaged_config_reports_an_error(self):
        self.path.write_text('{not json')
        with self.assertLogs(switcher._log, logging.WARNING):
            state = self.get()
        self.assertFalse(state['supported'])
        self.assertIn('configuration', state['error'])

    def test_unlisted_device_and_other_drivers_are_unsupported(self):
        self.configure(device='another')
        self.assertFalse(self.get()['supported'])
        self.configure()
        self.source.driver = 'sddc'
        self.assertFalse(self.get()['supported'])
        self.assertIn('not enabled', self.set('Antenna C')['error'])

    def test_selection_overrides_profile_without_editing_it(self):
        self.configure()
        state = self.get()
        self.assertEqual((state['selected'], state['held']), ('Antenna A', False))
        other = Client(self.source)
        state = self.set('Antenna C')
        self.assertEqual((state['selected'], state['held']), ('Antenna C', True))
        self.assertEqual(self.source.props['antenna'], 'Antenna C')
        self.assertEqual(self.source.profile['antenna'], 'Antenna A')
        self.assertEqual(other.last()['selected'], 'Antenna C')

    def test_rejects_ports_that_are_not_enabled_and_stale_receivers(self):
        self.configure()
        self.assertIn('not enabled', self.set('Antenna B')['error'])
        self.assertIn('receiver changed', self.set('Antenna C', sdr_id='old')['error'])
        self.assertEqual(self.source.props['antenna'], 'Antenna A')

    def test_cooldown_between_changes(self):
        self.configure()
        self.set('Antenna C')
        self.assertIn('two seconds', self.set('Antenna A')['error'])
        self.assertEqual(self.source.props['antenna'], 'Antenna C')

    def test_key_access_requires_the_magic_key(self):
        self.configure(access='key')
        self.assertIn('Magic Key', self.set('Antenna C')['error'])
        keyed = Client(self.source, magic='secret')
        self.assertIn('Magic Key', self.set('Antenna C', keyed, key='wrong')['error'])
        self.assertEqual(self.set('Antenna C', keyed, key='secret')['selected'], 'Antenna C')

    def test_stopped_sdr_is_not_switched(self):
        self.configure()
        self.source.monitor = None
        self.assertIn('not running', self.set('Antenna C')['error'])


class LabelSettingTests(SwitcherTests):
    """Labels set in the SDR device settings (web admin) instead of the JSON file."""

    def label(self, text):
        self.source.props.addLayer(1, PropertyLayer(antenna_labels=text))

    def test_labels_in_settings_enable_the_switcher_without_a_file(self):
        self.label('Loop, Longwire, Dummy load')
        state = self.get()
        self.assertTrue(state['supported'])
        self.assertEqual(state['antennas'], [
            {'value': 'Antenna A', 'label': 'Loop'},
            {'value': 'Antenna B', 'label': 'Longwire'},
            {'value': 'Antenna C', 'label': 'Dummy load'}])
        self.assertEqual(self.set('Antenna B')['selected'], 'Antenna B')

    def test_an_empty_name_hides_that_port(self):
        self.label('Loop,,Longwire')
        state = self.get()
        self.assertEqual([a['value'] for a in state['antennas']], ['Antenna A', 'Antenna C'])
        self.assertIn('error', self.set('Antenna B'))

    def test_settings_win_over_the_file_and_the_file_still_sets_access(self):
        self.configure(access='key', ports=('A', 'B', 'C'))
        self.label('Only this')
        state = self.get()
        self.assertEqual(state['antennas'], [{'value': 'Antenna A', 'label': 'Only this'}])
        self.assertEqual(state['access'], 'key')

    def test_blank_setting_falls_back_to_the_file(self):
        self.configure(ports=('A', 'C'))
        self.label('  ')
        self.assertEqual([a['label'] for a in self.get()['antennas']], ['A port', 'C port'])

    def test_labels_never_enable_another_driver(self):
        self.source.driver = 'rtl_sdr'
        self.label('Loop')
        self.assertFalse(self.get()['supported'])

    def test_label_parsing(self):
        parse = switcher.labels_to_antennas
        self.assertEqual(parse('A1'), [{'value': 'Antenna A', 'label': 'A1'}])
        self.assertEqual(parse(',,'), [])
        self.assertEqual(parse('x, y,'), parse('x,y'))
        with self.assertRaises(ValueError): parse('a,b,c,d')
        with self.assertRaises(ValueError): parse('x' * 81)


class LabelFormTests(unittest.TestCase):
    """The setting as the web admin form sees it, with the real form classes."""

    @classmethod
    def setUpClass(cls):
        # the device form asks which decoders are installed, which needs the core config loaded
        from owrx.config.core import CoreConfig
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        conf = Path(cls.tmp.name) / 'openwebrx.conf'
        conf.write_text('[core]\ndata_directory = {0}\ntemporary_directory = {0}\n'.format(cls.tmp.name))
        CoreConfig.load(conf)

    def setUp(self):
        from owrx.source.sdrplay import SdrplayDeviceDescription
        self.description = SdrplayDeviceDescription()
        self.input = [i for i in self.description.getDeviceInputs() if i.id == 'antenna_labels'][0]

    def test_it_is_an_optional_device_setting_and_not_a_profile_setting(self):
        self.assertIn('antenna_labels', self.description.getDeviceOptionalKeys())
        self.assertNotIn('antenna_labels', self.description.getProfileOptionalKeys())
        self.assertNotIn('antenna_labels', [i.id for i in self.description.getProfileInputs()])

    def test_form_round_trip(self):
        self.assertEqual(self.input.parse({'antenna_labels': [' Loop ,, Longwire ']}),
                         {'antenna_labels': 'Loop ,, Longwire'})
        html = self.input.render({'antenna_labels': 'Loop,,Longwire'}, {})
        self.assertIn('value="Loop,,Longwire"', html)
        self.assertIn('Antenna button labels', html)

    def test_form_rejects_bad_values(self):
        from owrx.form.error import ValidationError
        for bad in ('a,b,c,d', ',,', 'x' * 81):
            with self.assertRaises(ValidationError, msg=bad):
                self.input.validate(self.input.parse({'antenna_labels': [bad]}))
        self.input.validate(self.input.parse({'antenna_labels': ['Loop,,Longwire']}))

    def test_the_driver_is_never_told_about_labels(self):
        from owrx.source.sdrplay import SdrplaySource
        source = SdrplaySource.__new__(SdrplaySource)
        source.commandMapper = None
        names = source.getEventNames()
        self.assertIn('antenna', names)
        self.assertNotIn('antenna_labels', names)


if __name__ == '__main__':
    unittest.main()
