from datetime import datetime, timedelta, timezone

import pytest

from casework.store.db import make_engine
from casework.store.seed import MAYA, seed_demo
from casework.tools.context import ServiceContext
from casework.tools.server import ToolServer


class Clock:
    def __init__(self):
        self.t = datetime(2026, 10, 2, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture()
def engine(tmp_path):
    e = make_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}")
    seed_demo(e)
    return e


@pytest.fixture()
def clock():
    return Clock()


@pytest.fixture()
def server(engine, clock):
    return ToolServer(engine, clock=clock)


@pytest.fixture()
def ctx(clock):
    return ServiceContext(case_id="case_t1", run_id="run_t1", customer_id=MAYA["customer_id"], operator_id="operator_demo",
                          expires_at=clock() + timedelta(hours=1))
