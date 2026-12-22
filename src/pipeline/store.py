"""Transactional local version catalogue. Snapshot payloads are immutable."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
import zlib

from scripts import build

SCHEMA = """
CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY,
    parent INTEGER REFERENCES versions(id),
    created TEXT NOT NULL,
    fingerprint TEXT UNIQUE NOT NULL,
    checksum TEXT NOT NULL,
    scope TEXT NOT NULL,
    river TEXT NOT NULL,
    size INTEGER NOT NULL,
    quality BLOB NOT NULL,
    changes TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS head (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1),
    version INTEGER REFERENCES versions(id)
);
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY,
    digest TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    month TEXT NOT NULL,
    district TEXT NOT NULL,
    price REAL NOT NULL,
    samples INTEGER NOT NULL,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
    version INTEGER REFERENCES versions(id),
    position INTEGER NOT NULL,
    record INTEGER NOT NULL REFERENCES records(id),
    PRIMARY KEY(version, position)
);
CREATE TABLE IF NOT EXISTS imports (
    digest TEXT PRIMARY KEY, data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS batches (
    version INTEGER REFERENCES versions(id),
    digest TEXT NOT NULL REFERENCES imports(digest),
    PRIMARY KEY(version, digest)
);
CREATE VIEW IF NOT EXISTS current_records AS
    SELECT e.position, r.* FROM head h JOIN entries e ON e.version=h.version
    JOIN records r ON r.id=e.record;
"""


def digest(data):
    return sha256(data).hexdigest()


def canonical_page(payload):
    # Path.write_text() in scripts/build.py emits CRLF on Windows.
    return payload[:-2] + b'\n' if payload.endswith(b'\r\n') else payload


def snapshot_bytes(data):
    return ('window.RENT='+build.encode(data)+';\n').encode()


def write_atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix='.rent-', suffix='.tmp', delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def catalog(home):
    home.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(home/'rent.sqlite3', timeout=30)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys=ON')
        db.executescript(SCHEMA)
        db.execute('BEGIN IMMEDIATE')
        with db:
            yield db
    finally:
        db.close()


def head(db):
    row = db.execute('SELECT version FROM head').fetchone()
    return row[0] if row else None


def info(db, version=None):
    version = head(db) if version is None else version
    row = db.execute('SELECT * FROM versions WHERE id=?', (version,)).fetchone()
    if row is None:
        raise ValueError(f'版本不存在 {version}')
    return row


def checkout(db, version):
    info(db, version)
    db.execute('INSERT OR REPLACE INTO head VALUES (1,?)', (version,))


def restore(db, version=None):
    saved = info(db, version)
    records = db.execute(
        'SELECT r.data FROM entries e JOIN records r ON e.record=r.id '
        'WHERE e.version=? ORDER BY e.position', (saved['id'],))
    data = {'scope': json.loads(saved['scope']), 'river': json.loads(saved['river']),
            'rows': [json.loads(row[0]) for row in records]}
    if len(data['rows']) != saved['size'] or digest(snapshot_bytes(data)) != saved['checksum']:
        raise ValueError('版本完整性校验失败')
    return data


def read_batches(db):
    imports = {}
    for key, packed in db.execute(
            'SELECT i.digest,i.data FROM imports i JOIN batches b USING(digest) WHERE b.version=?',
            (head(db),)):
        unpacked = zlib.decompress(packed)
        if digest(unpacked) != key:
            raise ValueError('已归档批次完整性校验失败')
        imports[key] = unpacked
    return imports


def save(db, data, quality, imports, changes):
    if not data['rows']:
        raise ValueError('范围内没有数据')
    checksum = digest(snapshot_bytes(data))
    inputs = [checksum, sorted(imports)]
    if not quality.get('usingArchives', True):
        inputs.append('inbox-only')
    fingerprint = digest(build.encode(inputs).encode())
    old = db.execute('SELECT id FROM versions WHERE fingerprint=?', (fingerprint,)).fetchone()
    if old:
        restore(db, old[0])
        checkout(db, old[0])
        return old[0], False
    values = (head(db), datetime.now(timezone.utc).isoformat(timespec='seconds'),
              fingerprint, checksum, build.encode(data['scope']), build.encode(data['river']),
              len(data['rows']), zlib.compress(build.encode(quality).encode()), build.encode(changes))
    version = db.execute('INSERT INTO versions VALUES (NULL,?,?,?,?,?,?,?,?,?)', values).lastrowid
    for key, content in sorted(imports.items()):
        db.execute('INSERT OR IGNORE INTO imports VALUES (?,?)', (key, zlib.compress(content)))
        db.execute('INSERT INTO batches VALUES (?,?)', (version, key))
    values = []
    for row in data['rows']:
        encoded = build.encode(row)
        values.append((digest(encoded.encode()), row['source'], row['month'], row['district'],
                       row['price'], row['count'], encoded))
    db.executemany('INSERT OR IGNORE INTO records VALUES (NULL,?,?,?,?,?,?,?)', values)
    db.executemany('INSERT INTO entries VALUES (?,?,(SELECT id FROM records WHERE digest=?))',
                   ((version, i, record[0]) for i, record in enumerate(values, 1)))
    checkout(db, version)
    return version, True


def publish(db, version, home, target):
    """Write only after checksum verification. Preserve the previous file even if untracked."""
    payload = snapshot_bytes(restore(db, version))
    if target.exists():
        original = target.read_bytes()
        if canonical_page(original) == payload:
            return False
        backup = home/'backups'/(digest(original)+'.js')
        if not backup.is_file() or backup.read_bytes() != original:
            write_atomic(backup, original)
    write_atomic(target, payload)
    return True
