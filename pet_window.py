"""The desktop pet: a small creature that walks above the taskbar and shows what Jarvis is doing.

Its own process (started by plugins/pet.py) so it never slows the voice. It asks Jarvis for his state twice a second:
called (recording) → it stops and looks up with «!», thinking → «…», speaking → its mouth moves; happy → it hops, sad → it
droops and walks slowly, sleepy → it sits and sleeps. Drag it with the mouse, a click strokes it, double click opens Jarvis,
right click: feed, stroke, hide. It gets hungry over the hours and shows it. Three looks, all drawn here: bot, cat, slime. It closes itself when Jarvis stops.
"""
from __future__ import annotations

import ctypes
import json
import math
import random
import sys
import threading
import time
import tkinter as tk
import urllib.request
from ctypes import wintypes

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 50778
KIND = sys.argv[2] if len(sys.argv) > 2 else "bot"
COLOR = sys.argv[3] if len(sys.argv) > 3 else "#4cc9ff"
URL = f"http://127.0.0.1:{PORT}/api/pet"
KEY = "#010203"
W, H = 120, 118
HAPPY = {"happy", "laugh", "love", "proud", "surprised"}
SAD = {"sad", "cry", "offended", "angry", "scared"}
STATE = {"status": "idle", "emotion": "neutral", "alive": time.time(), "quit": False, "hunger": 0, "event": "", "event_at": 0.0}
FX = {"kind": "", "t0": -10.0, "seen": 0.0}


def poll() -> None:
    while not STATE["quit"]:
        try:
            with urllib.request.urlopen(URL, timeout=2) as r:
                d = json.loads(r.read().decode("utf-8"))
            if not d.get("on", True):
                STATE["quit"] = True
            STATE.update(status=d.get("status", "idle"), emotion=d.get("emotion", "neutral"), alive=time.time(),
                         hunger=int(d.get("hunger", 0)), event=d.get("event", ""), event_at=float(d.get("event_at", 0)))
        except Exception:  # noqa: BLE001 — Jarvis is restarting or stopped
            if time.time() - STATE["alive"] > 30:
                STATE["quit"] = True
        time.sleep(0.5)


def post(body: dict) -> None:
    try:
        req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "X-Jarvis": "1"})
        urllib.request.urlopen(req, timeout=3).close()
    except Exception:  # noqa: BLE001
        pass


def work_area() -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)   # SPI_GETWORKAREA
    return r.left, r.top, r.right, r.bottom


def shade(c: str, k: float) -> str:
    c = c.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    f = (lambda v: int(min(255, v * k))) if k >= 1 else (lambda v: int(v * k))
    return f"#{f(r):02x}{f(g):02x}{f(b):02x}"


