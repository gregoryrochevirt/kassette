"""kassette-agent : moteur root, sans port réseau.

Socket Unix /run/kassette/agent.sock (0660 root:kassette), appelant contrôlé par SO_PEERCRED (root ou utilisateur
kassette). Requête : une ligne JSON {"op": <opération>, "args": {...}} ; réponse : {"ok": true, "result": ...} ou
{"ok": false, "error": "..."}. Liste fermée d'opérations (OPS) ; aucune commande construite par concaténation : les
programmes sont appelés avec une liste d'arguments validés par le modèle.
"""
from __future__ import annotations

import json
import os
import pwd
import socket
import socketserver
import struct
import sys
import threading

from . import ops

SOCK = os.environ.get('KASSETTE_AGENT_SOCK', '/run/kassette/agent.sock')
LOCK = threading.Lock()


def _allowed_uids() -> set[int]:
    uids = {0}
    try:
        uids.add(pwd.getpwnam('kassette').pw_uid)
    except KeyError:
        pass
    return uids


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        cred = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
        _pid, uid, _gid = struct.unpack('3i', cred)
        if uid not in _allowed_uids():
            self.wfile.write(b'{"ok": false, "error": "appelant refuse"}\n')
            return
        line = self.rfile.readline(16 << 20)
        try:
            req = json.loads(line)
            op = req.get('op')
            fn = ops.OPS.get(op)
            if fn is None:
                raise ops.OpError(f'unknown operation: {op}')
            args = req.get('args') or {}
            if not isinstance(args, dict):
                raise ops.OpError('args: object expected')
            if op in ops.READ_ONLY:
                res = fn(**args)
            else:
                with LOCK:
                    res = fn(**args)
            out = {'ok': True, 'result': res}
        except ops.OpError as e:
            out = {'ok': False, 'error': str(e)}
        except (TypeError, ValueError) as e:
            out = {'ok': False, 'error': f'requete invalide : {e}'}
        except Exception as e:   # journalisé, renvoyé sans trace
            print(f'kassette-agent: erreur {type(e).__name__}: {e}', file=sys.stderr, flush=True)
            out = {'ok': False, 'error': f'erreur interne : {type(e).__name__}: {e}'}
        self.wfile.write(json.dumps(out).encode() + b'\n')


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def main():
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    try:
        os.unlink(SOCK)
    except FileNotFoundError:
        pass
    srv = Server(SOCK, Handler)
    try:
        gid = pwd.getpwnam('kassette').pw_gid
        os.chown(SOCK, 0, gid)
    except KeyError:
        pass
    os.chmod(SOCK, 0o660)
    try:
        sd = os.environ.get('NOTIFY_SOCKET')
        if sd:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            s.connect('\0' + sd[1:] if sd.startswith('@') else sd)
            s.send(b'READY=1')
            s.close()
    except OSError:
        pass
    srv.serve_forever()


if __name__ == '__main__':
    main()
