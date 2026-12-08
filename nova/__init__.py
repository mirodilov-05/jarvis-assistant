"""Nova: the new core of Jarvis.

One path for every command: understand -> plan -> policy -> run -> verify -> journal.

* tools.py      — typed actions; an action without a check of its result cannot be registered.
* understand.py — phrase -> plan, resolving names against real catalogs (programs, running processes).
* session.py    — dialog state per channel (last program, last volume step), no module globals.
* journal.py    — append-only event log (SQLite): every command, plan, step and verdict; metrics come from it.
* ports.py      — the only place that touches Windows; tests use FakePorts.
* pipeline.py   — the conveyor that ties them together; returns None when the old path should answer.
"""
