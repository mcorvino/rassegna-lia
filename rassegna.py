#!/usr/bin/env python3
"""Rassegna stampa quotidiana per Lia, letta con la tua voce clonata.

Pipeline: RSS -> Claude (selezione + copione) -> ElevenLabs (audio) -> Telegram / feed podcast.

Variabili d'ambiente richieste:
  ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID
  ANTHROPIC_API_KEY  oppure  OPENROUTER_API_KEY (secondo llm.provider)
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID         (se delivery.telegram)
  PAGES_BASE_URL                               (se delivery.podcast_feed)

Uso:
  python rassegna.py                 # pipeline completa
  python rassegna.py --script-only   # solo il copione (nessun costo TTS)
  python rassegna.py --no-send       # genera l'MP3 ma non lo invia
"""
from __future__ import annotations

import argparse
import calendar
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser
import requests
import yaml

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
DOCS = ROOT / "docs"
TZ = ZoneInfo("Europe/Zurich")

MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
        "agosto", "settembre", "ottobre", "novembre", "dicembre"]
GIORNI = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]


def log(msg: str) -> None:
    print(f"[{datetime.now(TZ):%H:%M:%S}] {msg}", flush=True)


def env(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        sys.exit(f"Variabile d'ambiente mancante: {name}")
    return val


# ── 1. Notizie ───────────────────────────────────────────────────────────────

def clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def fetch_news(cfg: dict) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=cfg.get("hours_back", 24))
    items: list[dict] = []
    seen: set[str] = set()   # la stessa notizia può comparire in più feed
    known = {c["id"] for c in cfg.get("categories", [])}
    for feed in cfg["feeds"]:
        cat = feed.get("category", "generale")
        if known and cat not in known:
            log(f"  ! {feed['name']}: categoria '{cat}' non definita in categories")
        try:
            resp = requests.get(feed["url"], timeout=20,
                                headers={"User-Agent": "rassegna-lia/1.0"})
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except Exception as e:  # una fonte che non risponde non blocca le altre
            log(f"  ! {feed['name']}: {e}")
            continue
        n = 0
        for e in parsed.entries:
            ts = e.get("published_parsed") or e.get("updated_parsed")
            if ts and datetime.fromtimestamp(calendar.timegm(ts), timezone.utc) < cutoff:
                continue
            title = clean(e.get("title", ""))
            key = title.lower()
            if not title or key in seen:
                continue
            seen.add(key)
            items.append({
                "categoria": cat,
                "fonte": feed["name"],
                "titolo": title,
                "sommario": clean(e.get("summary", ""))[:500],
            })
            n += 1
            if n >= cfg.get("max_items_per_feed", 15):
                break
        log(f"  {feed['name']}: {n} notizie")
    return items


# ── 2. Copione ───────────────────────────────────────────────────────────────

def today_label() -> str:
    d = datetime.now(TZ)
    return f"{GIORNI[d.weekday()]} {d.day} {MESI[d.month - 1]} {d.year}"


def build_plan(cfg: dict, news: list[dict]) -> str:
    """Scaletta per categoria, nell'ordine di config.yaml."""
    cats = cfg.get("categories") or []
    if not cats:
        return "Scegli 5-8 notizie davvero rilevanti; non elencarle tutte."
    available = {n["categoria"] for n in news}
    lines = ["Segui questa scaletta, nell'ordine indicato, con un passaggio naturale tra una sezione e l'altra:"]
    for i, c in enumerate(cats, 1):
        line = f"{i}. {c['name']} — {c.get('description', '')} Al massimo {c.get('stories', 2)} notizie."
        if c.get("minor"):
            line += (" Sezione MINORE: includila solo se c'è una notizia davvero rilevante;"
                     " al massimo un paio di frasi. Altrimenti saltala senza dirlo.")
        if c["id"] not in available:
            line += " (Oggi non ci sono notizie per questa sezione: saltala senza commentare.)"
        lines.append(line)
    lines.append("Dentro ogni sezione scegli le notizie più importanti, non necessariamente le prime della lista.")
    return "\n".join(lines)


