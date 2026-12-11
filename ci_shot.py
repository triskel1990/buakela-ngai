"""Capture de la fenêtre (CI Linux sous écran virtuel) : python ci_shot.py sortie.png"""
import os
import sys
import tkinter as tk

import gui
import transfert

transfert.P2P = False
relay = transfert.Relay(0, "127.0.0.1").start()
root = tk.Tk()
gui.apply_theme(root)
app = gui.App(root, {"nick": "linux", "server": f"127.0.0.1:{relay.port}", "host": False})
peer = transfert.Client("127.0.0.1", relay.port, "windows", lambda m: None)


def step():
    peer.chat("linux", "Bonjour depuis Windows 👋")
    root.after(1500, shot)


def shot():
    from PIL import ImageGrab
    app.select_user("windows")
    app.entry.insert(0, "Salut depuis Linux !")
    app.send_chat()
    root.update()
    root.after(800, save)


def save():
    from PIL import ImageGrab
    root.update()
    x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
    ImageGrab.grab((x, y, x + w, y + h)).save(sys.argv[1])
    print("capture :", sys.argv[1], w, h)
    os._exit(0)


root.after(2500, step)
root.after(30000, lambda: os._exit(1))  # sécurité : jamais bloqué
root.mainloop()
