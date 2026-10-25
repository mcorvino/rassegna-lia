#!/usr/bin/env python3
"""Feedback di Lia via Telegram: pulsanti 👍/👎 per sezione e commenti liberi.

Come funziona
- Dopo ogni rassegna il bot manda un messaggio con i pulsanti per sezione.
- Telegram conserva per 24 ore i tocchi sui pulsanti e i messaggi ricevuti dal bot.
- Questo script (workflow "Raccogli feedback", ogni 3 ore) li scarica, tiene solo quelli della
  chat di TELEGRAM_CHAT_ID, li aggiunge a data/feedback.jsonl, segna ✓ sul pulsante scelto,
  risponde "Ricevuto" ai commenti e aggiorna il riepilogo leggibile data/FEEDBACK.md.
- Ogni mattina rassegna.py legge i feedback degli ultimi giorni (summary_for_prompt) e li passa
  al modello per scegliere e raccontare le notizie.

Uso:  python feedback.py            # raccoglie e salva
"""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
LOG = DATA / "feedback.jsonl"
STATE = DATA / "telegram_offset.json"
SUMMARY = DATA / "FEEDBACK.md"
TZ = ZoneInfo("Europe/Zurich")
API = "https://api.telegram.org/bot{token}/{method}"


def _api(method: str, **params) -> dict:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    r = requests.post(API.format(token=token, method=method), json=params, timeout=40)
    return r.json() if r.content else {}


# ── Invio della tastiera di voto (chiamato da rassegna.py) ──────────────────

def keyboard(date: str, sections: list[tuple[str, str]]) -> dict:
    """sections: [(id, nome)]. Una riga per sezione, più una riga "nel complesso"."""
    rows = [[{"text": f"👍 Nel complesso", "callback_data": f"fb|{date}|generale|up"},
             {"text": f"👎 Nel complesso", "callback_data": f"fb|{date}|generale|down"}]]
    for sid, name in sections:
        rows.append([{"text": f"👍 {name}", "callback_data": f"fb|{date}|{sid}|up"[:64]},
                     {"text": f"👎 {name}", "callback_data": f"fb|{date}|{sid}|down"[:64]}])
    return {"inline_keyboard": rows}


def send_keyboard(chat_id: str, date: str, sections: list[tuple[str, str]]) -> None:
    text = ("☕ Com'era la rassegna di oggi?\n"
            "Vota le sezioni qui sotto oppure scrivimi un commento in questa chat "
            "(es. «più notizie sulla Svizzera romanda»): ne terrò conto nelle prossime puntate.\n"
            "La spunta ✓ sul voto compare entro qualche ora.")
    res = _api("sendMessage", chat_id=chat_id, text=text, reply_markup=keyboard(date, sections))
    if not res.get("ok"):
        print(f"  ! tastiera feedback non inviata: {res}")


# ── Lettura degli aggiornamenti ─────────────────────────────────────────────

def _offset() -> int:
    try:
        return json.loads(STATE.read_text())["offset"]
    except Exception:
        return 0


def parse(updates: list[dict], chat_id: str) -> list[dict]:
    """Aggiornamenti Telegram -> voci di feedback (solo dalla chat autorizzata)."""
    out = []
    for u in updates:
        cq = u.get("callback_query")
        if cq:
            msg = cq.get("message") or {}
            if str(msg.get("chat", {}).get("id")) != str(chat_id):
                continue
            parts = (cq.get("data") or "").split("|")
            if len(parts) == 4 and parts[0] == "fb":
                out.append({"ts": datetime.now(TZ).isoformat(timespec="seconds"), "type": "vote",
                            "date": parts[1], "section": parts[2], "value": parts[3],
                            "_cq": cq})
            continue
        m = u.get("message")
        if m and str(m.get("chat", {}).get("id")) == str(chat_id):
            text = (m.get("text") or "").strip()
            if text and not text.startswith("/"):
                ts = datetime.fromtimestamp(m.get("date", 0), TZ).isoformat(timespec="seconds")
                out.append({"ts": ts, "type": "comment", "text": text[:1000], "_msg": m})
    return out


def peek(chat_id: str) -> list[dict]:
    """Legge i feedback non ancora raccolti, senza consumarli (usato da rassegna.py)."""
    try:
        res = _api("getUpdates", offset=_offset(), timeout=0,
                   allowed_updates=["message", "callback_query"])
        return parse(res.get("result", []), chat_id)
    except Exception as e:
        print(f"  ! feedback non leggibili: {e}")
        return []


def load(days: int = 30, extra: list[dict] | None = None) -> list[dict]:
    entries = []
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    entries += [{k: v for k, v in e.items() if not k.startswith("_")} for e in (extra or [])]
    since = datetime.now(TZ) - timedelta(days=days)
    return [e for e in entries if datetime.fromisoformat(e["ts"]) >= since]


# ── Riepilogo ───────────────────────────────────────────────────────────────

