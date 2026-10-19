#!/usr/bin/env python3
"""Rassegna stampa quotidiana per Lia, letta da una voce sintetica professionale.

Pipeline: RSS -> LLM sceglie le notizie -> testo completo degli articoli -> LLM scrive copione e
approfondimenti -> sintesi vocale (Google, ElevenLabs o Chatterbox) -> Telegram / feed podcast.

Variabili d'ambiente richieste:
  ANTHROPIC_API_KEY  oppure  OPENROUTER_API_KEY (secondo llm.provider)
  GOOGLE_TTS_API_KEY                           (se tts.provider = google)
  ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID      (se tts.provider = elevenlabs)
  MODAL_TOKEN_ID, MODAL_TOKEN_SECRET           (se tts.provider = chatterbox_modal)
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID         (se delivery.telegram)
  PAGES_BASE_URL                               (se delivery.podcast_feed)

Uso:
  python rassegna.py                 # pipeline completa
  python rassegna.py --script-only   # solo il copione (nessun costo TTS)
  python rassegna.py --no-send       # genera l'MP3 ma non lo invia
  python rassegna.py --test-telegram # verifica solo il bot Telegram
  python rassegna.py --test-voce     # elenca le voci italiane Google e genera un audio di prova
"""
from __future__ import annotations

import argparse
import base64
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
        if known and cat not in known and cat != "auto":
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
                "id": f"n{len(items) + 1}",
                "categoria": cat,
                "fonte": feed["name"],
                "titolo": title,
                "sommario": clean(e.get("summary", ""))[:500],
                "link": e.get("link", ""),
            })
            n += 1
            if n >= feed.get("max_items", cfg.get("max_items_per_feed", 15)):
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
    if "auto" in available:                       # fonti miste: possono coprire qualsiasi sezione
        available |= {c["id"] for c in cats}
    lines = ["Segui questa scaletta, nell'ordine indicato, con un passaggio naturale tra una sezione e l'altra:"]
    for i, c in enumerate(cats, 1):
        line = f"{i}. {c['name']} — {c.get('description', '')} Al massimo {c.get('stories', 2)} notizie."
        if c.get("minor"):
            line += (" Sezione MINORE: includila solo se ci sono notizie davvero rilevanti,"
                     " trattate in modo più breve (circa 100 parole ciascuna). Altrimenti saltala senza dirlo.")
        if c["id"] not in available:
            line += " (Oggi non ci sono notizie per questa sezione: saltala senza commentare.)"
        lines.append(line)
    lines.append("Dentro ogni sezione scegli le notizie più importanti, non necessariamente le prime della lista.")
    return "\n".join(lines)


def parse_json(text: str) -> dict | None:
    """Estrae il primo oggetto JSON dalla risposta (anche se dentro ```json ... ```)."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


# ── 2a. Selezione delle notizie ──────────────────────────────────────────────

def select_stories(cfg: dict, news: list[dict]) -> list[tuple[str, list[str]]]:
    """Prima chiamata (leggera): sceglie le notizie dai soli titoli e sommari.

    Restituisce una lista di (sezione, id), nell'ordine della scaletta; ogni gruppo
    è un fatto (anche coperto da più fonti)."""
    system = f"""Sei il caporedattore di una rassegna stampa radiofonica in {cfg['podcast']['language']}.
Dalle notizie fornite scegli quelle da raccontare oggi, seguendo la scaletta.

SCALETTA
{build_plan(cfg, news)}

Preferisci i fatti più importanti e con conseguenze concrete; evita doppioni
(se più fonti parlano dello stesso fatto, mettile nello stesso gruppo).
Le notizie con categoria "auto" vengono da fonti miste: assegnale tu alla sezione giusta
(es. una notizia svizzera di RSI va in "svizzera", una internazionale in "mondo"); se non
rientrano in nessuna sezione, ignorale. Il campo "categoria" di ogni gruppo è l'id della sezione.

