"""LZ1AQ AAA-1C loop mode control for OpenWebRX+.

Talks to a small Wi-Fi controller (contrib/loop/firmware) that drives the
control board's J102 inputs, and answers getloopmode/setloopmode receiver
WebSocket messages the same way owrx/antenna_switcher.py does for the RSPdx.

Nothing is shown until CONFIG_PATH exists; without it every request is
answered "not supported". See contrib/loop/README.md.
"""

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import weakref
from pathlib import Path

CONFIG_PATH = Path('/etc/openwebrx/loop-controller.json')
MODES = ('vert', 'A', 'B', 'AB')
DEFAULT_LABELS = {'vert': 'Vert', 'A': 'Loop A', 'B': 'Loop B', 'AB': 'A+B'}
STATE_TTL = 2.0          # seconds a fetched controller state is reused for polls
HTTP_TIMEOUT = 1.5       # seconds; the controller is on the LAN
ERROR_TTL = 10.0         # seconds a failed fetch is reused, so an offline controller doesn't stall every poll

_lock = threading.RLock()
_log = logging.getLogger(__name__)
_listeners = weakref.WeakSet()      # clients that asked at least once
_cache = {'state': None, 'at': 0.0, 'last_change': float('-inf'), 'error': None, 'error_at': float('-inf')}


class LoopError(Exception):
    pass


def _config():
    if not CONFIG_PATH.exists():
        return None
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
        if not isinstance(config, dict) or not isinstance(config.get('url'), str):
            raise ValueError('url is required')
        if config.get('access', 'public') not in ('public', 'key'):
            raise ValueError('access must be public or key')
        sdr_ids = config.get('sdr_ids')
        if sdr_ids is not None and not (isinstance(sdr_ids, list) and all(isinstance(s, str) for s in sdr_ids)):
            raise ValueError('sdr_ids must be a list of device ids')
        labels = config.get('labels', {})
        if not isinstance(labels, dict):
            raise ValueError('labels must be an object')
        return config
    except (OSError, ValueError) as exc:
        _log.warning('Cannot load loop controller configuration: %s', exc)
        raise LoopError('Loop controller configuration is unavailable.') from exc


def _applies(client, config):
    """Only clients on the SDR(s) the loop feeds see the buttons, if sdr_ids is set."""
    sdr_ids = config.get('sdr_ids')
    if not sdr_ids:
        return True
    source = getattr(client, 'sdr', None)
    return source is not None and source.getId() in sdr_ids


def _request(config, method, params=None):
    url = config['url'].rstrip('/') + '/mode'
    if params:
        url += '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, method=method)
    token = config.get('token')
    if token:
        req.add_header('X-Token', token)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            body = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode('utf-8'))
        except Exception:
            body = {}
        raise LoopError(body.get('error') or ('Controller refused the request (HTTP %d).' % exc.code)) from exc
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise LoopError('Loop controller is not reachable.') from exc
    if not isinstance(body, dict) or body.get('mode') is None:
        raise LoopError('Loop controller gave an unexpected answer.')
    return body


def _fetch(config, force=False):
    now = time.monotonic()
    if not force and _cache['state'] and now - _cache['at'] < STATE_TTL:
        return _cache['state']
    if not force and _cache['error'] and now - _cache['error_at'] < ERROR_TTL:
        raise LoopError(_cache['error'])
    try:
        body = _request(config, 'GET')
    except LoopError as exc:
        _cache['error'] = str(exc)
        _cache['error_at'] = time.monotonic()
        raise
    _cache['state'] = body
    _cache['at'] = now
    _cache['error'] = None
    return body


def _state(config, body=None, error=None):
    if config is None:
        return {'supported': False}
    labels = dict(DEFAULT_LABELS)
    labels.update({k: v for k, v in config.get('labels', {}).items() if k in MODES and isinstance(v, str)})
    state = {
        'supported': True,
        'modes': [{'value': m, 'label': labels[m]} for m in MODES],
        'selected': body.get('mode') if body else None,
        'ready': body is not None,
        'access': config.get('access', 'public'),
        'rssi': body.get('rssi') if body else None,
    }
    if error:
        state['error'] = error
    return state


def _send(client, state):
    client.send({'type': 'loop_mode_state', 'value': state})


def _broadcast(state):
    for client in list(_listeners):
        try:
            _send(client, state)
        except Exception:
            _log.debug('Could not update a loop client', exc_info=True)


def handle_loop_message(client, message):
    """Called only for getloopmode/setloopmode receiver WebSocket messages."""
    config = None
    try:
        with _lock:
            config = _config()
            if config is None or not _applies(client, config):
                _send(client, {'supported': False})
                return
            _listeners.add(client)
            if message.get('type') == 'getloopmode':
                try:
                    body = _fetch(config)
                    _send(client, _state(config, body))
                except LoopError as exc:
                    _send(client, _state(config, None, str(exc)))
                return

            params = message.get('params')
            if not isinstance(params, dict):
                raise LoopError('Invalid loop request.')
            if config.get('access', 'public') == 'key':
                magic = client.stack['magic_key'] if 'magic_key' in client.stack else ''
                if not magic or params.get('key') != magic:
                    raise LoopError('Enter the receiver Magic Key in Settings first.')
            mode = params.get('mode')
            if mode not in MODES:
                raise LoopError('That loop mode does not exist.')
            cooldown = float(config.get('cooldown', 2))
            current = _cache['state'].get('mode') if _cache['state'] else None
            if mode != current and time.monotonic() - _cache['last_change'] < cooldown:
                raise LoopError('Wait %g seconds between mode changes.' % cooldown)
            body = _request(config, 'POST', {'set': mode})
            _cache['error'] = None
            _cache['state'] = body
            _cache['at'] = time.monotonic()
            if mode != current:
                _cache['last_change'] = time.monotonic()
            _log.info('Loop mode -> %s (requested by %s)', mode, getattr(client, 'conn', client))
            _broadcast(_state(config, body))
    except LoopError as exc:
        try:
            body = _cache['state']
        except Exception:
            body = None
        _send(client, _state(config, body, str(exc)) if config else {'supported': False, 'error': str(exc)})
    except Exception:
        _log.exception('Loop mode request failed')
        _send(client, _state(config, _cache['state'], 'Could not change the loop mode. Check the server log.')
              if config else {'supported': False})
