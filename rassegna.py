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
  python rassegna.py --script-only --recap   # come sopra, simulando il lunedì con il recap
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
RECAP_ID = "weekend"      # id della sezione con il recap dei giorni di pausa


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


def when_label(d: datetime) -> str:
    return f"{GIORNI[d.weekday()]} {d.day} {MESI[d.month - 1]}, ore {d:%H:%M}"


def fetch_news(cfg: dict, items_factor: float = 1) -> list[dict]:
    """Notizie delle ultime cfg["hours_back"] ore; items_factor moltiplica le voci lette da ogni feed."""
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
        limit = round(feed.get("max_items", cfg.get("max_items_per_feed", 15)) * items_factor)
        for e in parsed.entries:
            ts = e.get("published_parsed") or e.get("updated_parsed")
            published = datetime.fromtimestamp(calendar.timegm(ts), timezone.utc) if ts else None
            if published and published < cutoff:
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
                "pubblicata": when_label(published.astimezone(TZ)) if published else "",
            })
            n += 1
            if n >= limit:
                break
        log(f"  {feed['name']}: {n} notizie")
    return items


# ── 2. Copione ───────────────────────────────────────────────────────────────

def today_label() -> str:
    d = datetime.now(TZ)
    return f"{GIORNI[d.weekday()]} {d.day} {MESI[d.month - 1]} {d.year}"


def pause_days() -> set[int]:
    """Giorni senza rassegna come datetime.weekday() (0 = lunedì).

    Arrivano da GIORNI_PAUSA (1 = lunedì … 7 = domenica), impostata in .github/workflows/rassegna.yml."""
    raw = os.environ.get("GIORNI_PAUSA", "5 6 7").replace(",", " ").split()
    return {int(x) - 1 for x in raw if x.isdigit() and 1 <= int(x) <= 7}


def recap_setup(cfg: dict, force: bool = False) -> dict | None:
    """Il primo giorno dopo una pausa (di solito il lunedì): allarga la finestra delle notizie,
    allunga un po' la puntata e mette in testa alla scaletta la sezione con il recap dei giorni saltati.

    Modifica cfg e restituisce le informazioni sul recap; None nei giorni normali.
    force=True simula il recap in un giorno qualsiasi (per le prove)."""
    rw = cfg.get("recap_weekend") or {}
    if not rw.get("enabled", True) and not force:
        return None
    now = datetime.now(TZ)
    pause = pause_days()
    missed = 0                                    # giorni di pausa consecutivi appena trascorsi
    if force or now.weekday() not in pause:
        while missed < 6 and (now - timedelta(days=missed + 1)).weekday() in pause:
            missed += 1
    if not missed:
        if not force:
            return None
        missed = 3                                # prova in un giorno normale: simula tre giorni saltati

    hours = cfg.get("hours_back", 24)
    cfg["hours_back"] = hours * (missed + 1)
    cfg["podcast"]["target_minutes"] += rw.get("extra_minutes", 10)

    skipped = [GIORNI[(now - timedelta(days=k)).weekday()] for k in range(missed, 0, -1)]
    skipped_txt = skipped[0] if len(skipped) == 1 else ", ".join(skipped[:-1]) + " e " + skipped[-1]
    last = now - timedelta(days=missed + 1)
    last_txt = f"{GIORNI[last.weekday()]} {last.day} {MESI[last.month - 1]}"
    cutoff_txt = when_label(now - timedelta(hours=hours))
    name = rw.get("name", "Il fine settimana")
    words = rw.get("words_per_story", "80-120")

    cfg["categories"] = [{
        "id": RECAP_ID, "name": name, "stories": rw.get("stories", 8), "da_tutte_le_fonti": True,
        "description": (f"Recap dei giorni senza rassegna ({skipped_txt}): i fatti più importanti usciti tra la "
                        f"puntata di {last_txt} e {cutoff_txt}, da tutte le aree della scaletta (mondo, Svizzera, "
                        f"Italia, cronaca…), privilegiando quelli con conseguenze concrete o di cui si continuerà "
                        f"a parlare. Ritmo rapido: circa {words} parole per fatto."),
    }] + [c for c in cfg.get("categories", []) if c["id"] != RECAP_ID]

    prompt = f"""RECAP DEI GIORNI DI PAUSA
La rassegna non è uscita {skipped_txt}: l'ultima puntata è di {last_txt}. Per questo le notizie fornite
coprono circa {cfg['hours_back']} ore e il campo "pubblicata" dice quando è uscita ciascuna.
- Sezione "{name}" (la prima dopo l'apertura): i fatti più importanti usciti prima di {cutoff_txt},
  circa {words} parole per fatto (più brevi delle altre notizie).
- Tutte le altre sezioni: solo le notizie uscite dopo {cutoff_txt}, come in un giorno normale. Se un fatto dei
  giorni precedenti ha sviluppi recenti, raccontalo nella sua sezione con un breve richiamo agli antefatti, non nel recap.
- Ogni fatto compare una sola volta."""
    return {"missed": missed, "skipped": skipped_txt, "name": name, "prompt": prompt,
            "items_factor": rw.get("items_factor", 3)}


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
        if c["id"] not in available and not c.get("da_tutte_le_fonti"):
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