Rispondi SOLO con un oggetto JSON valido:
{{"selezione": [{{"categoria": "italia", "ids": ["n3", "n17"]}}]}}
con i gruppi nell'ordine in cui vanno raccontati."""
    sources = [{k: n[k] for k in ("id", "categoria", "fonte", "titolo", "sommario")} for n in news]
    user = (f"Oggi è {today_label()}. Notizie delle ultime ore:\n\n"
            + json.dumps(sources, ensure_ascii=False, indent=1))
    raw = complete(cfg["llm"], system, user, max_tokens=4000)
    data = parse_json(raw)
    known = {n["id"] for n in news}
    sections = {c["id"] for c in cfg.get("categories", [])}
    if data:
        lists = [(g.get("categoria", ""), g.get("ids", [])) for g in data.get("selezione", [])]
    else:   # risposta incompleta: recupero comunque i gruppi già scritti
        lists = [(cat, re.findall(r'"(n\d+)"', ids)) for cat, ids in re.findall(
            r'"categoria"\s*:\s*"([^"]*)"\s*,\s*"ids"\s*:\s*\[([^\]]*)\]', raw)]
        if lists:
            log(f"  ! selezione incompleta: recuperati {len(lists)} gruppi")
    by_id = {n["id"]: n for n in news}
    groups, used = [], set()
    for cat, ids in lists:
        ids = [i for i in ids if i in known and i not in used]
        if not ids:
            continue
        used.update(ids)
        if cat not in sections:                   # sezione mancante o inventata: uso quella del feed
            cat = by_id[ids[0]]["categoria"]
        if cat == "auto":
            continue
        groups.append((cat, ids))
    return groups


def article_text(url: str, max_chars: int) -> str:
    """Testo completo dell'articolo (vuoto se la pagina non si legge)."""
    if not url:
        return ""
    try:
        import trafilatura

        r = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0 (rassegna-lia)"})
        r.raise_for_status()
        text = trafilatura.extract(r.text, include_comments=False, include_tables=False,
                                   favor_precision=True) or ""
    except Exception as e:
        log(f"  ! articolo non leggibile ({url[:60]}…): {e}")
        return ""
    return re.sub(r"\n{3,}", "\n\n", text).strip()[:max_chars]


def gather_articles(cfg: dict, news: list[dict], groups: list[tuple[str, list[str]]]) -> list[dict]:
    """Per le notizie scelte scarica il testo completo degli articoli."""
    by_id = {n["id"]: n for n in news}
    max_chars = cfg.get("article_max_chars", 6000)
    chosen, ok = [], 0
    for cat, ids in groups:
        for i in ids[:2]:                         # al massimo due fonti per fatto
            n = dict(by_id[i])
            n["categoria"] = cat
            n["testo"] = article_text(n.get("link", ""), max_chars)
            ok += bool(n["testo"])
            chosen.append(n)
    log(f"  testo completo letto per {ok}/{len(chosen)} articoli")
    return chosen


# ── 2b. Copione ──────────────────────────────────────────────────────────────