def write_script(cfg: dict, news: list[dict]) -> str:
    p = cfg["podcast"]
    words = p["target_minutes"] * 150
    system = f"""Scrivi il copione di una rassegna stampa audio personale, in {p['language']}.
La legge {p['host']} con la propria voce (sintetizzata) per {p['listener']}. Scrivi in prima persona, come {p['host']}.

STILE
{p['style']}

NOTE PERSONALI (usale con naturalezza, non ogni volta)
{p.get('personal_notes', '')}

SCALETTA
{build_plan(cfg, news)}

REGOLE
- Circa {words} parole in tutto.
- Le notizie arrivano raggruppate per categoria (campo "categoria"): una notizia sta nella sezione della sua categoria.
- Riformula sempre con parole tue: niente frasi copiate dagli articoli.
- Cita la fonte in modo naturale ("secondo l'ANSA...").
- Testo pensato per l'ascolto: frasi brevi, numeri scritti come si pronunciano, niente sigle oscure.
- Solo testo parlato: niente titoli, elenchi puntati, emoji, markdown o indicazioni di regia.
- Separa i blocchi con una riga vuota.
- Non inventare fatti che non sono nelle notizie fornite."""
    user = (f"Oggi è {today_label()}. Ecco le notizie delle ultime ore in formato JSON:\n\n"
            + json.dumps(news, ensure_ascii=False, indent=1))

    return complete(cfg["llm"], system, user)


def llm_label(llm: dict) -> str:
    provider = llm.get("provider", "anthropic")
    return f"{provider}:{llm[provider]['model']}"


def complete(llm: dict, system: str, user: str) -> str:
    """Chiama il provider LLM scelto in config.yaml e restituisce il testo."""
    provider = llm.get("provider", "anthropic")
    if provider == "anthropic":
        return _anthropic(llm, system, user)
    if provider == "openrouter":
        return _openrouter(llm, system, user)
    sys.exit(f"Provider LLM sconosciuto: {provider} (usa 'anthropic' o 'openrouter')")


def _anthropic(llm: dict, system: str, user: str) -> str:
    import anthropic  # importato solo se serve

    client = anthropic.Anthropic(api_key=env("ANTHROPIC_API_KEY"))
    msg = client.messages.create(
        model=llm["anthropic"]["model"],
        max_tokens=llm["max_tokens"],
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return "".join(b.text for b in msg.content if b.type == "text").strip()


def _openrouter(llm: dict, system: str, user: str) -> str:
    """OpenRouter espone un'API compatibile OpenAI (chat/completions)."""
    o = llm["openrouter"]
    body = {
        "model": o["model"],
        "max_tokens": llm["max_tokens"],
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }
    if o.get("fallback_models"):
        body["models"] = [o["model"], *o["fallback_models"]]
    for attempt in range(3):
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {env('OPENROUTER_API_KEY')}",
                     "Content-Type": "application/json",
                     "X-Title": "Rassegna Lia"},
            json=body, timeout=180)
        if r.ok:
            data = r.json()
            if "error" in data:
                log(f"  ! OpenRouter: {data['error']}")
            else:
                log(f"  modello usato: {data.get('model', o['model'])}")
                return (data["choices"][0]["message"]["content"] or "").strip()
        else:
            log(f"  ! OpenRouter {r.status_code}: {r.text[:200]}")
        time.sleep(5 * (attempt + 1))
    sys.exit("Generazione del copione fallita su OpenRouter.")


# ── 3. Audio ─────────────────────────────────────────────────────────────────

def chunks(text: str, limit: int = 2500) -> list[str]:
    """Spezza il testo per paragrafi, sotto il limite di caratteri per richiesta."""
    pieces: list[str] = []
    for para in [x.strip() for x in text.split("\n\n") if x.strip()]:
        if len(para) <= limit:
            pieces.append(para)
            continue
        # paragrafo troppo lungo: lo spezzo per frasi
        buf = ""
        for sent in re.split(r"(?<=[.!?…])\s+", para):
            if buf and len(buf) + len(sent) + 1 > limit:
                pieces.append(buf)
                buf = sent
            else:
                buf = f"{buf} {sent}" if buf else sent
        if buf:
            pieces.append(buf)

    out, cur = [], ""
    for para in pieces:
        if cur and len(cur) + len(para) + 2 > limit:
            out.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        out.append(cur)
    return out


