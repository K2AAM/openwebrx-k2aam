"""LoopCTL v3.1 WebSocket <-> LAN proxy. No browser-to-ESP connections.

Register getloopmode, setloopmode and setlooplock in the receiver WebSocket
dispatcher. Reads /etc/openwebrx/loop-controller.json on each request.
"""
import hmac
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import weakref
from pathlib import Path

CONFIG_PATH = Path('/etc/openwebrx/loop-controller.json')
MODES = ('vert', 'A', 'B', 'AB')
DEFAULT_LABELS = dict(zip(MODES, ('Vert', 'Loop A', 'Loop B', 'A+B')))
STATE_TTL, HTTP_TIMEOUT, ERROR_TTL = 2.0, 1.5, 10.0
_log = logging.getLogger(__name__)
_lock = threading.RLock()
_io_lock = threading.RLock()  # one upstream operation, independently of listener management
_listeners = weakref.WeakSet()
_cache = {'identity': None, 'state': None, 'at': 0.0,
          'last_change': float('-inf'), 'error': None, 'error_at': float('-inf')}
_admin_locked = False   # memory only; config.locked is a permanent override

class LoopError(Exception):
    def __init__(self, message, offline=False):
        super().__init__(message)
        self.offline = offline

def _config():
    if not CONFIG_PATH.exists():
        return None
    try:
        c = json.loads(CONFIG_PATH.read_text(encoding='utf-8'))
        if not isinstance(c, dict) or not isinstance(c.get('url'), str):
            raise ValueError('url is required')
        u = urllib.parse.urlsplit(c['url'])
        if u.scheme not in ('http', 'https') or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ValueError('url must be an HTTP(S) controller base URL')
        if c.get('access', 'key') not in ('public', 'key'):
            raise ValueError('access must be public or key')
        if not isinstance(c.get('token', ''), str):
            raise ValueError('token must be a string')
        if not isinstance(c.get('locked', False), bool):
            raise ValueError('locked must be boolean')
        cooldown = c.get('cooldown', 2)
        if isinstance(cooldown, bool) or not isinstance(cooldown, (float, int)) or not math.isfinite(cooldown) or not 0 <= cooldown <= 3600:
            raise ValueError('cooldown must be a finite number in 0..3600')
        ids = c.get('sdr_ids', [])
        if not isinstance(ids, list) or not all(isinstance(s, str) for s in ids):
            raise ValueError('sdr_ids must be a list of strings')
        labels = c.get('labels', {})
        if not isinstance(labels, dict) or not all(isinstance(v, str) and len(v)<=80 for v in labels.values()):
            raise ValueError('labels must be short strings')
        return c
    except (OSError, ValueError, TypeError) as e:
        _log.warning('Invalid loop controller configuration: %s', e)
        raise LoopError('Loop controller configuration is unavailable.') from e

def _applies(client, config):
    ids = config.get('sdr_ids', [])
    source = getattr(client, 'sdr', None)
    return not ids or source is not None and source.getId() in ids

def _admin(client, params):
    try:
        magic = client.stack['magic_key']
    except (KeyError, TypeError, AttributeError):
        return False
    provided = params.get('key')
    return isinstance(magic, str) and bool(magic) and isinstance(provided,str) and hmac.compare_digest(magic.encode(), provided.encode())

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # don't leak X-Token to another host
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

def _request(config, method, params=None):
    url = config['url'].rstrip('/')+'/mode'
    if params: url += '?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, method=method)
    if config.get('token'): req.add_header('X-Token', config['token'])
    try:
        with _opener.open(req, timeout=HTTP_TIMEOUT) as resp:
            raw = resp.read(16385)
            if len(raw)>16384: raise ValueError('response too large')
            body = json.loads(raw)
    except urllib.error.HTTPError as e:
        try: body = json.loads(e.read(16384))
        except (ValueError, OSError): body = {}
        message = body.get('error') if isinstance(body,dict) else None
        raise LoopError(message if isinstance(message,str) else 'Controller refused request (HTTP %d).'%e.code) from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise LoopError('Loop controller is not reachable or returned invalid data.', offline=True) from e
    if not isinstance(body,dict) or body.get('mode') not in MODES:
        raise LoopError('Loop controller gave an unexpected answer.', offline=True)
    if 'remote' in body and not isinstance(body['remote'],bool):
        raise LoopError('Loop controller gave invalid override status.', offline=True)
    return body

def _ensure_identity(config):
    global _admin_locked
    identity=(config['url'],config.get('token',''))
    with _lock:
        if _cache['identity']!=identity:
            _cache.update(identity=identity,state=None,at=0.,last_change=float('-inf'),
                          error=None,error_at=float('-inf'))
            _admin_locked=False

def _fetch(config, force=False):
    # Caller holds _io_lock. Do not hold _lock during HTTP I/O.
    _ensure_identity(config)
    with _lock:
        now=time.monotonic()
        if not force and _cache['error'] and now-_cache['error_at']<ERROR_TTL:
            raise LoopError(_cache['error'],offline=True)
        if not force and _cache['state'] is not None and now-_cache['at']<STATE_TTL:
            return _cache['state']
    try: body=_request(config,'GET')
    except LoopError as e:
        with _lock: _cache.update(error=str(e),error_at=time.monotonic())
        raise
    with _lock: _cache.update(state=body,at=time.monotonic(),error=None)
    return body