def write_script(cfg: dict, news: list[dict]) -> tuple[str, list[dict]]:
    """Restituisce (copione da leggere, notizie scelte con approfondimento e link)."""
    p = cfg["podcast"]
    words = p["target_minutes"] * 150

    groups = select_stories(cfg, news) if cfg.get("full_articles", True) else []
    if groups:
        log(f"  scelte {len(groups)} notizie, leggo gli articoli completi…")
        sources = [{k: n.get(k, "") for k in ("id", "categoria", "fonte", "titolo", "sommario", "testo")}
                   for n in gather_articles(cfg, news, groups)]
        material = "Ecco le notizie scelte, in ordine di scaletta, con il testo completo degli articoli"
    else:
        if cfg.get("full_articles", True):
            log("  ! selezione non riuscita: scrivo dai soli sommari")
        sources = [{k: n[k] for k in ("id", "categoria", "fonte", "titolo", "sommario")} for n in news]
        material = "Ecco le notizie delle ultime ore (solo titoli e sommari)"

    system = f"""Sei un giornalista radiofonico esperto. Scrivi il copione di una rassegna stampa
in {p['language']}, letta da una voce professionale. È una rassegna personale per {p['listener']}
nella scelta dei temi; il tono è quello descritto in STILE.

STILE
{p['style']}

CHI ASCOLTA (serve solo a scegliere e contestualizzare; niente riferimenti personali nel testo)
{p.get('personal_notes', '')}

SCALETTA
{build_plan(cfg, news)}

APPROFONDIMENTO
- Lunghezza totale: circa {words} parole. Usale per approfondire, non per aggiungere notizie.
- Ogni notizia delle sezioni principali occupa {p.get('words_per_story', '200-300')} parole: il fatto (chi, cosa, quando, dove),
  i dettagli rilevanti dall'articolo (cifre, dichiarazioni riportate, decisioni), il contesto e gli antefatti,
  le posizioni delle parti in causa, cosa succede adesso e perché conta.
- Per il contesto generale (cos'è un'istituzione, com'è nata una vicenda) puoi usare conoscenze consolidate;
  fatti, cifre, date e citazioni del giorno devono venire SOLO dagli articoli forniti. Non inventare nulla.
- Se un articolo è povero di dettagli, racconta meno piuttosto che riempire con supposizioni.

REGOLE DI SCRITTURA PER L'ASCOLTO
- Apertura: un saluto con la data e un breve sommario dei titoli. Chiusura: un congedo breve.
- Terza persona, registro giornalistico; niente "io" e nessun riferimento personale a chi ascolta.
- Le sezioni sono introdotte da un passaggio parlato chiaro (es. "Passiamo alla Svizzera.").
- Riformula sempre con parole tue: niente frasi copiate dagli articoli. Cita la fonte in modo naturale.
- Frasi di lunghezza media, chiare; numeri, date e importi scritti come si pronunciano
  ("tre virgola cinque per cento", "due miliardi di euro").
- Sigle nel copione scritte come si pronunciano: lettera per lettera "ci-gi-i-elle" (CGIL), "pi-di" (PD),
  "u-e" (UE); come parola con la sola iniziale maiuscola: Nato, Istat, Onu, Inps.
  Nel campo "approfondimento" (testo scritto) usa invece le sigle normali.
- Solo testo parlato: niente titoli, elenchi, emoji, markdown o indicazioni di regia. Blocchi separati da una riga vuota.

FORMATO DI RISPOSTA
Rispondi SOLO con un oggetto JSON valido, senza altro testo:
{{
  "copione": "il testo parlato completo, paragrafi separati da \\n\\n",
  "notizie": [
    {{"ids": ["n3"], "categoria": "italia", "titolo": "titolo breve scritto da te",
      "approfondimento": "8-12 frasi con parole tue: fatti, dettagli, contesto, posizioni, prossimi passi"}}
  ]
}}
In "notizie" elenca, nello stesso ordine del copione, tutte e sole le notizie raccontate.
"ids" sono gli id delle notizie fornite su cui si basa."""
    user = (f"Oggi è {today_label()}. {material}, in formato JSON:\n\n"
            + json.dumps(sources, ensure_ascii=False, indent=1))

    raw = complete(cfg["llm"], system, user)
    data = parse_json(raw)
    if not data or not data.get("copione"):
        log("  ! risposta non in JSON: uso il testo come copione, niente PDF oggi")
        return raw.strip(), []

    by_id = {n["id"]: n for n in news}
    stories = []
    for s in data.get("notizie", []):
        refs = [by_id[i] for i in s.get("ids", []) if i in by_id]  # solo link reali dai feed
        stories.append({
            "categoria": s.get("categoria") or (refs[0]["categoria"] if refs else ""),
            "titolo": s.get("titolo", ""),
            "approfondimento": s.get("approfondimento", ""),
            "fonti": [{"nome": r["fonte"], "titolo": r["titolo"], "link": r["link"]} for r in refs],
        })
    return data["copione"].strip(), stories


def llm_label(llm: dict) -> str:
    provider = llm.get("provider", "anthropic")
    return f"{provider}:{llm[provider]['model']}"


def complete(llm: dict, system: str, user: str, max_tokens: int | None = None) -> str:
    """Chiama il provider LLM scelto in config.yaml e restituisce il testo.

    Se la risposta viene tagliata per limite di lunghezza, riprova una volta con un limite doppio."""
    provider = llm.get("provider", "anthropic")
    call = {"anthropic": _anthropic, "openrouter": _openrouter}.get(provider)
    if not call:
        sys.exit(f"Provider LLM sconosciuto: {provider} (usa 'anthropic' o 'openrouter')")
    limit = max_tokens or llm["max_tokens"]
    text, truncated = call(llm, system, user, limit)
    if truncated:
        log(f"  ! risposta troncata a {limit} token: riprovo con {limit * 2}")
        text, truncated = call(llm, system, user, limit * 2)
        if truncated:
            log("  ! risposta ancora troncata: aumenta llm.max_tokens in config.yaml")
    return text