BASE_FIELDS = ("id", "categoria", "fonte", "titolo", "sommario")


def fields(ctx: dict | None, *extra: str) -> tuple[str, ...]:
    """Campi di ogni notizia passati al modello; nel giorno del recap anche la data di pubblicazione."""
    return BASE_FIELDS + (("pubblicata",) if (ctx or {}).get("recap") else ()) + extra


def recap_block(ctx: dict | None) -> str:
    rc = (ctx or {}).get("recap")
    return f"\n{rc['prompt']}\n" if rc else ""


def select_stories(cfg: dict, news: list[dict], ctx: dict | None = None) -> list[tuple[str, list[str]]]:
    """Prima chiamata (leggera): sceglie le notizie dai soli titoli e sommari.

    Restituisce una lista di (sezione, id), nell'ordine della scaletta; ogni gruppo
    è un fatto (anche coperto da più fonti)."""
    fb = feedback_block((ctx or {}).get("feedback", ""), "scegliere le notizie")
    system = f"""Sei il caporedattore di una rassegna stampa radiofonica in {cfg['podcast']['language']}.
Dalle notizie fornite scegli quelle da raccontare oggi, seguendo la scaletta.

SCALETTA
{build_plan(cfg, news)}
{recap_block(ctx)}
Preferisci i fatti più importanti e con conseguenze concrete; evita doppioni
(se più fonti parlano dello stesso fatto, mettile nello stesso gruppo).
Le notizie con categoria "auto" vengono da fonti miste: assegnale tu alla sezione giusta
(es. una notizia svizzera di RSI va in "svizzera", una internazionale in "mondo"); se non
rientrano in nessuna sezione, ignorale. Il campo "categoria" di ogni gruppo è l'id della sezione.
{fb}
Rispondi SOLO con un oggetto JSON valido:
{{"selezione": [{{"categoria": "italia", "ids": ["n3", "n17"]}}]}}
con i gruppi nell'ordine in cui vanno raccontati."""
    sources = [{k: n.get(k, "") for k in fields(ctx)} for n in news]
    if (ctx or {}).get("recap"):              # nel giorno del recap le notizie sono molte di più:
        for s in sources:                     # per sceglierle bastano titolo e inizio del sommario
            s["sommario"] = s["sommario"][:250]
    user = (f"Oggi è {today_label()}. Notizie delle ultime ore:\n\n"
            + json.dumps(sources, ensure_ascii=False, indent=1))
    raw = complete(cfg["llm"], system, user, max_tokens=cfg["llm"].get("selection_max_tokens", 16000))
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

def feedback_block(text: str, purpose: str) -> str:
    if not text:
        return ""
    return (f"\nFEEDBACK DI CHI ASCOLTA (ultimi giorni): usali per {purpose}, senza citarli nel testo.\n"
            f"Le sezioni con più 👎 vanno rese più interessanti, non eliminate; segui le richieste dei commenti\n"
            f"quando sono compatibili con la scaletta.\n{text}\n")


