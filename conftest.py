"""Общая тестовая среда для Джарвиса.

Проект написан для Windows, но тесты hermetic: реальных окон, звука и курсора не существует.
На Windows всё импортируется нативно и ничего не подменяется. На другой ОС (или в headless
среде без X-сервера) мы подставляем безвредные заглушки ровно для тех модулей, которые там
не существуют, — чтобы mock.patch в тестах работал одинаково на любой машине:

* ``os.startfile`` — атрибут существует, тесты подменяют его списком;
* ``keyring`` — заглушка-бэкенд вместо отсутствующего системного хранилища;
* ``pynput`` — headless Linux без X: фейковые Controller/Listener/Button/Key/KeyCode;
* ``pycaw`` — Windows-only (COM): фейковые AudioUtilities, тесты патчат их методы.

Продуктовый код при этом не меняется: на Windows используется настоящая реализация.
"""
import os
import sys
import types

# --- os.startfile существует только на Windows; mock.patch требует атрибут -----------------
if not hasattr(os, "startfile"):
    os.startfile = lambda path, *a, **k: None        # noqa: SLF001 — тесты заменяют его на список

# --- keyring: без системного бэкенда чтение падает исключением; даём тихий null-бэкенд ------
try:
    import keyring
    from keyring.backend import KeyringBackend

    class _NullKeyring(KeyringBackend):
        priority = 1

        def get_password(self, service, name):
            return ""

        def set_password(self, service, name, value):
            pass

    keyring.set_keyring(_NullKeyring())
except Exception:  # noqa: BLE001 — keyring может вовсе отсутствовать, это не ошибка теста
    pass


def _module(name: str) -> types.ModuleType:
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    return mod


def _named(name: str, text: str):
    """Объект, str() которого равен text (для mock-утверждений вида 'Button.left')."""
    return type(text, (), {"__str__": lambda self: text, "__repr__": lambda self: text})()


# --- pynput: на headless Linux без X-сервера не импортируется -------------------------------
try:
    import pynput  # noqa: F401
except Exception:  # noqa: BLE001 — нет X-сервера / не Linux-десктоп
    pynput = _module("pynput")
    mouse = _module("pynput.mouse")
    kb = _module("pynput.keyboard")

    class _Fake:
        def __init__(self, *a, **k):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    class _NamedNS:
        """getattr(ns, 'left') -> объект, str() которого 'Button.left'."""

        def __init__(self, prefix):
            self._prefix = prefix

        def __getattr__(self, name):
            return _named(name, f"{self._prefix}.{name}")

    class _Controller(_Fake):
        position = (0, 0)

        def click(self, *a, **k):
            pass

        def press(self, *a, **k):
            pass

        def release(self, *a, **k):
            pass

        def move(self, *a, **k):
            pass

        def type(self, *a, **k):
            pass

    mouse.Controller = _Controller
    mouse.Listener = _Fake
    mouse.Button = _NamedNS("Button")
    kb.Controller = _Controller
    kb.Listener = _Fake
    kb.Key = _NamedNS("Key")
    kb.KeyCode = type("KeyCode", (), {"from_vk": classmethod(lambda cls, vk: _named(f"vk{vk}", f"<{vk}>"))})
    pynput.mouse = mouse
    pynput.keyboard = kb

# --- pycaw: аудио-библиотека Windows (COM), вне Windows не ставится -------------------------
try:
    import pycaw  # noqa: F401
    import pycaw.pycaw  # noqa: F401
except Exception:  # noqa: BLE001
    pycaw = _module("pycaw")
    pycaw_pycaw = _module("pycaw.pycaw")

    class AudioUtilities:
        @staticmethod
        def GetAllDevices():
            return []

        @staticmethod
        def GetSpeakers():
            return None

        @staticmethod
        def GetMicrophone():
            return None

        @staticmethod
        def SetDefaultDevice(device_id):
            pass

    pycaw_pycaw.AudioUtilities = AudioUtilities
    pycaw.pycaw = pycaw_pycaw
