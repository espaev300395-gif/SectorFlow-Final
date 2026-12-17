import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID
from pydantic import BaseModel, Field

DATA = Path(os.getenv('DATA', 'data'))
DATA.mkdir(exist_ok=True, parents=True)
REDIS = os.getenv('REDIS_URL', 'redis://localhost:6379')
NODES = os.getenv('NODES', ','.join(f'http://127.0.0.1:{8100+i}' for i in range(4))).split(',')
assert len(NODES) == 4


class Purchase(BaseModel):
    sector: int = Field(ge=1, le=16, strict=True)
    qty: int = Field(ge=1, le=8, strict=True)
    key: UUID


class Sale(Purchase):
    price: int = Field(ge=1000, le=100000, strict=True)


@contextmanager
def db(name, write=False):
    con = sqlite3.connect(DATA / (name+'.sqlite'), timeout=8, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute('PRAGMA foreign_keys=ON')
        con.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def initialize(name, schema):
    with db(name) as con:
        con.commit()
        con.execute('PRAGMA journal_mode=WAL')
        con.executescript(Path(schema).read_text(encoding='utf8'))
