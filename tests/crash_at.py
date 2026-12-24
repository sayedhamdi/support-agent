"""Runs the agent, but kills it with SIGKILL at the Nth step: python3 crash_at.py N <agent arguments>

A step is a moment just before or just after an API call or a database commit, which are the only
places where a crash can leave something half done.
"""
import itertools
import os
import signal
import sys

from agent import __main__ as cli
from agent.api import Api
from agent.store import Store

crash_at, steps = int(sys.argv.pop(1)), itertools.count(1)


def step():
    if next(steps) == crash_at:
        os.kill(os.getpid(), signal.SIGKILL)


def around(cls, name):
    original = getattr(cls, name)

    def wrapped(*args, **kwargs):
        step()
        result = original(*args, **kwargs)
        step()
        return result
    setattr(cls, name, wrapped)


around(Api, "_once")
for method in ("save_plan", "finish"):
    around(Store, method)
sys.exit(cli.main())