def _anthropic(llm: dict, system: str, user: str, max_tokens: int) -> tuple[str, bool]:
    import anthropic  # importato solo se serve

    client = anthropic.Anthropic(api_key=env("ANTHROPIC_API_KEY"))
    msg = client.messages.create(
        model=llm["anthropic"]["model"],
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    return text, msg.stop_reason == "max_tokens"


def _openrouter(llm: dict, system: str, user: str, max_tokens: int) -> tuple[str, bool]:
    """OpenRouter espone un'API compatibile OpenAI (chat/completions)."""
    o = llm["openrouter"]
    body = {
        "model": o["model"],
        "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
    }
    if o.get("fallback_models"):
        body["models"] = [o["model"], *o["fallback_models"]]
    if o.get("json_mode", True):          # tutte le chiamate si aspettano un oggetto JSON
        body["response_format"] = {"type": "json_object"}
    if o.get("reasoning_effort"):         # "none" = niente ragionamento nascosto (consuma token e tempo)
        body["reasoning"] = {"effort": o["reasoning_effort"]}
    for attempt in range(3):
        r = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {env('OPENROUTER_API_KEY')}",
                     "Content-Type": "application/json",
                     "X-Title": "Rassegna Lia"},
            json=body, timeout=300)
        if r.ok:
            data = r.json()
            if "error" in data:
                log(f"  ! OpenRouter: {data['error']}")
            else:
                choice = data["choices"][0]
                content = (choice["message"].get("content") or "").strip()
                usage = data.get("usage") or {}
                reasoning = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
                log(f"  modello usato: {data.get('model', o['model'])} "
                    f"({usage.get('completion_tokens', '?')} token in uscita"
                    + (f", di cui {reasoning} di ragionamento)" if reasoning else ")"))
                truncated = choice.get("finish_reason") == "length"
                if truncated:
                    log(f"  ! testo ricevuto prima del taglio: {len(content)} caratteri")
                return content, truncated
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


LETTERE = {"A": "a", "B": "bi", "C": "ci", "D": "di", "E": "e", "F": "effe", "G": "gi",
           "H": "acca", "I": "i", "J": "i lunga", "K": "cappa", "L": "elle", "M": "emme",
           "N": "enne", "O": "o", "P": "pi", "Q": "cu", "R": "erre", "S": "esse", "T": "ti",
           "U": "u", "V": "vu", "W": "doppia vu", "X": "ics", "Y": "ipsilon", "Z": "zeta"}
ROMANI = re.compile(r"^M{0,4}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")


def for_speech(text: str, tts_cfg: dict) -> str:
    """Rende il copione pronunciabile: sigle e parole difficili come si leggono in italiano.

    1. tts.pronunce: sostituzioni esplicite (hanno la precedenza);
    2. sigle in maiuscolo rimaste: quelle in tts.sigle_parola si leggono come parola
       (NATO -> Nato), le altre lettera per lettera (CGIL -> ci-gi-i-elle).
       I numeri romani (Leone XIV) restano come sono.
    """
    for src, dst in (tts_cfg.get("pronunce") or {}).items():
        text = re.sub(rf"(?<![\w-]){re.escape(str(src))}(?![\w-])", str(dst), text)
    as_word = {w.upper() for w in tts_cfg.get("sigle_parola") or []}

    def fix(m: re.Match) -> str:
        tok = m.group(0)
        if ROMANI.match(tok):
            return tok
        if tok in as_word:
            return tok.capitalize()
        return "-".join(LETTERE[c] for c in tok)

    if tts_cfg.get("sigle_automatiche", True):
        text = re.sub(r"(?<![\w-])[A-Z]{2,6}(?![\w-])", fix, text)
    return text


def synthesize(cfg: dict, text: str, dest: Path) -> None:
    """Sceglie il motore vocale indicato in config.yaml (tts.provider)."""
    text = for_speech(text, cfg["tts"])
    (dest.with_suffix(".parlato.txt")).write_text(text, encoding="utf-8")  # cosa legge davvero la voce
    provider = cfg["tts"].get("provider", "google")
    if provider == "google":
        return _google_tts(cfg, text, dest)
    if provider == "elevenlabs":
        return _elevenlabs(cfg, text, dest)
    if provider == "chatterbox_modal":
        return _chatterbox_modal(cfg, text, dest)
    sys.exit(f"Provider TTS sconosciuto: {provider} (usa 'google', 'elevenlabs' o 'chatterbox_modal')")


