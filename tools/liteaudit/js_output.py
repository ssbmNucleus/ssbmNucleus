"""Serialize numeric Watch Lite tables using the existing JavaScript output rules."""
import json
import math

import numpy as np


def js_round(v, places):
    """Math.round(v * 10^places) / 10^places (ties toward +infinity, as V8)."""
    k = 10 ** places
    x = v * k
    r = math.ceil(x)
    if r - 0.5 > x:
        r -= 1
    return r / k


def js_number(v):
    """Number.prototype.toString / JSON.stringify for a number."""
    if isinstance(v, (bool, np.bool_)):
        raise TypeError('bool')
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    v = float(v)
    if v != v or v in (math.inf, -math.inf):
        return 'null'
    if v == 0:
        return '0'
    s = repr(v)
    sign = '-' if s[0] == '-' else ''
    s = s.lstrip('-')
    mant, _, exp = s.partition('e')
    ip, _, fp = mant.partition('.')
    digits = ip + fp
    n = len(ip) + (int(exp) if exp else 0)
    stripped = digits.lstrip('0')
    n -= len(digits) - len(stripped)
    digits = stripped.rstrip('0')
    k = len(digits)
    if k <= n <= 21:
        out = digits + '0' * (n - k)
    elif 0 < n <= 21:
        out = digits[:n] + '.' + digits[n:]
    elif -6 < n <= 0:
        out = '0.' + '0' * -n + digits
    else:
        e = n - 1
        out = digits[0] + ('.' + digits[1:] if k > 1 else '') + 'e' + ('+' if e >= 0 else '-') + str(abs(e))
    return sign + out


def _index_key(k):
    return k.isdigit() and (k == '0' or k[0] != '0') and int(k) < 2 ** 32 - 1


def js_stringify(o):
    """JSON.stringify(o): no spaces, integer-like object keys first in ascending order."""
    if o is None:
        return 'null'
    if isinstance(o, str):
        return json.dumps(o, ensure_ascii=False)
    if isinstance(o, dict):
        keys = [str(k) for k in o]
        vals = dict(zip(keys, o.values()))
        order = sorted((k for k in keys if _index_key(k)), key=int) + [k for k in keys if not _index_key(k)]
        return '{' + ','.join(json.dumps(k, ensure_ascii=False) + ':' + js_stringify(vals[k]) for k in order) + '}'
    if isinstance(o, (list, tuple)):
        return '[' + ','.join(js_stringify(v) for v in o) + ']'
    return js_number(o)