def synthesize(cfg: dict, text: str, dest: Path) -> None:
    t = cfg["tts"]
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{env('ELEVENLABS_VOICE_ID')}"
    headers = {"xi-api-key": env("ELEVENLABS_API_KEY"), "Content-Type": "application/json"}
    parts = chunks(text)
    audio = b""
    for i, part in enumerate(parts):
        body = {
            "text": part,
            "model_id": t["model_id"],
            "voice_settings": {k: t[k] for k in ("stability", "similarity_boost", "style")},
            # contesto per mantenere intonazione coerente tra un blocco e l'altro
            "previous_text": parts[i - 1][-500:] if i > 0 else None,
            "next_text": parts[i + 1][:500] if i + 1 < len(parts) else None,
        }
        for attempt in range(3):
            r = requests.post(url, headers=headers, json=body, timeout=180,
                              params={"output_format": t["output_format"]})
            if r.ok:
                break
            log(f"  ! ElevenLabs {r.status_code}: {r.text[:200]}")
            time.sleep(5 * (attempt + 1))
        else:
            sys.exit("Sintesi vocale fallita.")
        audio += r.content
        log(f"  blocco audio {i + 1}/{len(parts)}")
    dest.write_bytes(audio)


# ── 4. Consegna ──────────────────────────────────────────────────────────────

def send_telegram(cfg: dict, mp3: Path) -> None:
    token, chat = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    with mp3.open("rb") as f:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendAudio",
            data={"chat_id": chat, "title": f"{cfg['podcast']['title']} — {today_label()}",
                  "performer": cfg["podcast"]["host"]},
            files={"audio": (mp3.name, f, "audio/mpeg")}, timeout=120)
    r.raise_for_status()
    log("  inviato su Telegram")


def update_feed(cfg: dict, mp3: Path, script: str) -> None:
    base = env("PAGES_BASE_URL").rstrip("/")
    ep_dir = DOCS / "episodes"
    ep_dir.mkdir(parents=True, exist_ok=True)
    target = ep_dir / mp3.name
    target.write_bytes(mp3.read_bytes())

    episodes = sorted(ep_dir.glob("*.mp3"), reverse=True)
    for old in episodes[cfg["delivery"]["keep_episodes"]:]:
        old.unlink()
        old.with_suffix(".txt").unlink(missing_ok=True)
    target.with_suffix(".txt").write_text(script, encoding="utf-8")

    p = cfg["podcast"]
    items = []
    for ep in sorted(ep_dir.glob("*.mp3"), reverse=True):
        d = datetime.strptime(ep.stem, "%Y-%m-%d").replace(hour=7, tzinfo=TZ)
        desc_file = ep.with_suffix(".txt")
        desc = desc_file.read_text(encoding="utf-8")[:300] if desc_file.exists() else ""
        items.append(f"""    <item>
      <title>{html.escape(f"{GIORNI[d.weekday()].capitalize()} {d.day} {MESI[d.month - 1]}")}</title>
      <description>{html.escape(desc)}…</description>
      <enclosure url="{base}/episodes/{ep.name}" length="{ep.stat().st_size}" type="audio/mpeg"/>
      <guid isPermaLink="false">{ep.stem}</guid>
      <pubDate>{format_datetime(d)}</pubDate>
    </item>""")
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
  <channel>
    <title>{html.escape(p['title'])}</title>
    <link>{base}</link>
    <language>it</language>
    <description>Rassegna stampa quotidiana per {html.escape(p['listener'])}</description>
    <itunes:author>{html.escape(p['host'])}</itunes:author>
    <itunes:block>Yes</itunes:block>
{chr(10).join(items)}
  </channel>
</rss>
"""
    (DOCS / "feed.xml").write_text(feed, encoding="utf-8")
    log(f"  feed aggiornato: {base}/feed.xml")


# ── Main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--script-only", action="store_true")
    ap.add_argument("--no-send", action="store_true")
    args = ap.parse_args()

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    stamp = datetime.now(TZ).strftime("%Y-%m-%d")

    log("Raccolgo le notizie…")
    news = fetch_news(cfg)
    if not news:
        sys.exit("Nessuna notizia raccolta: controlla le fonti in config.yaml.")

    log(f"Scrivo il copione con {llm_label(cfg['llm'])} ({len(news)} notizie)…")
    script = write_script(cfg, news)
    (OUT / f"{stamp}.txt").write_text(script, encoding="utf-8")
    log(f"  {len(script.split())} parole -> output/{stamp}.txt")
    if args.script_only:
        print("\n" + script)
        return

    log("Genero l'audio con la tua voce…")
    mp3 = OUT / f"{stamp}.mp3"
    synthesize(cfg, script, mp3)
    log(f"  {mp3.stat().st_size / 1e6:.1f} MB -> output/{mp3.name}")
    if args.no_send:
        return

    if cfg["delivery"].get("telegram"):
        send_telegram(cfg, mp3)
    if cfg["delivery"].get("podcast_feed"):
        update_feed(cfg, mp3, script)
    log("Fatto ☕")


if __name__ == "__main__":
    main()