def write_script(cfg: dict, news: list[dict], ctx: dict | None = None) -> tuple[list[tuple[str, str]], list[dict]]:
    """Restituisce (segmenti parlati [(sezione, testo)], notizie scelte con approfondimento e link)."""
    p = cfg["podcast"]
    words = p["target_minutes"] * 150
    ctx = ctx or {}
    section_ids = [c["id"] for c in cfg.get("categories", [])]

    groups = select_stories(cfg, news, ctx) if cfg.get("full_articles", True) else []
    if groups:
        log(f"  scelte {len(groups)} notizie, leggo gli articoli completi…")
        sources = [{k: n.get(k, "") for k in fields(ctx, "testo")}
                   for n in gather_articles(cfg, news, groups)]
        material = "Ecco le notizie scelte, in ordine di scaletta, con il testo completo degli articoli"
    else:
        if cfg.get("full_articles", True):
            log("  ! selezione non riuscita: scrivo dai soli sommari")
        sources = [{k: n.get(k, "") for k in fields(ctx)} for n in news]
        material = "Ecco le notizie delle ultime ore (solo titoli e sommari)"

    fb = feedback_block(ctx.get("feedback", ""), "scegliere cosa approfondire e come raccontarlo")
    rc = ctx.get("recap")
    apertura_recap = (f"\n  Oggi la rassegna torna dopo la pausa di {rc['skipped']}: dopo il meteo dillo in una frase e"
                      f" annuncia che si comincia con «{rc['name']}», il riepilogo dei giorni saltati." if rc else "")
    meteo = ctx.get("meteo") or "Non disponibile oggi: salta il meteo."
    sezioni = ", ".join(section_ids)
    system = f"""Sei un giornalista radiofonico esperto. Scrivi il copione di una rassegna stampa
in {p['language']}, letta da una voce professionale. È una rassegna personale per {p['listener']}
nella scelta dei temi; il tono è quello descritto in STILE.

STILE
{p['style']}

CHI ASCOLTA (serve solo a scegliere e contestualizzare; niente riferimenti personali nel testo)
{p.get('personal_notes', '')}

SCALETTA
{build_plan(cfg, news)}
{recap_block(ctx)}{fb}
METEO
{meteo}

APPROFONDIMENTO
- Lunghezza totale: circa {words} parole. Usale per approfondire, non per aggiungere notizie.
- Ogni notizia delle sezioni principali occupa {p.get('words_per_story', '200-300')} parole: il fatto (chi, cosa, quando, dove),
  i dettagli rilevanti dall'articolo (cifre, dichiarazioni riportate, decisioni), il contesto e gli antefatti,
  le posizioni delle parti in causa, cosa succede adesso e perché conta.
- Per il contesto generale (cos'è un'istituzione, com'è nata una vicenda) puoi usare conoscenze consolidate;
  fatti, cifre, date e citazioni del giorno devono venire SOLO dagli articoli forniti. Non inventare nulla.
- Se un articolo è povero di dettagli, racconta meno piuttosto che riempire con supposizioni.

REGOLE DI SCRITTURA PER L'ASCOLTO
- Apertura: un saluto con la data, poi due frasi sul meteo (se disponibile), poi un breve sommario dei titoli.{apertura_recap}
  Chiusura: un congedo breve.
- Terza persona, registro giornalistico; niente "io" e nessun riferimento personale a chi ascolta.
- Ogni sezione si apre con una breve frase di passaggio (es. "Passiamo alla Svizzera."): tra una sezione
  e l'altra viene inserito automaticamente uno stacco musicale.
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
  "segmenti": [
    {{"sezione": "apertura", "testo": "saluto, meteo e sommario"}},
    {{"sezione": "mondo", "testo": "tutte le notizie della sezione, paragrafi separati da \\n\\n"}},
    {{"sezione": "chiusura", "testo": "congedo"}}
  ],
  "notizie": [
    {{"ids": ["n3"], "categoria": "italia", "titolo": "titolo breve scritto da te",
      "approfondimento": "8-12 frasi con parole tue: fatti, dettagli, contesto, posizioni, prossimi passi"}}
  ]
}}
In "segmenti" metti un elemento per ogni sezione raccontata, nell'ordine della scaletta, più "apertura" e
"chiusura"; "sezione" è uno di: apertura, {sezioni}, chiusura.
In "notizie" elenca, nello stesso ordine del copione, tutte e sole le notizie raccontate.
"ids" sono gli id delle notizie fornite su cui si basa."""
    user = (f"Oggi è {today_label()}. {material}, in formato JSON:\n\n"
            + json.dumps(sources, ensure_ascii=False, indent=1))

    raw = complete(cfg["llm"], system, user)
    data = parse_json(raw)
    segments = [(str(sg.get("sezione", "")), (sg.get("testo") or "").strip())
                for sg in (data or {}).get("segmenti", []) if (sg.get("testo") or "").strip()]
    if not segments and data and data.get("copione"):        # formato vecchio: un unico blocco
        segments = [("apertura", data["copione"].strip())]
    if not segments:
        log("  ! risposta non in JSON: uso il testo come copione, niente PDF oggi")
        return [("apertura", raw.strip())], []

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
    return segments, stories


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
    attempt = 0
    while attempt < 3:
        try:
            r = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {env('OPENROUTER_API_KEY')}",
                         "Content-Type": "application/json",
                         "X-Title": "Rassegna Lia"},
                json=body, timeout=300)
        except requests.RequestException as e:   # connessione caduta o risposta interrotta a metà
            log(f"  ! OpenRouter, connessione interrotta: {type(e).__name__}: {str(e)[:120]}")
            attempt += 1
            if attempt < 3:
                time.sleep(5 * attempt)
            continue
        if not r.ok and _relax_reasoning(o, body, r):
            continue                      # riprova subito, senza contare il tentativo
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
        attempt += 1
        if attempt < 3:
            time.sleep(5 * attempt)
    sys.exit("Generazione del copione fallita su OpenRouter.")


