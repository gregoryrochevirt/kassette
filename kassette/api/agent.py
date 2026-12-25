"""Client du moteur root (socket Unix, une requête JSON par connexion)."""
from __future__ import annotations

import json
import os
import socket

SOCK = os.environ.get('KASSETTE_AGENT_SOCK', '/run/kassette/agent.sock')


class AgentError(Exception):
    pass


def call(op: str, timeout: float = 300, **args):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(SOCK)
        s.sendall(json.dumps({'op': op, 'args': args}).encode() + b'\n')
        buf = b''
        while not buf.endswith(b'\n'):
            chunk = s.recv(1 << 20)
            if not chunk:
                break
            buf += chunk
    except OSError as e:
        raise AgentError(f'kassette-agent unreachable: {e}') from None
    finally:
        s.close()
    try:
        r = json.loads(buf)
    except json.JSONDecodeError:
        raise AgentError('invalid answer from kassette-agent') from None
    if not r.get('ok'):
        raise AgentError(r.get('error') or 'agent error')
    return r.get('result')