def _state(config, body=None, error=None, offline=False):
    if config is None: return {'supported':False}
    labels=dict(DEFAULT_LABELS); labels.update({k:v for k,v in config.get('labels',{}).items() if k in MODES})
    # v1 firmware does not report manual override; treat it as unknown and disable writes.
    remote=body.get('remote') if body else None
    # Legacy controller is supported deliberately only via explicit allow_legacy config.
    legacy=config.get('allow_legacy',False) is True and remote is None and body is not None
    with _lock:
        locked=_admin_locked or config.get('locked',False)
    state={'supported':True, 'modes':[{'value':m,'label':labels[m]} for m in MODES],
           'selected':body.get('mode') if body and (remote is True or legacy) and not offline else None,
           'last_commanded':body.get('mode') if body else None,
           'ready':body is not None and not offline, 'remote':remote, 'locked':locked,
           'writable':body is not None and (remote is True or legacy) and body.get('write_configured',True) and not offline,
           'access':config.get('access','key'),'rssi':body.get('rssi') if body and not offline else None,
           'stale':offline and body is not None, 'fw':body.get('fw') if body else None}
    if error: state['error']=error
    return state

def _send(client,state,request_id=None):
    envelope={'type':'loop_mode_state','value':state}
    if request_id is not None: envelope['request_id']=request_id
    client.send(envelope)

def _broadcast(config,state,origin=None):
    with _lock: listeners=list(_listeners)
    for client in listeners:
        if client is origin: continue
        try:
            if not _applies(client,config):
                with _lock: _listeners.discard(client)
                _send(client,{'supported':False})
            else: _send(client,state)
        except Exception:
            _log.debug('Could not send loop update',exc_info=True)

def handle_loop_message(client,message):
    global _admin_locked
    config=None
    params=message.get('params') or {}
    request_id=params.get('request_id') if isinstance(params,dict) else None
    if not isinstance(request_id,(str,int)) or isinstance(request_id,str) and len(request_id)>80: request_id=None
    try:
        config=_config()
        if config is None or not _applies(client,config):
            with _lock: _listeners.discard(client)
            _send(client,{'supported':False},request_id); return
        if not isinstance(params,dict): raise LoopError('Invalid loop request.')
        with _lock: _listeners.add(client)
        kind=message.get('type')
        with _io_lock:
            _ensure_identity(config)
            if kind=='getloopmode':
                state=_state(config,_fetch(config))
            elif kind=='setlooplock':
                if not _admin(client,params): raise LoopError('Enter the receiver Magic Key in Settings first.')
                if not isinstance(params.get('locked'),bool): raise LoopError('Invalid lock request.')
                if config.get('locked',False) and not params['locked']: raise LoopError('Lock enforced by server configuration.')
                with _lock: _admin_locked=params['locked']
                _log.info('Loop selection administrative lock -> %s',_admin_locked)
                try: state=_state(config,_fetch(config))
                except LoopError as e: state=_state(config,_cache['state'],str(e),offline=True)
            elif kind=='setloopmode':
                admin=_admin(client,params)
                if config.get('access','key')=='key' and not admin:
                    raise LoopError('Enter the receiver Magic Key in Settings first.')
                with _lock:
                    if config.get('locked',False) or _admin_locked: raise LoopError('Antenna selection is locked by administrator.')
                mode=params.get('mode')
                if mode not in MODES: raise LoopError('That loop mode does not exist.')
                body=_fetch(config)
                if not _state(config,body)['writable']: raise LoopError('Physical LOCAL override or controller writes disabled.')
                if body['mode']!=mode:
                    cooldown=config.get('cooldown',2)
                    with _lock:
                        if time.monotonic()-_cache['last_change']<cooldown:
                            raise LoopError('Wait %g seconds between mode changes.'%cooldown)
                    body=_request(config,'POST',{'set':mode})
                    if body.get('remote') is False or body['mode']!=mode:
                        raise LoopError('Controller did not accept the requested mode.')
                    with _lock: _cache.update(state=body,at=time.monotonic(),error=None,last_change=time.monotonic())
                    _log.info('Loop mode -> %s (requested by %s)',mode,getattr(client,'conn',client))
                state=_state(config,body)
            else: raise LoopError('Unknown loop request.')
        _send(client,state,request_id)
        if kind in ('setloopmode','setlooplock'): _broadcast(config,state,client)
    except LoopError as e:
        with _lock:
            if e.offline: _cache.update(error=str(e),error_at=time.monotonic())
            body=_cache['state']
        _send(client,_state(config,body,str(e),offline=e.offline) if config else {'supported':False,'error':str(e)},request_id)
    except Exception:
        _log.exception('Loop request failed')
        _send(client,_state(config,None,'Loop request failed. Check server log.',offline=True) if config else {'supported':False},request_id)