def draw(c: tk.Canvas, t: float, pose: dict) -> None:
    c.delete("all")
    st, emo = pose["status"], pose["emotion"]
    face = -1 if pose["dir"] < 0 else 1
    hop = abs(math.sin(t * 9)) * 10 if emo in HAPPY else 0
    step = math.sin(t * 10) * 3 if pose["walking"] else 0
    sit = 8 if emo == "sleepy" or pose["sitting"] else 0
    cx, base = W / 2, H - 6 - hop
    body, dark, light = COLOR, shade(COLOR, 0.55), shade(COLOR, 1.35)
    c.create_oval(cx - 30, H - 9, cx + 30, H - 3, fill="#202020", outline="")            # shadow
    if KIND == "cat":
        top = base - 62 + sit
        c.create_oval(cx - 30, top + 18, cx + 30, base, fill=body, outline=dark, width=2)
        c.create_polygon(cx - 24, top + 24, cx - 20, top, cx - 6, top + 16, fill=body, outline=dark, width=2)
        c.create_polygon(cx + 24, top + 24, cx + 20, top, cx + 6, top + 16, fill=body, outline=dark, width=2)
        tail = math.sin(t * 3) * 10
        c.create_line(cx - 30 * face, base - 14, cx - 46 * face, base - 30 + tail, width=6, fill=dark, capstyle="round", smooth=True)
        for dx in (-14, 14):
            c.create_line(cx + dx, base - 2, cx + dx + step * (1 if dx > 0 else -1), base + 2, width=6, fill=dark, capstyle="round")
        ey = top + 36
    elif KIND == "slime":
        squish = math.sin(t * 4) * 3 + (4 if pose["walking"] else 0) * math.sin(t * 10)
        top = base - 52 + sit + squish
        c.create_polygon(cx - 36, base, cx - 34, top + 22, cx - 18, top, cx + 18, top, cx + 34, top + 22, cx + 36, base,
                         smooth=True, fill=body, outline=dark, width=2)
        c.create_oval(cx - 20, top + 8, cx - 8, top + 16, fill=light, outline="")
        ey = top + 26
    else:   # bot
        top = base - 66 + sit
        c.create_line(cx, top + 6, cx, top - 6, fill=dark, width=3)
        glow = "#ffd166" if st == "recording" else "#ff6b6b" if st == "thinking" else light
        c.create_oval(cx - 5, top - 12, cx + 5, top - 2, fill=glow, outline="")
        c.create_oval(cx - 28, top + 4, cx + 28, top + 48, fill=body, outline=dark, width=2)
        c.create_rectangle(cx - 18, top + 44, cx + 18, base - 8, fill=dark, outline="")
        for dx in (-11, 11):
            c.create_line(cx + dx, base - 8, cx + dx + step * (1 if dx > 0 else -1), base, width=6, fill=dark, capstyle="round")
        ey = top + 22
    # eyes
    look = -4 if st == "recording" else 0
    ex = 4 * face
    sleepy = emo == "sleepy"
    blink = (t % 4) < 0.12 or sleepy
    for dx in (-11, 11):
        x = cx + dx + ex
        if blink:
            c.create_line(x - 5, ey, x + 5, ey, width=3, fill="#10151c", capstyle="round")
        elif emo in SAD:
            c.create_oval(x - 4, ey - 3 + look, x + 4, ey + 6 + look, fill="#10151c", outline="")
            c.create_line(x - 6, ey - 8 - (dx > 0) * 2, x + 6, ey - 8 - (dx < 0) * 2, width=2, fill="#10151c")
        else:
            c.create_oval(x - 5, ey - 6 + look, x + 5, ey + 6 + look, fill="#10151c", outline="")
            c.create_oval(x - 1, ey - 4 + look, x + 2, ey - 1 + look, fill="#ffffff", outline="")
    if emo == "cry":
        c.create_oval(cx - 15 + ex, ey + 8 + (t * 30) % 14, cx - 11 + ex, ey + 14 + (t * 30) % 14, fill="#7fd3ff", outline="")
    # mouth
    my = ey + 13
    if st == "speaking":
        o = 2 + abs(math.sin(t * 18)) * 6
        c.create_oval(cx - 5 + ex, my - o / 2, cx + 5 + ex, my + o / 2, fill="#10151c", outline="")
    elif emo in HAPPY:
        c.create_arc(cx - 8 + ex, my - 8, cx + 8 + ex, my + 4, start=200, extent=140, style="arc", width=2, outline="#10151c")
    elif emo in SAD:
        c.create_arc(cx - 7 + ex, my, cx + 7 + ex, my + 9, start=20, extent=140, style="arc", width=2, outline="#10151c")
    else:
        c.create_line(cx - 4 + ex, my, cx + 4 + ex, my, width=2, fill="#10151c")
    # feeding and petting
    k, age = FX["kind"], t - FX["t0"]
    if k == "pet" and 0 <= age < 1.6:
        for i in range(3):
            c.create_text(cx - 20 + i * 20, 30 - age * 25 - i * 6, text="♥", font=("Segoe UI", 13, "bold"), fill="#ff6b9a")
    elif k == "feed" and 0 <= age < 1.6:
        fy = 6 + age * 120
        if fy < base - 20:
            c.create_oval(cx - 7, fy - 5, cx + 7, fy + 5, fill="#d98c4a", outline="#8a4f1f")
        else:
            c.create_text(cx + 26 * face, 22, text="ням!", font=("Segoe UI", 10, "bold"), fill="#ffffff")
    # bubble
    hungry = pose.get("hunger", 0) >= 70
    mark = "!" if st == "recording" else "…" if st == "thinking" else "z" if sleepy else "🍖" if hungry else ""
    if mark:
        bx, by = cx + 30 * face, 14
        c.create_oval(bx - 13, by - 11, bx + 13, by + 11, fill="#ffffff", outline=dark)
        emoji = mark == "🍖"
        c.create_text(bx, by, text=mark, font=("Segoe UI Emoji" if emoji else "Segoe UI", 11 if emoji else 12, "bold"), fill="#10151c")


