"""The two loopback routes a game launched from Unlocked can use for portraits."""

from contextlib import contextmanager
import hmac
import logging
import re
import secrets
from socket import SHUT_RDWR
from threading import BoundedSemaphore, Event, Lock, Thread, Timer

from flask import Flask, Response, g, jsonify, request
from werkzeug.serving import ThreadedWSGIServer, WSGIRequestHandler

from play import costume_portraits, shelf

logger = logging.getLogger(__name__)
HOST = '127.0.0.1'
PORT_ENV = 'NUCLEUS_PORTRAIT_PORT'
TOKEN_ENV = 'NUCLEUS_PORTRAIT_TOKEN'
TOKEN_HEADER = 'X-Nucleus-Portrait-Token'
NONCE_HEADER = 'X-Nucleus-Portrait-Nonce'
PROOF_HEADER = 'X-Nucleus-Portrait-Proof'
MAX_CONNECTIONS = 4
READ_DEADLINE = 2.0
_NONCE = re.compile(r'[0-9a-f]{64}')


def _proof(token, direction, nonce, route):
    return hmac.digest(token, f'{direction}\n{nonce}\n{route}'.encode(), 'sha256').hex()


def _read_finished():
    finish = request.environ.get('portrait.read_finished')
    if finish is not None:
        finish()


def _application(entry_id, token, revoked):
    app = Flask(__name__, static_folder=None)
    app.config['MAX_CONTENT_LENGTH'] = 2048
    render_lock = Lock()
    key = token.encode('ascii')

    @app.before_request
    def authorize():
        host = request.host.split(':', 1)[0]
        if request.remote_addr != HOST or host != HOST or 'Origin' in request.headers:
            return '', 403
        nonce = request.headers.get(NONCE_HEADER, '')
        candidate = request.headers.get(TOKEN_HEADER, '').encode('utf-8')
        if (revoked.is_set() or not _NONCE.fullmatch(nonce) or not hmac.compare_digest(
                candidate, _proof(key, 'request', nonce, request.path).encode('ascii'))):
            return '', 401
        g.portrait_nonce = nonce

    @app.after_request
    def inhibit_cache(response):
        response.headers['Cache-Control'] = 'no-store'
        if (nonce := g.get('portrait_nonce')) is not None:
            response.headers[PROOF_HEADER] = _proof(key, 'response', nonce, request.path)
        return response

    @app.get('/poses/<skin_id>')
    def poses(skin_id):
        _read_finished()
        catalog = costume_portraits.Catalog(entry_id)
        asset = catalog.skin(skin_id)
        names = catalog.saved_poses(asset)
        return jsonify(poses=[None, *names], modelHash=asset['sha256'])

    @app.post('/retake/<skin_id>')
    def retake(skin_id):
        body = request.get_json(silent=True)
        _read_finished()
        if not isinstance(body, dict) or 'pose' not in body:
            return '', 400
        if not render_lock.acquire(blocking=False):
            return '', 409
        try:
            catalog = costume_portraits.Catalog(entry_id)
            asset = catalog.skin(skin_id)
            if body.get('modelHash') != asset['sha256']:
                return '', 409
            pose = body['pose']
            if pose is not None and pose not in catalog.saved_poses(asset):
                return '', 404
            revision = catalog.revision(asset)
            preview, _ = costume_portraits.render_preview(catalog, asset, pose)
            png = costume_portraits.installed_png(preview)
            current = costume_portraits.Catalog(entry_id)
            if current.revision(current.skin(skin_id)) != revision:
                return '', 409
            # The live host owns state.json. It installs this SD portrait using the
            # catalog's existing atomic picture transaction and checks the model hash.
            return Response(png, mimetype='image/png')
        finally:
            render_lock.release()

    @app.errorhandler(shelf.ShelfError)
    def missing(error):
        return '', error.status

    @app.errorhandler(costume_portraits.PoseUnavailable)
    @app.errorhandler(FileNotFoundError)
    def missing_file(error):
        return '', 404

    @app.errorhandler(ValueError)
    def refused(error):
        logger.info('Game portrait request refused: %s', error)
        return '', 422

    return app


class _PortraitHandler(WSGIRequestHandler):
    def handle(self):
        self._reading = True
        self._read_lock = Lock()

        def stop_reading():
            with self._read_lock:
                if self._reading:
                    try:
                        self.connection.shutdown(SHUT_RDWR)
                    except OSError:
                        pass

        # Close stalled connections on a wall-clock deadline. A complete
        # request can take longer to render and still send its response.
        self.connection.settimeout(READ_DEADLINE)
        self._deadline = Timer(READ_DEADLINE, stop_reading)
        self._deadline.daemon = True
        self._deadline.start()
        try:
            super().handle()
        finally:
            self._read_finished()

    def make_environ(self):
        env = super().make_environ()
        env['portrait.read_finished'] = self._read_finished
        return env

    def _read_finished(self):
        with self._read_lock:
            self._reading = False
            self._deadline.cancel()


class _PortraitServer(ThreadedWSGIServer):
    def __init__(self, app):
        self.slots = BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(HOST, 0, app, handler=_PortraitHandler)

    def process_request(self, connection, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(connection)
            return
        try:
            super().process_request(connection, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, connection, address):
        try:
            super().process_request_thread(connection, address)
        finally:
            self.slots.release()


@contextmanager
def open_session(entry_id):
    """Pass these two values to the game only for this launch. A failed bind leaves Play usable."""
    if entry_id is None:
        yield {}
        return
    token = secrets.token_hex(32)
    revoked = Event()
    try:
        server = _PortraitServer(_application(entry_id, token, revoked))
    except (OSError, SystemExit):
        logger.warning('Could not start the in-game portrait service', exc_info=True)
        yield {}
        return
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True)
    thread.start()
    try:
        yield {PORT_ENV: str(server.server_port), TOKEN_ENV: token}
    finally:
        revoked.set()
        server.shutdown()
        server.server_close()
