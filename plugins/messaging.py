"""Send a message in Telegram or WhatsApp — always asks for confirmation first.

"Напиши маме что я опоздаю на 10 минут"           -> Telegram (default)
"Напиши Ахмаду в ватсап: буду через час"          -> WhatsApp
"Onamga telegramda yoz: kechikaman"
"Message mom that I'll be 10 minutes late"         -> English
"ママに遅れると伝えて"                                -> Japanese
"""

import re
import sys

from core import Ctx, ask_confirm, skill

_WA = re.compile(r"(ватсап|вотсап|вацап|whatsapp|vatsap|votsap|ワッツアップ)")


def _backend(name: str):
    return sys.modules.get(f"jarvis_plugin_{name}")


@skill(
    "messaging.send",
    title={"ru": "Написать сообщение (Telegram/WhatsApp, с подтверждением)",
           "uz": "Xabar yozish (Telegram/WhatsApp, tasdiq bilan)"},
    patterns={
        "ru": [r"^(?:джарвис )?(?:напиши|отправь|скинь|передай)(?: сообщение)?(?: в (?:телеграм\w*|ватсап\w*|вотсап\w*|whatsapp))? "
               r"(\w+(?: \w+)?)(?: в (?:телеграм\w*|ватсап\w*|вотсап\w*|whatsapp))?(?: что|:)\s*(.+)$",
               r"^(?:джарвис )?(?:напиши|отправь)(?: сообщение)? (\w+)(?: в (?:телеграм\w*|ватсап\w*|вотсап\w*|whatsapp))? (.+)$"],
        "uz": [r"^(?:jarvis )?(\w+?)(?:ga|ka|qa)? (?:telegramda |telegramdan |whatsappda |vatsapda )?(?:yoz|xabar yubor|ayt)\w*:? (.+)$"],
        "en": [r"^(?:jarvis )?(?:message|text|write|send)(?: a message)? (?:to )?(\w+)(?: (?:on|in|via) (?:telegram|whatsapp))?(?: that| saying|:)\s*(.+)$",
               r"^(?:jarvis )?(?:write|send|message) (?:to )?(\w+)(?: (?:on|in|via) (?:telegram|whatsapp))? (.+)$"],
        "ja": [r"^(?:ジャービス[、,!！\s]*)?(?:テレグラム|ワッツアップ)?で?(\S+)\s*に\s*[「「]?(.+?)と?(?:送って|書いて|送信して|伝えて)(?:ください|くれ)?$",
               r"^(?:ジャービス[、,!！\s]*)?(\S+)\s*に\s*[「「]?(.+?)と?(?:送って|書いて|伝えて)(?:ください|くれ)?$"],
    },
    examples={"ru": ["Напиши маме что я опоздаю", "Напиши Ахмаду в ватсап: буду через час"],
              "uz": ["Onamga telegramda yoz: kechikaman"],
              "en": ["Message mom that I'll be 10 minutes late"],
              "ja": ["ママに遅れると伝えて"]},
    priority=35,
)
def send(ctx: Ctx):
    who, text = ctx.group(1), ctx.group(2)
    if not who or not text:
        return None
    if who.lower() in ("qayd", "zametka", "eslatma", "note", "memo", "メモ"):      # «Qayd yoz …» is a note, not a message to someone called Qayd
        return None
    use_wa = bool(_WA.search(ctx.norm))
    tg, wa = _backend("telegram"), _backend("whatsapp")
    backend = wa if use_wa else tg
    if use_wa and (wa is None or not wa.connected()):
        return ctx.t("WhatsApp не подключён. Откройте окно Джарвиса → «Подключения» → WhatsApp.",
                     "WhatsApp ulanmagan. Jarvis oynasi → «Подключения» → WhatsApp.",
                     "WhatsApp is not connected. Open the Jarvis window → Connections → WhatsApp.",
                     "WhatsAppは接続されていません。ジャーヴィスのウィンドウ → 接続 → WhatsApp。")
    if backend is None or not backend.connected():
        # fall back to whichever messenger is connected
        backend = next((b for b in (tg, wa) if b and b.connected()), None)
        if backend is None:
            return ctx.t("Ни Telegram, ни WhatsApp не подключены. Подключите их в окне Джарвиса → «Подключения».",
                         "Telegram ham, WhatsApp ham ulanmagan.",
                         "Neither Telegram nor WhatsApp is connected. Connect them in the Jarvis window → Connections.",
                         "TelegramもWhatsAppも接続されていません。ジャーヴィスのウィンドウ → 接続 で接続してください。")
    app = "WhatsApp" if backend is wa else "Telegram"
    # keep the user's original wording of the message
    m = re.search(re.escape(text.split()[0]) if text.split() else "", ctx.text, re.IGNORECASE) if text.split() else None
    body = ctx.text[m.start():].strip() if m else text
    try:
        name = backend.resolve_name(who)
    except Exception as e:  # noqa: BLE001
        return ctx.t(f"{app}: ошибка — {e}", f"{app}: xato — {e}", f"{app}: error — {e}", f"{app}: エラー — {e}")
    if not name:
        return ctx.t(f"Не нашёл «{who}» в {app}.", f"{app}da «{who}» topilmadi.",
                     f"I couldn't find \"{who}\" in {app}.", f"{app}で「{who}」が見つかりません。")

    def do_send() -> str:
        sent_to = backend.send(name, body)
        return ctx.t(f"Отправил в {app}: {sent_to}.", f"{app}da yuborildi: {sent_to}.",
                     f"Sent in {app}: {sent_to}.", f"{app}で送信しました：{sent_to}。")

    return ask_confirm(ctx, ctx.t(f"Отправить в {app} для {name}: «{body}»? Скажите да или нет.",
                                  f"{app}da {name}ga yuboraymi: «{body}»? Ha yoki yo'q deng.",
                                  f"Send to {name} in {app}: \"{body}\"? Say yes or no.",
                                  f"{app}の{name}に「{body}」を送りますか？はい/いいえで答えてください。"), do_send)