def _relax_reasoning(o: dict, body: dict, r) -> bool:
    """Se OpenRouter rifiuta il parametro di ragionamento, lo ammorbidisce e chiede di riprovare.

    Alcuni modelli (o uno dei fallback, perché OpenRouter controlla tutta la lista `models`) hanno
    il ragionamento obbligatorio e rifiutano effort "none" con un 400. In quel caso si passa a
    "low"; se anche questo viene rifiutato, si toglie il parametro e il modello usa il suo default.
    La scelta resta valida per le chiamate successive dello stesso run."""
    if r.status_code != 400 or "reasoning" not in body:
        return False
    text = r.text.lower()
    if "reasoning" not in text and "effort" not in text:
        return False
    if body["reasoning"].get("effort") == "none":
        log("  ! il modello non permette di spegnere il ragionamento: riprovo con effort \"low\"")
        body["reasoning"] = {"effort": "low"}
        o["reasoning_effort"] = "low"
    else:
        log(f"  ! parametro di ragionamento rifiutato ({r.text[:120]}): uso il default del modello")
        del body["reasoning"]
        o["reasoning_effort"] = None
    return True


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


def tts_samples(cfg: dict, text: str):
    """Testo (già pronunciabile) -> audio mono float32 a 24 kHz, con il motore scelto in config.yaml."""
    import audio

    provider = cfg["tts"].get("provider", "google")
    if provider == "google":
        return _google_tts(cfg, text)
    if provider == "elevenlabs":
        return audio.decode(_elevenlabs(cfg, text))
    if provider == "chatterbox_modal":
        return audio.decode(_chatterbox_modal(cfg, text))
    sys.exit(f"Provider TTS sconosciuto: {provider} (usa 'google', 'elevenlabs' o 'chatterbox_modal')")


def synthesize(cfg: dict, segments: list[tuple[str, str]], dest: Path, cover: Path | None = None) -> None:
    """Voce per ogni sezione + sigla e stacchi -> MP3 con copertina."""
    import audio

    voices, spoken = [], []
    for i, (section, text) in enumerate(segments):
        t = for_speech(text, cfg["tts"])
        spoken.append(f"[{section}]\n{t}")
        voices.append((section, tts_samples(cfg, t)))
        log(f"  sezione {i + 1}/{len(segments)}: {section}")
    dest.with_suffix(".parlato.txt").write_text("\n\n".join(spoken), encoding="utf-8")  # cosa legge la voce
    episode = audio.assemble(voices, cfg.get("sigla", {}), ROOT)
    p = cfg["podcast"]
    audio.encode_mp3(episode, dest, cover=cover, title=f"{p['title']} — {today_label()}", artist=p["title"])
    log(f"  durata: {len(episode) / audio.SR / 60:.1f} minuti")


GOOGLE_TTS = "https://texttospeech.googleapis.com/v1"


def _google_tts(cfg: dict, text: str):
    """Google Cloud Text-to-Speech (voci italiane native). Serve GOOGLE_TTS_API_KEY."""
    import numpy as np

    import audio

    g = cfg["tts"].get("google", {})
    voice = g.get("voice", "it-IT-Chirp3-HD-Charon")
    # limite API: 5000 byte per richiesta -> blocchi di ~2500 caratteri, divisi tra frasi
    parts = chunks(text, limit=g.get("chunk_chars", 2500))
    out = []
    for part in parts:
        body = {
            "input": {"text": part},
            "voice": {"languageCode": "-".join(voice.split("-")[:2]), "name": voice},
            "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": audio.SR,
                            "speakingRate": g.get("speaking_rate", 1.0)},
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
        out.append(audio.decode(base64.b64decode(r.json()["audioContent"])))
        out.append(np.zeros(int(0.25 * audio.SR), dtype=np.float32))     # piccola pausa tra i blocchi
    return np.concatenate(out) if out else np.zeros(0, dtype=np.float32)


def test_voice(cfg: dict) -> None:
    """Elenca le voci italiane disponibili su Google e genera output/prova_voce.mp3."""
    import audio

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
    audio.encode_mp3(_google_tts(cfg, for_speech(sample, cfg["tts"])), dest, title="Prova voce")
    log(f"Audio di prova ({cfg['tts'].get('google', {}).get('voice')}) -> output/{dest.name}")


