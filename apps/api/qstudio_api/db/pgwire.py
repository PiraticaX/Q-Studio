"""Minimal PostgreSQL frontend/backend protocol (v3) client.

Why this exists: the Q-Studio database layer talks to PostgreSQL through the
small :class:`qstudio_api.db.Database` interface.  When ``psycopg`` (v3) is
installed it is used automatically; otherwise this pure-Python driver is used.
It implements exactly what the application needs:

* TCP connection with optional TLS (``sslmode`` disable/prefer/require/verify-full)
* trust, cleartext, MD5 and SCRAM-SHA-256 authentication
* the extended query protocol with text-format parameters ($1, $2, …)
* type decoding for the column types used by the schema
* error responses mapped to :class:`DatabaseError` carrying the SQLSTATE

It is intentionally single-threaded per connection; :mod:`.pool` provides a
thread-safe pool.
"""
from __future__ import annotations

import base64
import datetime as dt
import decimal
import hashlib
import hmac
import json
import os
import socket
import ssl
import struct
import uuid
from typing import Any, Iterable
from urllib.parse import parse_qs, unquote, urlparse


class DatabaseError(Exception):
    def __init__(self, message: str, sqlstate: str | None = None, detail: str | None = None,
                 constraint: str | None = None):
        super().__init__(message)
        self.sqlstate = sqlstate
        self.detail = detail
        self.constraint = constraint


class IntegrityError(DatabaseError):
    pass


class Json:
    """Wrap a value to send it as JSON text (for json/jsonb parameters)."""

    __slots__ = ("value",)

    def __init__(self, value: Any):
        self.value = value


# --------------------------------------------------------------- type decode
def _parse_ts(s: str) -> dt.datetime:
    # e.g. 2026-11-08 10:11:12.123456+00 or +05:30
    if s in ("infinity", "-infinity"):
        return dt.datetime.max if s == "infinity" else dt.datetime.min
    if s[-3] in "+-" and s[-6] not in "+-" and ":" not in s[-3:]:
        s = s + ":00"
    return dt.datetime.fromisoformat(s.replace(" ", "T", 1))


def _parse_array(s: str, conv) -> list:
    # Supports one-dimensional arrays with optional quoting.
    if s == "{}":
        return []
    out, cur, quoted, esc, i = [], [], False, False, 0
    body = s[1:-1]
    was_quoted = False
    while i < len(body):
        ch = body[i]
        if esc:
            cur.append(ch); esc = False
        elif ch == "\\":
            esc = True
        elif ch == '"':
            quoted = not quoted; was_quoted = True
        elif ch == "," and not quoted:
            tok = "".join(cur)
            out.append(None if (tok == "NULL" and not was_quoted) else conv(tok))
            cur, was_quoted = [], False
        else:
            cur.append(ch)
        i += 1
    tok = "".join(cur)
    out.append(None if (tok == "NULL" and not was_quoted) else conv(tok))
    return out


_DECODERS = {
    16: lambda s: s == "t",                       # bool
    17: lambda s: bytes.fromhex(s[2:]) if s.startswith("\\x") else s.encode(),  # bytea
    20: int, 21: int, 23: int, 26: int,           # int8, int2, int4, oid
    700: float, 701: float,                       # float4/8
    1700: decimal.Decimal,                        # numeric
    114: json.loads, 3802: json.loads,            # json, jsonb
    2950: uuid.UUID,                              # uuid
    1082: dt.date.fromisoformat,                  # date
    1114: lambda s: dt.datetime.fromisoformat(s.replace(" ", "T", 1)),  # timestamp
    1184: _parse_ts,                              # timestamptz
    1186: str,                                    # interval
}
_ARRAY_ELEM = {1000: 16, 1005: 21, 1007: 23, 1016: 20, 1009: 25, 1015: 1043, 2951: 2950, 1021: 700, 1022: 701,
               1231: 1700, 199: 114, 3807: 3802}


def _decoder(oid: int):
    if oid in _DECODERS:
        return _DECODERS[oid]
    if oid in _ARRAY_ELEM:
        inner = _DECODERS.get(_ARRAY_ELEM[oid], str)
        return lambda s: _parse_array(s, inner)
    return str


def _encode(v: Any) -> bytes | None:
    if v is None:
        return None
    if isinstance(v, Json):
        return json.dumps(v.value, separators=(",", ":"), default=str).encode()
    if isinstance(v, bool):
        return b"t" if v else b"f"
    if isinstance(v, (int, float, decimal.Decimal)):
        return str(v).encode()
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat().encode()
    if isinstance(v, uuid.UUID):
        return str(v).encode()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return ("\\x" + bytes(v).hex()).encode()
    if isinstance(v, dict):
        return json.dumps(v, separators=(",", ":"), default=str).encode()
    if isinstance(v, (list, tuple)):
        parts = []
        for x in v:
            if x is None:
                parts.append("NULL")
            else:
                t = _encode(x).decode()  # type: ignore[union-attr]
                parts.append('"' + t.replace("\\", "\\\\").replace('"', '\\"') + '"')
        return ("{" + ",".join(parts) + "}").encode()
    return str(v).encode()