GOOGLE_TTS = "https://texttospeech.googleapis.com/v1"


def _google_tts(cfg: dict, text: str, dest: Path) -> None:
    """Google Cloud Text-to-Speech (voci italiane native). Serve GOOGLE_TTS_API_KEY."""
    g = cfg["tts"].get("google", {})
    voice = g.get("voice", "it-IT-Chirp3-HD-Charon")
    # limite API: 5000 byte per richiesta -> blocchi di ~2500 caratteri, divisi tra frasi
    parts = chunks(text, limit=g.get("chunk_chars", 2500))
    audio = b""
    for i, part in enumerate(parts):
        body = {
            "input": {"text": part},
            "voice": {"languageCode": "-".join(voice.split("-")[:2]), "name": voice},
            "audioConfig": {"audioEncoding": "MP3", "speakingRate": g.get("speaking_rate", 1.0)},
        }
        for attempt in range(3):
            r = requests.post(f"{GOOGLE_TTS}/text:synthesize",
                              params={"key": env("GOOGLE_TTS_API_KEY")}, json=body, timeout=120)
            if r.ok:
                break
            log(f"  ! Google TTS {r.status_code}: {r.text[:300]}")
            if r.status_code in (400, 403):      # errore di configurazione: inutile riprovare
                sys.exit("Sintesi vocale Google fallita: controlla chiave API e nome della voce.")
            time.sleep(5 * (attempt + 1))
        else:
            sys.exit("Sintesi vocale Google fallita.")
        audio += base64.b64decode(r.json()["audioContent"])
        log(f"  blocco audio {i + 1}/{len(parts)}")
    dest.write_bytes(audio)
    log(f"  voce: {voice}")


def test_voice(cfg: dict) -> None:
    """Elenca le voci italiane disponibili su Google e genera output/prova_voce.mp3."""
    r = requests.get(f"{GOOGLE_TTS}/voices", params={"languageCode": "it-IT",
                                                     "key": env("GOOGLE_TTS_API_KEY")}, timeout=30)
    if not r.ok:
        sys.exit(f"Google TTS ha risposto {r.status_code}: {r.text[:300]}")
    voices = sorted(r.json().get("voices", []), key=lambda v: v["name"])
    log(f"Voci italiane disponibili ({len(voices)}):")
    for v in voices:
        if any(t in v["name"] for t in ("Chirp3-HD", "Neural2", "Wavenet", "Studio")):
            log(f"  {v['name']:<32} {v.get('ssmlGender', '').lower()}")
    sample = ("Buongiorno. È domenica diciotto ottobre e questa è la rassegna stampa. "
              "Secondo l'Istat l'inflazione a settembre è scesa all'uno virgola sei per cento. "
              "La CGIL annuncia uno sciopero generale; la BCE lascia i tassi invariati, "
              "mentre il cambio tra euro e franco resta stabile a zero virgola novantaquattro. "
              "Passiamo alla Svizzera: il Consiglio federale ha presentato il preventivo per il prossimo anno.")
    OUT.mkdir(exist_ok=True)
    dest = OUT / "prova_voce.mp3"
    _google_tts(cfg, for_speech(sample, cfg["tts"]), dest)
    log(f"Audio di prova -> output/{dest.name}")


def _chatterbox_modal(cfg: dict, text: str, dest: Path) -> None:
    """Chatterbox su GPU Modal (vedi modal_tts.py). Servono MODAL_TOKEN_ID/SECRET."""
    import modal  # importato solo se serve

    c = cfg["tts"].get("chatterbox", {})
    env("MODAL_TOKEN_ID"), env("MODAL_TOKEN_SECRET")
    TTS = modal.Cls.from_name("rassegna-tts", "TTS")
    # Chatterbox rende meglio con blocchi brevi, di poche frasi
    res = TTS().synthesize.remote(chunks(text, limit=c.get("chunk_chars", 300)),
                                  language=c.get("language", "it"),
                                  exaggeration=c.get("exaggeration", 0.5),
                                  cfg_weight=c.get("cfg_weight", 0.5))
    dest.write_bytes(res["mp3"])
    log(f"  {res['audio_seconds']} s di audio generati in {res['generation_seconds']} s "
        f"su GPU (RTF {res['rtf']})")


