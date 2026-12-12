"""Уведомление Windows (тост) без сторонних библиотек: через встроенный PowerShell и WinRT.

Текст передаётся в переменных окружения, а не в строке команды — никакой подстановки кода.
"""
from __future__ import annotations

import os
import subprocess
import sys

APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
SCRIPT = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml('<toast><visual><binding template="ToastGeneric"><text></text><text></text></binding></visual></toast>')
$t = $x.GetElementsByTagName('text')
$t.Item(0).AppendChild($x.CreateTextNode('Джарвис · ' + $env:JV_TITLE)) > $null
$t.Item(1).AppendChild($x.CreateTextNode($env:JV_TEXT)) > $null
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:JV_APP).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def toast(title: str, text: str) -> bool:
    if sys.platform != "win32":
        return False
    env = {**os.environ, "JV_TITLE": str(title)[:80], "JV_TEXT": str(text)[:300], "JV_APP": APP_ID}
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", SCRIPT], env=env,
                           capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
