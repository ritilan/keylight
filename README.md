# Key Light Control

A native GTK4 / Libadwaita desktop app for controlling [Elgato Key Light Air](https://www.elgato.com/uk/en/p/key-light-air) devices on Linux.

No browser, no container — just a lightweight standalone GUI that sits on your desktop.

![Platform](https://img.shields.io/badge/platform-Linux-blue)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![GTK](https://img.shields.io/badge/GTK-4%20%2F%20Libadwaita-green)

![Key Light Control screenshot](screenshot.png)

## Features

- Auto-discovers Key Light Air devices via mDNS and subnet scan
- Power toggle, brightness (0–100 %), and colour temperature (2900–7000 K) per light
- Polls device state every 5 seconds; shows online / offline status
- Native GNOME look via Libadwaita

## Requirements

- Python 3.12+
- GTK4 + Libadwaita (`python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`)
- `requests` and `zeroconf` Python packages

On Ubuntu:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
pip3 install requests zeroconf --break-system-packages
```

## Run

```bash
python3 keylight.py
```

## Desktop shortcut

```bash
cp keylight.desktop ~/.local/share/applications/
```
