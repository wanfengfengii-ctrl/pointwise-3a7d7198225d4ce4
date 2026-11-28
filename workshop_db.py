from contextlib import contextmanager
from pathlib import Path
import sqlite3


@contextmanager
def write_transaction(db):
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except BaseException:
        if db.in_transaction:
            db.rollback()
        raise


def database_uri(path, mode):
    return Path(path).resolve().as_uri() + '?mode=' + mode


def connect(path, *, create=False):
    mode = 'rwc' if create else 'rw'
    db = sqlite3.connect(database_uri(path, mode), uri=True, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        db.execute('PRAGMA synchronous = FULL')
    except BaseException:
        db.close()
        raise
    return db


def initialize(path, schemas):
    db = connect(path, create=True)
    try:
        mode = db.execute('PRAGMA journal_mode = DELETE').fetchone()[0]
        if mode != 'delete':
            raise sqlite3.OperationalError('The workshop requires DELETE journal mode')
        db.executescript('BEGIN IMMEDIATE;\n' + '\n'.join(schemas) + '\nCOMMIT;')
    except BaseException:
        db.close()
        raise
    return db


@contextmanager
def attached_station(db, path):
    db.execute('ATTACH DATABASE ? AS returned', (database_uri(path, 'rw'),))
    try:
        main_mode = db.execute('PRAGMA main.journal_mode').fetchone()[0]
        archive_mode = db.execute('PRAGMA returned.journal_mode').fetchone()[0]
        if (main_mode, archive_mode) != ('delete', 'delete'):
            raise sqlite3.OperationalError('Settlement requires file databases in DELETE journal mode')
        db.execute('PRAGMA returned.synchronous = FULL')
        yield
    finally:
        db.execute('DETACH DATABASE returned')