def _chatterbox_modal(cfg: dict, text: str) -> bytes:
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
    log(f"  {res['audio_seconds']} s di audio generati in {res['generation_seconds']} s "
        f"su GPU (RTF {res['rtf']})")
    return res["mp3"]


def _elevenlabs(cfg: dict, text: str) -> bytes:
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
    return audio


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


def send_telegram(cfg: dict, mp3: Path | None, pdf: Path | None,
                  thumb: Path | None = None, sections: list[tuple[str, str]] | None = None) -> None:
    chat = env("TELEGRAM_CHAT_ID")
    p = cfg["podcast"]
    if mp3:
        with mp3.open("rb") as f:
            files = {"audio": (mp3.name, f, "audio/mpeg")}
            th = thumb.open("rb") if thumb and thumb.exists() else None
            if th:
                files["thumbnail"] = (thumb.name, th, "image/jpeg")
            try:
                _telegram("sendAudio",
                          {"chat_id": chat, "title": f"{p['title']} — {today_label()}",
                           "performer": p["title"]}, files)
            finally:
                if th:
                    th.close()
        log("  audio inviato su Telegram")
    if pdf:
        with pdf.open("rb") as f:
            _telegram("sendDocument",
                      {"chat_id": chat, "caption": "📰 Gli approfondimenti di oggi, con i link alle fonti"},
                      {"document": (pdf.name, f, "application/pdf")})
        log("  PDF inviato su Telegram")
    if sections and cfg.get("feedback", {}).get("enabled", True):
        import feedback

        feedback.send_keyboard(chat, datetime.now(TZ).strftime("%Y-%m-%d"), sections)
        log("  pulsanti di feedback inviati")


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
    ap.add_argument("--recap", action="store_true",
                    help="aggiunge il recap dei giorni di pausa anche se oggi non è il lunedì (per le prove)")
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
    recap_name = (cfg.get("recap_weekend") or {}).get("name", "Il fine settimana")

    recap = recap_setup(cfg, force=args.recap)
    if recap:
        log(f"Oggi c'è il recap dei giorni di pausa ({recap['skipped']}): "
            f"notizie delle ultime {cfg['hours_back']} ore, puntata di circa {cfg['podcast']['target_minutes']} minuti")
    log("Raccolgo le notizie…")
    news = fetch_news(cfg, items_factor=recap["items_factor"] if recap else 1)
    if not news:
        sys.exit("Nessuna notizia raccolta: controlla le fonti in config.yaml.")

    ctx = {"meteo": "", "feedback": "", "recap": recap}
    if (cfg.get("meteo") or {}).get("enabled", True):
        import extras
        ctx["meteo"] = extras.weather(cfg)
        log(f"  {ctx['meteo'] or 'meteo non disponibile'}")
    fb_cfg = cfg.get("feedback") or {}
    if fb_cfg.get("enabled", True) and os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
        import feedback
        entries = feedback.load(fb_cfg.get("days", 30), extra=feedback.peek(os.environ["TELEGRAM_CHAT_ID"]))
        names = {"generale": "Nel complesso", RECAP_ID: recap_name,
                 **{c["id"]: c["name"] for c in cfg.get("categories", [])}}
        ctx["feedback"] = feedback.summary_for_prompt(entries, names)
        log(f"  feedback considerati: {len(entries)}")

    log(f"Scelgo le notizie e scrivo il copione con {llm_label(cfg['llm'])} ({len(news)} notizie)…")
    segments, stories = write_script(cfg, news, ctx)
    script = "\n\n".join(t for _, t in segments)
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

    cover = thumb = None
    if cfg.get("copertina", True):
        import extras
        cover, thumb = extras.cover(OUT, cfg["podcast"]["title"], today_label().capitalize())

    log(f"Genero l'audio ({cfg['tts'].get('provider', 'google')})…")
    mp3 = OUT / f"{stamp}.mp3"
    synthesize(cfg, segments, mp3, cover)
    log(f"  {mp3.stat().st_size / 1e6:.1f} MB -> output/{mp3.name}")
    if args.no_send:
        return

    if cfg["delivery"].get("telegram"):
        names = {c["id"]: c["name"] for c in cfg.get("categories", [])}
        told = [sec for sec, _ in segments if sec in names]
        sections = [(sid, names[sid]) for sid in dict.fromkeys(told)]       # sezioni raccontate oggi
        send_telegram(cfg, mp3, pdf, thumb, sections)
    if cfg["delivery"].get("podcast_feed"):
        update_feed(cfg, mp3, script)
    log("Fatto ☕")


if __name__ == "__main__":
    main()
