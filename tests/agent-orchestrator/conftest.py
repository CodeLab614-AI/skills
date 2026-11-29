"""Shared pytest fixtures for the agent-orchestrator tests."""
from __future__ import annotations

import os

import pytest

from ao_helpers import TempHome


@pytest.fixture(autouse=True)
def _restore_path():
    old = os.environ.get("PATH")
    yield
    if old is not None:
        os.environ["PATH"] = old


@pytest.fixture
def home():
    """An active TempHome: state home and HOME point to temp dirs."""
    with TempHome() as h:
        yield h