# ------------------------------------------------------------------ connection
class Connection:
    def __init__(self, dsn: str, connect_timeout: float = 10.0, application_name: str = "qstudio"):
        p = urlparse(dsn)
        if p.scheme not in ("postgres", "postgresql"):
            raise DatabaseError("DATABASE_URL must start with postgresql://")
        q = {k: v[-1] for k, v in parse_qs(p.query).items()}
        self.host = p.hostname or "localhost"
        self.port = p.port or 5432
        self.user = unquote(p.username or os.environ.get("PGUSER", "postgres"))
        self.password = unquote(p.password) if p.password else os.environ.get("PGPASSWORD", "")
        self.database = (p.path or "/").lstrip("/") or self.user
        self.sslmode = q.get("sslmode", "prefer")
        self.sslrootcert = q.get("sslrootcert")
        self.timeout = connect_timeout
        self.application_name = application_name
        self.sock: socket.socket | ssl.SSLSocket | None = None
        self.in_transaction = False
        self.closed = True
        self.server_params: dict[str, str] = {}
        self._buf = b""
        self._connect()

    # transport ---------------------------------------------------------
    def _connect(self) -> None:
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock: socket.socket | ssl.SSLSocket = raw
        if self.sslmode != "disable":
            raw.sendall(struct.pack("!ii", 8, 80877103))
            resp = raw.recv(1)
            if resp == b"S":
                ctx = ssl.create_default_context(cafile=self.sslrootcert) if self.sslmode == "verify-full" \
                    else ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                if self.sslmode != "verify-full":
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                sock = ctx.wrap_socket(raw, server_hostname=self.host)
            elif self.sslmode in ("require", "verify-full"):
                raw.close()
                raise DatabaseError("Server does not support TLS but sslmode requires it")
        sock.settimeout(None)
        self.sock = sock
        params = {"user": self.user, "database": self.database, "application_name": self.application_name,
                  "client_encoding": "UTF8", "DateStyle": "ISO", "TimeZone": "UTC"}
        body = struct.pack("!i", 196608) + b"".join(k.encode() + b"\0" + v.encode() + b"\0" for k, v in params.items()) + b"\0"
        self._send_raw(struct.pack("!i", len(body) + 4) + body)
        self._authenticate()
        self.closed = False

    def _send_raw(self, data: bytes) -> None:
        assert self.sock is not None
        self.sock.sendall(data)

    def _send(self, tag: bytes, payload: bytes = b"") -> bytes:
        return tag + struct.pack("!i", len(payload) + 4) + payload

    def _recv_exact(self, n: int) -> bytes:
        assert self.sock is not None
        while len(self._buf) < n:
            chunk = self.sock.recv(max(65536, n - len(self._buf)))
            if not chunk:
                self.closed = True
                raise DatabaseError("Connection closed by server", "08006")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _read_msg(self) -> tuple[bytes, bytes]:
        head = self._recv_exact(5)
        tag, ln = head[:1], struct.unpack("!i", head[1:])[0]
        return tag, self._recv_exact(ln - 4)

    # auth --------------------------------------------------------------
    def _authenticate(self) -> None:
        scram = None
        while True:
            tag, data = self._read_msg()
            if tag == b"R":
                code = struct.unpack("!i", data[:4])[0]
                if code == 0:
                    continue
                if code == 3:
                    self._send_raw(self._send(b"p", self.password.encode() + b"\0"))
                elif code == 5:
                    salt = data[4:8]
                    inner = hashlib.md5((self.password + self.user).encode()).hexdigest()
                    outer = "md5" + hashlib.md5(inner.encode() + salt).hexdigest()
                    self._send_raw(self._send(b"p", outer.encode() + b"\0"))
                elif code == 10:
                    mechs = data[4:].split(b"\0")
                    if b"SCRAM-SHA-256" not in mechs:
                        raise DatabaseError("Server requires an unsupported SASL mechanism")
                    scram = _Scram(self.password)
                    first = scram.client_first()
                    payload = b"SCRAM-SHA-256\0" + struct.pack("!i", len(first)) + first
                    self._send_raw(self._send(b"p", payload))
                elif code == 11:
                    assert scram is not None
                    self._send_raw(self._send(b"p", scram.client_final(data[4:])))
                elif code == 12:
                    assert scram is not None
                    scram.verify_server(data[4:])
                else:
                    raise DatabaseError(f"Unsupported authentication method code {code}")
            elif tag == b"S":
                k, v, _ = data.split(b"\0", 2)
                self.server_params[k.decode()] = v.decode()
            elif tag == b"K":
                self.backend_pid, self.backend_key = struct.unpack("!ii", data)
            elif tag == b"E":
                raise _error(data)
            elif tag == b"Z":
                return

    # query -------------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> tuple[list[str], list[tuple], str]:
        """Run one statement. Returns (column names, rows, command tag)."""
        if self.closed:
            raise DatabaseError("Connection is closed", "08003")
        params = list(params)
        enc = [_encode(p) for p in params]
        parse = b"\0" + sql.encode() + b"\0" + struct.pack("!h", 0)
        bind = bytearray(b"\0\0")
        bind += struct.pack("!h", 0)  # all text format
        bind += struct.pack("!h", len(enc))
        for e in enc:
            if e is None:
                bind += struct.pack("!i", -1)
            else:
                bind += struct.pack("!i", len(e)) + e
        bind += struct.pack("!h", 0)  # results in text format
        msg = (self._send(b"P", parse) + self._send(b"B", bytes(bind)) + self._send(b"D", b"P\0")
               + self._send(b"E", b"\0" + struct.pack("!i", 0)) + self._send(b"S"))
        self._send_raw(msg)
        cols: list[str] = []
        decs: list = []
        rows: list[tuple] = []
        tag_text = ""
        err: DatabaseError | None = None
        while True:
            tag, data = self._read_msg()
            if tag == b"T":
                n = struct.unpack("!h", data[:2])[0]
                pos = 2
                cols, decs = [], []
                for _ in range(n):
                    end = data.index(b"\0", pos)
                    cols.append(data[pos:end].decode())
                    pos = end + 1
                    _table, _attr, oid, _sz, _mod, _fmt = struct.unpack("!ihihih", data[pos:pos + 18])
                    decs.append(_decoder(oid))
                    pos += 18
            elif tag == b"D":
                n = struct.unpack("!h", data[:2])[0]
                pos = 2
                row = []
                for i in range(n):
                    ln = struct.unpack("!i", data[pos:pos + 4])[0]
                    pos += 4
                    if ln == -1:
                        row.append(None)
                    else:
                        row.append(decs[i](data[pos:pos + ln].decode()))
                        pos += ln
                rows.append(tuple(row))
            elif tag == b"C":
                tag_text = data.rstrip(b"\0").decode()
            elif tag == b"E":
                err = _error(data)
            elif tag == b"Z":
                self.in_transaction = data in (b"T", b"E")
                break
            # ignore: 1 ParseComplete, 2 BindComplete, n NoData, N Notice, S ParamStatus, A Notification, I EmptyQuery
        if err is not None:
            raise err
        return cols, rows, tag_text

    def simple(self, sql: str) -> None:
        """Simple-query protocol (allows multiple statements, used for migrations)."""
        self._send_raw(self._send(b"Q", sql.encode() + b"\0"))
        err = None
        while True:
            tag, data = self._read_msg()
            if tag == b"E":
                err = _error(data)
            elif tag == b"Z":
                self.in_transaction = data in (b"T", b"E")
                break
        if err:
            raise err

    def close(self) -> None:
        if self.sock and not self.closed:
            try:
                self._send_raw(self._send(b"X"))
            except OSError:
                pass
            self.sock.close()
        self.closed = True


