"""Stage 46: links with names, made in the chat: «когда я говорю универ задачи, открывай https://…» opens the page afterwards."""
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402

CLASSROOM = "https://classroom.google.com/h/st"


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def fresh():
    s36.setup()
    al = sys.modules["jarvis_plugin_aliases"]
    al.FILE = Path(tempfile.mkdtemp()) / "a.json"
    return al


def say(text):
    return core.route(text, "ru", "текст", core.CONFIG)


def test_the_address_is_read_from_the_raw_text():
    al = fresh()
    check("the first web address, as typed", al.extract_url("открывай https://Classroom.google.com/h/st?x=1.") == "https://Classroom.google.com/h/st?x=1")
    check("an address without the scheme gets one", al.extract_url("сайт mail.google.com") == "https://mail.google.com")
    check("no address: nothing", al.extract_url("включи музыку") == "")
    for text in (f"Когда я говорю универ задачи, открывай {CLASSROOM}", f"когда я говорю «универ задачи» открой {CLASSROOM}",
                 f"Запомни ссылку универ задачи {CLASSROOM}", f"Запомни ссылку универ задачи - {CLASSROOM}", f"по команде универ задачи открывай {CLASSROOM}",
                 f"Джарвис, когда я говорю универ задачи, заходи на {CLASSROOM}"):
        check(f"«{text[:48]}…» gives the name and the address", al.parse_link(text) == ("универ задачи", CLASSROOM))


def test_a_link_made_in_the_chat_opens_by_its_name():
    al = fresh()
    sk = {s.name: s for s in core.SKILLS}
    opened = []
    with mock.patch.object(al.webbrowser, "open", lambda u: opened.append(u) or True):
        reply = say(f"Когда я говорю универ задачи, открывай {CLASSROOM}")
        check("it is remembered and says so", "универ задачи" in reply and CLASSROOM in reply and al.load()[0].get("url") == CLASSROOM)
        check("the router sends such a phrase to the link skill", sk["link.add"].patterns["ru"][0].search(core.normalize(f"Когда я говорю универ задачи, открывай {CLASSROOM}", "ru")))
        say("универ задачи")
        check("the name opens the page", opened == [CLASSROOM])
        say("Открой универ задачи")
        check("«открой» + the name works too", opened == [CLASSROOM, CLASSROOM])
        check("«мои ссылки» lists it", "универ задачи" in say("Мои ссылки"))
        check("the link is deleted by name", "удалена" in say("Удали ссылку универ задачи") and not al.load())
        say("универ задачи")
        check("after deleting, nothing opens", opened == [CLASSROOM, CLASSROOM])


def test_a_link_added_in_the_window_works_the_same():
    al = fresh()
    item = al.upsert("почта", "https://mail.google.com")
    check("an address as the command becomes a link", item.get("url") == "https://mail.google.com")
    check("a command with words stays a command", "url" not in al.upsert("погнали", "включи режим игры"))
    check("a command with an address and words stays a command", "url" not in al.upsert("утро", "открой почту https://mail.google.com и включи музыку"))


def test_an_own_word_for_open_something_and_chains():
    al = fresh()
    check("no address: an ordinary own word", "открой почту" in say("Когда я говорю письма, открой почту") and al.find("письма")["command"] == "открой почту")
    al.upsert("вечер", "включи музыку потом пауза")
    with mock.patch.object(core, "route", wraps=core.route) as r:
        core.route("вечер", "ru", "текст", core.CONFIG)
    asked = [c.args[0] for c in r.call_args_list]
    check("«потом» makes a chain: each part is run", "включи музыку" in asked and "пауза" in asked)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage46: all passed")
