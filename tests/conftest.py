"""Offline tests: block real socket connections and isolate assembler scratch files."""

import socket

import pytest


@pytest.fixture(autouse=True)
def offline_only(monkeypatch, tmp_path):
    def forbidden(*args, **kwargs):
        raise AssertionError("Offline tests must not connect to hardware or the network")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket.socket, "connect_ex", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.chdir(tmp_path)
