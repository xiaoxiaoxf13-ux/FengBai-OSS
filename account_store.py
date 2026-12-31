"""Store opaque browser-encrypted account data independently of task data."""
from base64 import b64decode
from contextlib import closing
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
import sqlite3

MAX_BODY = 4 * 1024 * 1024


def _decode(value, size=None):
    if not isinstance(value, str) or len(value) > MAX_BODY:
        raise ValueError("invalid encoding")
    data = b64decode(value, validate=True)
    if size is not None and len(data) != size:
        raise ValueError("invalid length")
    return data


def read_vault(home: Path) -> dict:
    """Read only the public envelope. An absent file means first use."""
    path = home / "accounts.sqlite3"
    if not path.exists():
        return {"rev": 0}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT rev,salt,iv,blob FROM vault WHERE id=1").fetchone()
        if row is None:
            raise sqlite3.DatabaseError("Empty vault")
        return dict(row)


def save_vault(home: Path, body: dict) -> dict:
    """Atomically check revision and write-token ownership before replacing a vault."""
    if not isinstance(body, dict) or set(body) != {"rev", "salt", "iv", "blob", "token", "nextToken"}:
        raise ValueError("invalid vault")
    rev = body["rev"]
    if type(rev) is not int or not 0 <= rev < 2**53 - 1:
        raise ValueError("revision")
    _decode(body["salt"], 16)
    _decode(body["iv"], 12)
    if len(_decode(body["blob"])) < 16:
        raise ValueError("invalid data")
    # The current token is recovered by unlocking the ciphertext in the browser.
    token = sha256(_decode(body["token"], 32 if rev else 0)).digest()
    new_token = sha256(_decode(body["nextToken"], 32)).digest()
    if compare_digest(new_token, token):
        raise ValueError("write token must rotate")

    path = home / "accounts.sqlite3"
    if rev and not path.exists():
        raise LookupError("vault changed")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS vault (
            id INTEGER PRIMARY KEY CHECK(id=1), rev INTEGER NOT NULL, salt TEXT NOT NULL,
            iv TEXT NOT NULL, blob TEXT NOT NULL, write_hash BLOB NOT NULL)""")
        old = db.execute("SELECT rev,write_hash FROM vault WHERE id=1").fetchone()
        if rev != (old[0] if old else 0) or (old and not compare_digest(old[1], token)):
            raise LookupError("vault changed")
        db.execute("INSERT OR REPLACE INTO vault VALUES (1,?,?,?,?,?)",
                   (rev + 1, body["salt"], body["iv"], body["blob"], new_token))
    return {"rev": rev + 1}
