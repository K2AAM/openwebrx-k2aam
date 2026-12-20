"""Loop control behaviour against a fake loopctl HTTP controller; clients are faked."""
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from owrx import loop_control as lc


class FakeController(BaseHTTPRequestHandler):
    mode = 'A'
    token = ''
    posts = []
    remote = True

    def _reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(data)

    def _state(self, error=None):
        body = {'mode': FakeController.mode, 'rssi': -61, 'remote': FakeController.remote, 'write_configured': True,
                'modes': [{'value': m, 'label': m} for m in ('vert', 'A', 'B', 'AB')]}
        if error:
            body['error'] = error
        return body

    def do_GET(self):
        self._reply(200, self._state())

    def do_POST(self):
        if FakeController.token and self.headers.get('X-Token') != FakeController.token:
            return self._reply(401, self._state('token required'))
        q = parse_qs(urlparse(self.path).query)
        FakeController.mode = q['set'][0]
        FakeController.posts.append(FakeController.mode)
        self._reply(200, self._state())

    def log_message(self, *args):
        pass


class Client:
    def __init__(self, magic='', sdr_id='rspdx'):
        self.stack, self.sent = {'magic_key': magic}, []
        self.sdr = type('S', (), {'getId': lambda s: sdr_id})()

    def send(self, message): self.sent.append(message)
    def last(self): return self.sent[-1]['value']


class LoopControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(('127.0.0.1', 0), FakeController)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = 'http://127.0.0.1:%d' % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / 'loop-controller.json'
        self.original = lc.CONFIG_PATH
        lc.CONFIG_PATH = self.path
        self.addCleanup(setattr, lc, 'CONFIG_PATH', self.original)
        lc._cache.update({'state': None, 'at': 0.0, 'last_change': float('-inf'),
                          'error': None, 'error_at': float('-inf')})
        FakeController.mode, FakeController.token, FakeController.posts, FakeController.remote = 'A', '', [], True
        lc._cache['identity'] = None
        lc._admin_locked = False
        lc._listeners.clear()
        self.client = Client()

    def configure(self, **extra):
        cfg = dict({'url': self.url, 'access': 'public', 'cooldown': 0}, **extra)
        self.path.write_text(json.dumps(cfg))

    def get(self, client=None):
        client = client or self.client
        lc.handle_loop_message(client, {'type': 'getloopmode'})
        return client.last()

    def set(self, mode, client=None, **extra):
        client = client or self.client
        lc.handle_loop_message(client, {'type': 'setloopmode', 'params': dict({'mode': mode}, **extra)})
        return client.last()

    def test_unconfigured_is_not_supported(self):
        self.assertFalse(self.get()['supported'])

    def test_get_reports_controller_state(self):
        self.configure()
        state = self.get()
        self.assertTrue(state['supported'] and state['ready'])
        self.assertEqual(state['selected'], 'A')
        self.assertEqual([m['value'] for m in state['modes']], ['vert', 'A', 'B', 'AB'])

    def test_set_switches_and_broadcasts(self):
        self.configure()
        other = Client()
        self.get(other)
        state = self.set('AB')
        self.assertEqual(state['selected'], 'AB')
        self.assertEqual(FakeController.posts, ['AB'])
        self.assertEqual(other.last()['selected'], 'AB')

    def test_unknown_mode_rejected(self):
        self.configure()
        self.assertIn('does not exist', self.set('C')['error'])
        self.assertEqual(FakeController.posts, [])

    def test_cooldown(self):
        self.configure(cooldown=60)
        self.set('B')
        self.assertIn('Wait', self.set('vert')['error'])
        self.assertEqual(FakeController.posts, ['B'])

    def test_key_access(self):
        self.configure(access='key')
        self.assertIn('Magic Key', self.set('B')['error'])
        self.assertEqual(self.set('B', Client(magic='s3cret'), key='s3cret')['selected'], 'B')

    def test_token_forwarded(self):
        FakeController.token = 'tok'
        self.configure(token='tok')
        self.assertEqual(self.set('vert')['selected'], 'vert')
        self.configure(token='wrong')
        self.assertIn('token', self.set('A')['error'])

    def test_sdr_ids_restrict_visibility(self):
        self.configure(sdr_ids=['other'])
        self.assertFalse(self.get()['supported'])
        self.configure(sdr_ids=['rspdx'])
        self.assertTrue(self.get()['supported'])

    def test_controller_down(self):
        self.configure(url='http://127.0.0.1:1')
        state = self.get()
        self.assertTrue(state['supported'])
        self.assertFalse(state['ready'])
        self.assertIn('not reachable', state['error'])

    def test_controller_down_is_not_retried_by_every_poll(self):
        self.configure(url='http://127.0.0.1:1')
        calls = []
        real = lc._request
        lc._request = lambda *a, **k: calls.append(1) or real(*a, **k)
        self.addCleanup(setattr, lc, '_request', real)
        for _ in range(5):
            self.assertIn('not reachable', self.get(Client())['error'])
        self.assertEqual(len(calls), 1)

    def test_recovers_after_error_ttl(self):
        self.configure(url='http://127.0.0.1:1')
        self.get()
        self.configure()
        lc._cache['error_at'] -= lc.ERROR_TTL
        state = self.get()
        self.assertTrue(state['ready'])
        self.assertNotIn('error', state)


    def test_same_mode_no_post(self):
        self.configure()
        self.assertEqual(self.set('A')['selected'],'A')
        self.assertEqual(FakeController.posts,[])

    def test_local_override(self):
        self.configure()
        FakeController.remote=False
        state=self.get()
        self.assertTrue(state['ready'])
        self.assertFalse(state['remote'])
        self.assertIsNone(state['selected'])
        self.assertIn('LOCAL',self.set('B')['error'])
        self.assertEqual(FakeController.posts,[])

    def test_broadcast_after_sdr_change(self):
        self.configure(sdr_ids=['rspdx'])
        other=Client()
        self.get(other)
        other.sdr=type('S',(),{'getId':lambda s:'other'})()
        self.set('B')
        self.assertFalse(other.last()['supported'])

    def test_admin_lock(self):
        self.configure()
        admin=Client(magic='s3cret')
        lc.handle_loop_message(admin,{'type':'setlooplock','params':{'locked':True,'key':'wrong'}})
        self.assertIn('Magic Key',admin.last()['error'])
        lc.handle_loop_message(admin,{'type':'setlooplock','params':{'locked':True,'key':'s3cret'}})
        self.assertTrue(admin.last()['locked'])
        self.assertIn('locked',self.set('B')['error'])
        lc.handle_loop_message(admin,{'type':'setlooplock','params':{'locked':False,'key':'s3cret'}})
        self.assertFalse(admin.last()['locked'])
        self.assertEqual(self.set('B')['selected'],'B')

    def test_config_identity_invalidates_cache(self):
        self.configure()
        self.get()
        self.configure(url='http://127.0.0.1:1')
        self.assertFalse(self.get()['ready'])

    def test_stale_last_commanded_not_selected(self):
        self.configure()
        self.get()
        lc._cache['at']-=lc.STATE_TTL
        original=lc._request
        def fail(*a,**kw): raise lc.LoopError('offline',offline=True)
        lc._request=fail
        self.addCleanup(setattr,lc,'_request',original)
        state=self.get()
        self.assertFalse(state['ready'])
        self.assertTrue(state['stale'])
        self.assertIsNone(state['selected'])
        self.assertEqual(state['last_commanded'],'A')

    def test_invalid_cooldown(self):
        self.configure(cooldown=float('nan'))
        self.assertFalse(self.get()['supported'])

    def test_request_id_ack_only_origin(self):
        self.configure()
        other=Client()
        self.get(other)
        self.set('B',request_id='req-1')
        self.assertEqual(self.client.sent[-1]['request_id'],'req-1')
        self.assertNotIn('request_id',other.sent[-1])

if __name__ == '__main__':
    unittest.main()