def main() -> None:
    threading.Thread(target=poll, daemon=True).start()
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.config(bg=KEY)
    root.attributes("-transparentcolor", KEY)
    c = tk.Canvas(root, width=W, height=H, bg=KEY, highlightthickness=0)
    c.pack()
    left, _top, right, bottom = work_area()
    pose = {"x": float(right - W - 220), "dir": -1, "walking": False, "sitting": False, "until": 0.0, "status": "idle",
            "emotion": "neutral", "drag": None, "y": float(bottom - H)}

    def press(e):
        pose["drag"] = (e.x, e.y)
        pose["moved"] = False

    def move(e):
        if pose["drag"]:
            pose["moved"] = True
            pose["x"] = root.winfo_pointerx() - pose["drag"][0]
            pose["y"] = min(bottom - H, root.winfo_pointery() - pose["drag"][1])

    def release(_e):
        if not pose.get("moved"):                # a click, not a drag: stroke it
            care("pet")
        pose["drag"] = None

    def care(what: str) -> None:
        FX.update(kind=what, t0=time.time() - t0)
        threading.Thread(target=post, args=({"do": what},), daemon=True).start()

    menu = tk.Menu(root, tearoff=0)
    menu.add_command(label="Покормить", command=lambda: care("feed"))
    menu.add_command(label="Погладить", command=lambda: care("pet"))
    menu.add_separator()
    menu.add_command(label="Открыть Джарвиса", command=lambda: post({"do": "open"}))
    menu.add_command(label="Спрятать", command=lambda: (post({"do": "hide"}), root.destroy()))

    c.bind("<ButtonPress-1>", press)
    c.bind("<B1-Motion>", move)
    c.bind("<ButtonRelease-1>", release)
    c.bind("<Double-Button-1>", lambda _e: post({"do": "open"}))
    c.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
    t0 = time.time()

    def tick():
        if STATE["quit"]:
            root.destroy()
            return
        now = time.time()
        pose["status"], pose["emotion"], pose["hunger"] = STATE["status"], STATE["emotion"], STATE["hunger"]
        if STATE["event"] and STATE["event_at"] != FX["seen"]:        # fed or stroked by voice
            FX.update(kind=STATE["event"], t0=now - t0, seen=STATE["event_at"])
        busy = pose["status"] in ("recording", "thinking", "speaking")
        calm = pose["emotion"] == "sleepy"
        if now > pose["until"]:                       # choose what to do next: walk somewhere or stay a bit
            pose["walking"] = not calm and random.random() < 0.55
            pose["sitting"] = not pose["walking"] and random.random() < 0.4
            if pose["walking"]:
                pose["dir"] = random.choice((-1, 1))
            pose["until"] = now + random.uniform(2.5, 7)
        if pose["drag"] is None:
            if pose["y"] < bottom - H:                # dropped in the air: fall back down
                pose["y"] = min(bottom - H, pose["y"] + 14)
            if pose["walking"] and not busy:
                speed = 0.6 if pose["emotion"] in SAD else 1.6
                pose["x"] += speed * pose["dir"]
                if pose["x"] < left or pose["x"] > right - W:
                    pose["dir"] *= -1
                    pose["x"] = max(left, min(right - W, pose["x"]))
        draw(c, now - t0, {**pose, "walking": pose["walking"] and not busy and pose["drag"] is None})
        root.geometry(f"{W}x{H}+{int(pose['x'])}+{int(pose['y'])}")
        root.after(50, tick)

    tick()
    root.mainloop()
    STATE["quit"] = True


if __name__ == "__main__":
    main()