def tally(entries: list[dict]) -> dict[str, dict[str, int]]:
    """Voti per sezione: per ogni (giorno, sezione) conta solo l'ultimo voto."""
    last: dict[tuple[str, str], str] = {}
    for e in sorted((e for e in entries if e["type"] == "vote"), key=lambda e: e["ts"]):
        last[(e["date"], e["section"])] = e["value"]
    counts: dict[str, dict[str, int]] = defaultdict(lambda: {"up": 0, "down": 0})
    for (_, section), value in last.items():
        counts[section][value] += 1
    return dict(counts)


def summary_for_prompt(entries: list[dict], names: dict[str, str]) -> str:
    """Testo da dare al modello. Vuoto se non ci sono feedback."""
    if not entries:
        return ""
    lines = []
    votes = tally(entries)
    if votes:
        lines.append("Voti per sezione (👍 piaciuta / 👎 non piaciuta):")
        for sid, c in votes.items():
            lines.append(f"- {names.get(sid, sid)}: {c['up']} 👍, {c['down']} 👎")
    comments = [e for e in entries if e["type"] == "comment"][-15:]
    if comments:
        lines.append("Commenti (dal più vecchio al più recente; i più recenti contano di più):")
        for e in comments:
            lines.append(f"- {e['ts'][:10]}: «{e['text']}»")
    return "\n".join(lines)


def write_summary(entries: list[dict], names: dict[str, str]) -> None:
    votes = tally(entries)
    md = ["# Feedback di Lia (ultimi 30 giorni)", "",
          f"_Aggiornato: {datetime.now(TZ):%d.%m.%Y %H:%M}_", "",
          "| Sezione | 👍 | 👎 |", "|---|---|---|"]
    for sid, c in sorted(votes.items(), key=lambda kv: -(kv[1]["up"] - kv[1]["down"])):
        md.append(f"| {names.get(sid, sid)} | {c['up']} | {c['down']} |")
    md += ["", "## Commenti", ""]
    for e in reversed([e for e in entries if e["type"] == "comment"]):
        md.append(f"- **{e['ts'][:16].replace('T', ' ')}** — {e['text']}")
    SUMMARY.write_text("\n".join(md) + "\n", encoding="utf-8")


# ── Raccolta (workflow ogni 3 ore) ──────────────────────────────────────────

def _mark_vote(kb: list[list[dict]], chosen: str) -> None:
    """Segna ✓ sul pulsante scelto (e lo toglie dall'altro della stessa riga)."""
    for row in kb:
        if chosen in [b.get("callback_data") for b in row]:
            for b in row:
                b["text"] = b["text"].replace(" ✓", "")
                if b.get("callback_data") == chosen:
                    b["text"] += " ✓"


def collect() -> int:
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    res = _api("getUpdates", offset=_offset(), timeout=0, allowed_updates=["message", "callback_query"])
    if not res.get("ok"):
        sys.exit(f"getUpdates fallito: {res}")
    updates = res.get("result", [])
    entries = parse(updates, chat_id)
    DATA.mkdir(exist_ok=True)
    keyboards: dict[int, tuple[int, list]] = {}          # message_id -> (chat_id, tastiera aggiornata)
    with LOG.open("a", encoding="utf-8") as f:
        for e in entries:
            if e["type"] == "vote":
                cq = e["_cq"]
                msg = cq.get("message") or {}
                kb = keyboards.get(msg.get("message_id"), (None, None))[1] or \
                    (msg.get("reply_markup") or {}).get("inline_keyboard")
                if kb:
                    _mark_vote(kb, cq.get("data"))
                    keyboards[msg["message_id"]] = (msg["chat"]["id"], kb)
                _api("answerCallbackQuery", callback_query_id=cq["id"], text="Voto registrato, grazie!")
            else:
                _api("sendMessage", chat_id=chat_id, text="📝 Ricevuto, grazie! Ne terrò conto dalla prossima rassegna.",
                     reply_parameters={"message_id": e["_msg"]["message_id"]})
            f.write(json.dumps({k: v for k, v in e.items() if not k.startswith("_")},
                               ensure_ascii=False) + "\n")
    for mid, (cid, kb) in keyboards.items():
        _api("editMessageReplyMarkup", chat_id=cid, message_id=mid, reply_markup={"inline_keyboard": kb})
    if updates:
        STATE.write_text(json.dumps({"offset": updates[-1]["update_id"] + 1}))
        _api("getUpdates", offset=updates[-1]["update_id"] + 1, timeout=0)   # conferma a Telegram
    import yaml
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    names = {"generale": "Nel complesso",
             "weekend": (cfg.get("recap_weekend") or {}).get("name", "Il fine settimana"),  # recap del lunedì
             **{c["id"]: c["name"] for c in cfg.get("categories", [])}}
    if entries or not SUMMARY.exists():
        write_summary(load(), names)
    print(f"Raccolti {len(entries)} feedback ({len(updates)} aggiornamenti Telegram)")
    return len(entries)


if __name__ == "__main__":
    collect()