def _error(data: bytes) -> DatabaseError:
    fields: dict[str, str] = {}
    for part in data.split(b"\0"):
        if part:
            fields[chr(part[0])] = part[1:].decode(errors="replace")
    code = fields.get("C")
    cls = IntegrityError if code and code.startswith("23") else DatabaseError
    return cls(fields.get("M", "database error"), code, fields.get("D"), fields.get("n"))


class _Scram:
    def __init__(self, password: str):
        self.password = password
        self.nonce = base64.b64encode(os.urandom(18)).decode()
        self.first_bare = f"n=,r={self.nonce}"

    def client_first(self) -> bytes:
        return ("n,," + self.first_bare).encode()

    def client_final(self, server_first: bytes) -> bytes:
        sf = server_first.decode()
        attrs = dict(kv.split("=", 1) for kv in sf.split(","))
        if not attrs["r"].startswith(self.nonce):
            raise DatabaseError("SCRAM nonce mismatch")
        salt = base64.b64decode(attrs["s"])
        it = int(attrs["i"])
        salted = hashlib.pbkdf2_hmac("sha256", self.password.encode(), salt, it)
        client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
        stored = hashlib.sha256(client_key).digest()
        without_proof = f"c=biws,r={attrs['r']}"
        auth_msg = f"{self.first_bare},{sf},{without_proof}".encode()
        sig = hmac.new(stored, auth_msg, hashlib.sha256).digest()
        proof = bytes(a ^ b for a, b in zip(client_key, sig))
        server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()
        self.expected_server_sig = base64.b64encode(hmac.new(server_key, auth_msg, hashlib.sha256).digest()).decode()
        return f"{without_proof},p={base64.b64encode(proof).decode()}".encode()

    def verify_server(self, server_final: bytes) -> None:
        attrs = dict(kv.split("=", 1) for kv in server_final.decode().split(","))
        if not hmac.compare_digest(attrs.get("v", ""), self.expected_server_sig):
            raise DatabaseError("SCRAM server signature mismatch")
