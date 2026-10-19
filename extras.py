"""Meteo del giorno (Open-Meteo, gratuito e senza chiave) e copertina dell'episodio."""
from __future__ import annotations

from pathlib import Path

import requests

# Codici meteo WMO usati da Open-Meteo -> descrizione in italiano
WMO = {
    0: "cielo sereno", 1: "prevalentemente sereno", 2: "parzialmente nuvoloso", 3: "coperto",
    45: "nebbia", 48: "nebbia con brina",
    51: "pioviggine leggera", 53: "pioviggine", 55: "pioviggine intensa",
    56: "pioviggine gelata", 57: "pioviggine gelata intensa",
    61: "pioggia debole", 63: "pioggia", 65: "pioggia forte",
    66: "pioggia gelata", 67: "pioggia gelata forte",
    71: "neve debole", 73: "neve", 75: "neve forte", 77: "nevischio",
    80: "rovesci deboli", 81: "rovesci", 82: "rovesci violenti",
    85: "rovesci di neve", 86: "forti rovesci di neve",
    95: "temporale", 96: "temporale con grandine", 99: "temporale con grandine forte",
}


def weather(cfg: dict) -> str:
    """Una riga sul meteo di oggi, da passare al modello. Vuota se il servizio non risponde."""
    m = cfg.get("meteo") or {}
    if not m.get("enabled", True):
        return ""
    try:
        r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=20, params={
            "latitude": m.get("lat", 46.52), "longitude": m.get("lon", 6.63),
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                     "precipitation_probability_max,wind_speed_10m_max",
            "timezone": "Europe/Zurich", "forecast_days": 1})
        r.raise_for_status()
        d = {k: v[0] for k, v in r.json()["daily"].items()}
    except Exception as e:
        print(f"  ! meteo non disponibile: {e}")
        return ""
    desc = WMO.get(d.get("weather_code"), "tempo variabile")
    return (f"Meteo di oggi a {m.get('city', 'Losanna')}: {desc}; minima {round(d['temperature_2m_min'])} gradi, "
            f"massima {round(d['temperature_2m_max'])} gradi; probabilità di pioggia "
            f"{d.get('precipitation_probability_max', 0)} per cento; vento fino a "
            f"{round(d.get('wind_speed_10m_max', 0))} chilometri orari.")


# ── Copertina ────────────────────────────────────────────────────────────────

CREAM = (247, 240, 230)
TERRACOTTA = (180, 83, 42)
COFFEE = (74, 46, 33)
INK = (31, 41, 51)


def _font(size: int, bold: bool = True):
    from PIL import ImageFont

    for name in (("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
                 "/usr/share/fonts/truetype/dejavu/" + ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def cover(dest_dir: Path, title: str, date_label: str) -> tuple[Path, Path]:
    """Crea copertina.jpg (640x640, per l'MP3) e miniatura.jpg (320x320, per Telegram)."""
    from PIL import Image, ImageDraw

    S = 640
    img = Image.new("RGB", (S, S), CREAM)
    d = ImageDraw.Draw(img)

    # cerchio di sfondo e tazzina
    d.ellipse((150, 70, 490, 410), fill=TERRACOTTA)
    d.ellipse((205, 300, 435, 345), fill=(236, 226, 212))                  # piattino
    d.rounded_rectangle((250, 215, 390, 320), radius=38, fill=CREAM)       # tazza
    d.rectangle((250, 215, 390, 250), fill=CREAM)
    d.ellipse((250, 202, 390, 232), fill=COFFEE)                           # caffè
    d.ellipse((380, 238, 430, 288), outline=CREAM, width=12)               # manico
    import math
    for k, x in enumerate((292, 320, 348)):                                # vapore ondulato
        pts = [(x + 8 * math.sin(i / 7 + k), 192 - i * 2.2) for i in range(40)]
        d.line(pts, fill=CREAM, width=7, joint="curve")

    # titolo su due righe e data
    words = title.split()
    half = (len(words) + 1) // 2
    lines = [" ".join(words[:half]), " ".join(words[half:])] if len(words) > 2 else [title]
    y = 438
    for line in lines:
        f = _font(50)
        w = d.textlength(line, font=f)
        d.text(((S - w) / 2, y), line, font=f, fill=INK)
        y += 60
    f = _font(30, bold=False)
    w = d.textlength(date_label, font=f)
    d.text(((S - w) / 2, y + 8), date_label, font=f, fill=TERRACOTTA)

    big = dest_dir / "copertina.jpg"
    small = dest_dir / "miniatura.jpg"
    img.save(big, "JPEG", quality=90)
    img.resize((320, 320), Image.LANCZOS).save(small, "JPEG", quality=85)   # Telegram: max 320 px, < 200 kB
    return big, small