def _elevenlabs(cfg: dict, text: str, dest: Path) -> None:
    t = cfg["tts"]["elevenlabs"]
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

def _telegram(method: str, data: dict, files: dict) -> None:
    token = env("TELEGRAM_BOT_TOKEN")
    for attempt in range(3):
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                          data=data, files=files, timeout=120)
        if r.ok:
            return
        log(f"  ! Telegram {r.status_code}: {r.text[:200]}")
        time.sleep(5 * (attempt + 1))
        for f in files.values():
            f[1].seek(0)
    sys.exit(f"Invio Telegram fallito ({method}).")


def send_telegram(cfg: dict, mp3: Path | None, pdf: Path | None) -> None:
    chat = env("TELEGRAM_CHAT_ID")
    p = cfg["podcast"]
    if mp3:
        with mp3.open("rb") as f:
            _telegram("sendAudio",
                      {"chat_id": chat, "title": f"{p['title']} — {today_label()}",
                       "performer": p["title"]},
                      {"audio": (mp3.name, f, "audio/mpeg")})
        log("  audio inviato su Telegram")
    if pdf:
        with pdf.open("rb") as f:
            _telegram("sendDocument",
                      {"chat_id": chat, "caption": "📰 Gli approfondimenti di oggi, con i link alle fonti"},
                      {"document": (pdf.name, f, "application/pdf")})
        log("  PDF inviato su Telegram")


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
    <itunes:author>{html.escape(p.get('host', p['title']))}</itunes:author>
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
    ap.add_argument("--test-telegram", action="store_true",
                    help="manda solo un messaggio di prova per verificare il bot")
    ap.add_argument("--test-voce", action="store_true",
                    help="elenca le voci italiane Google e genera un audio di prova")
    args = ap.parse_args()

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    if args.test_telegram:
        r = requests.post(f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/sendMessage",
                          data={"chat_id": env("TELEGRAM_CHAT_ID"),
                                "text": f"☕ Prova riuscita! Da domani qui arriverà «{cfg['podcast']['title']}»."},
                          timeout=30)
        if not r.ok:
            sys.exit(f"Telegram ha risposto {r.status_code}: {r.text[:300]}")
        log("Messaggio di prova inviato ✔")
        return
    if args.test_voce:
        test_voice(cfg)
        return
    OUT.mkdir(exist_ok=True)
    stamp = datetime.now(TZ).strftime("%Y-%m-%d")

    log("Raccolgo le notizie…")
    news = fetch_news(cfg)
    if not news:
        sys.exit("Nessuna notizia raccolta: controlla le fonti in config.yaml.")

    log(f"Scelgo le notizie e scrivo il copione con {llm_label(cfg['llm'])} ({len(news)} notizie)…")
    script, stories = write_script(cfg, news)
    (OUT / f"{stamp}.txt").write_text(script, encoding="utf-8")
    (OUT / f"{stamp}.json").write_text(json.dumps(stories, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
    log(f"  {len(script.split())} parole, {len(stories)} notizie -> output/{stamp}.txt")

    pdf = None
    if stories and cfg["delivery"].get("pdf", True):
        from pdf_report import build_pdf
        pdf = build_pdf(OUT / f"Rassegna-{stamp}.pdf", stories, cfg.get("categories", []),
                        cfg["podcast"]["title"], today_label(), cfg["podcast"]["listener"])
        log(f"  PDF -> output/{pdf.name}")
    if args.script_only:
        print("\n" + script)
        return

    log(f"Genero l'audio ({cfg['tts'].get('provider', 'google')})…")
    mp3 = OUT / f"{stamp}.mp3"
    synthesize(cfg, script, mp3)
    log(f"  {mp3.stat().st_size / 1e6:.1f} MB -> output/{mp3.name}")
    if args.no_send:
        return

    if cfg["delivery"].get("telegram"):
        send_telegram(cfg, mp3, pdf)
    if cfg["delivery"].get("podcast_feed"):
        update_feed(cfg, mp3, script)
    log("Fatto ☕")


if __name__ == "__main__":
    main()
