# ☕ Buongiorno Lia — rassegna stampa con la mia voce

Dal lunedì al giovedì, ogni mattina, in automatico (il lunedì con il recap del fine settimana; venerdì, sabato e domenica niente rassegna):

```
RSS  →  LLM (Claude o qualsiasi modello via OpenRouter)  →  voce clonata (ElevenLabs oppure Chatterbox open source su Modal)
     →  Telegram: audio (con sigla, meteo e copertina) + PDF con i link alle fonti + pulsanti di feedback
```

👉 **Per la configurazione completa passo passo, segui [GUIDA.md](GUIDA.md).**

Gira gratis su GitHub Actions; si paga solo l'uso delle API (LLM + sintesi vocale).

---

## Setup (circa 30 minuti, una volta sola)

### 1. Clona la tua voce su ElevenLabs
1. Crea un account su [elevenlabs.io](https://elevenlabs.io).
2. *Voices → Add voice*: scegli **Instant Voice Clone** (bastano pochi minuti di audio) oppure **Professional Voice Clone** (più fedele, serve più materiale).
3. Registrati leggendo un testo in italiano, con tono naturale, in una stanza silenziosa. Più la registrazione somiglia a come vuoi suonare nella rassegna, meglio è.
4. Copia il **Voice ID** e crea una **API key** (*Profile → API keys*).

> Controlla sul sito quali piani includono il voice cloning e l'accesso API.

> **Alternativa open source**: invece di ElevenLabs puoi usare Chatterbox Multilingual su una GPU Modal
> (pochi dollari al mese, di solito coperti dai crediti gratuiti). Vedi la sezione *Voce open source* più sotto.

### 2. Scegli il provider LLM
In `config.yaml` → `llm.provider`:

| Provider | Chiave | Modello |
|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` da [console.anthropic.com](https://console.anthropic.com) | `llm.anthropic.model` |
| `openrouter` | `OPENROUTER_API_KEY` da [openrouter.ai/keys](https://openrouter.ai/keys) | `llm.openrouter.model`: copia l'ID esatto da [openrouter.ai/models](https://openrouter.ai/models) |

Con OpenRouter puoi indicare dei `fallback_models`: se il primo modello non risponde, si passa al successivo.
Serve solo la chiave del provider scelto.

### 3. Crea il bot Telegram (consegna privata)
1. Su Telegram scrivi a **@BotFather** → `/newbot` → copia il **token**.
2. Lia apre il bot e gli manda un messaggio qualsiasi.
3. Apri `https://api.telegram.org/bot<TOKEN>/getUpdates` e copia `message.chat.id` → è il **chat ID**.

### 4. Crea il repo e inserisci i segreti
1. Su GitHub: *New repository* → `rassegna-lia`, **privato**.
2. Carica questi file (vedi sotto).
3. *Settings → Secrets and variables → Actions → New repository secret*:
   - `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`
   - `ANTHROPIC_API_KEY` **oppure** `OPENROUTER_API_KEY`
   - `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
   - solo per la voce open source: `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` (al posto delle chiavi ElevenLabs)

### 5. Prova
*Actions → Rassegna quotidiana → Run workflow*:
- `script-only` → genera solo il copione e il PDF (costa pochissimo, utile per mettere a punto lo stile). Lo trovi nel log e negli artifact del run.
- `no-send` → genera anche l'MP3, scaricabile dagli artifact, senza mandarlo a Lia.
- `full` → tutto, Lia lo riceve.
- `prova-recap` → come `script-only`, ma simula la puntata del lunedì con il recap del fine settimana.

Per un avvio puntuale alle 05:30 serve un timer esterno gratuito (cron-job.org) che avvia il workflow: vedi GUIDA.md, Fase 7. Gli avvii programmati di GitHub restano come riserva (GitHub li ritarda anche di ore). L'orario si cambia su cron-job.org.

---

## Personalizzare
Quasi tutto è in `config.yaml`:
- **`style`** e **`personal_notes`**: il cuore della cosa. Scrivi come le parleresti tu: soprannomi, battute vostre, cosa le interessa, cosa evitare.
- **`categories`**: i temi del podcast, nell'ordine in cui vengono letti. Per ognuno: `stories` (quante notizie al massimo) e `minor: true` per i temi da coprire solo se c'è qualcosa di davvero rilevante. Per aggiungere un tema basta una nuova voce con un `id`.
- **`feeds`**: le fonti RSS, ognuna con la sua `category` (l'`id` di un tema). Cerca sul sito del giornale il link "RSS". Le fonti che non rispondono vengono saltate senza bloccare tutto, e se un tema resta senza notizie viene saltato.
- **`target_minutes`**: durata (~150 parole al minuto).
- **`tts`**: `stability` più bassa = più espressiva ma meno stabile; `similarity_boost` più alta = più simile alla tua voce.

## Il PDF di approfondimento
Ogni mattina, subito dopo l'audio, Lia riceve nella stessa chat Telegram un PDF con le notizie del podcast:
per ognuna un titolo, un riassunto un po' più ampio e il link all'articolo originale.
Il modello indica su quali notizie si basa ogni racconto; **i link vengono presi dai feed RSS**, mai scritti dal modello.
Si disattiva con `delivery.pdf: false`. Con `script-only` il PDF si trova comunque negli artifact del run.

## Voce open source (Chatterbox su Modal)
1. Crea un account su [modal.com](https://modal.com) e, dal tuo computer, in un ambiente virtuale: `python3 -m venv .venv && source .venv/bin/activate && pip install modal && modal setup`.
2. Registra 10–30 secondi della tua voce, puliti e senza musica, in `la_mia_voce.wav`.
3. Carica la voce e pubblica il servizio:
   ```bash
   modal volume create rassegna-voce
   modal volume put rassegna-voce la_mia_voce.wav /voce.wav
   modal deploy modal_tts.py
   ```
4. Prova e misura i tempi: `modal run modal_tts.py --text "Buongiorno Lia!"` (crea `prova_voce.mp3`).
5. `modal token new` → aggiungi `MODAL_TOKEN_ID` e `MODAL_TOKEN_SECRET` ai Secrets di GitHub.
6. In `config.yaml`: `tts.provider: chatterbox_modal`. Regola `exaggeration` e `cfg_weight` a orecchio.

Il primo avvio scarica i pesi del modello (qualche minuto); poi restano in cache su Modal.
Ogni audio prodotto da Chatterbox contiene un watermark impercettibile di Resemble AI.

## Opzione feed podcast (facoltativa)
Invece di (o oltre a) Telegram, Lia può abbonarsi a un feed nella sua app di podcast:
1. `delivery.podcast_feed: true` in `config.yaml`.
2. Attiva GitHub Pages (*Settings → Pages → Branch `main`, cartella `/docs`*).
3. Aggiungi la variabile `PAGES_BASE_URL` (*Settings → Secrets and variables → Actions → Variables*), es. `https://<utente>.github.io/rassegna-lia`.
4. Lia aggiunge `<PAGES_BASE_URL>/feed.xml` nell'app (Apple Podcasts: *Aggiungi show tramite URL*; Overcast/Pocket Casts lo supportano).

⚠️ **Privacy**: le pagine GitHub Pages sono pubbliche (anche da repo privati, salvo piani Enterprise). Chiunque abbia il link potrebbe ascoltare la tua voce. Il feed ha `itunes:block` per non finire nei cataloghi, ma non è protetto. Per questo la consegna predefinita è Telegram.

## Test in locale
```bash
pip install -r requirements.txt
cp .env.example .env    # compila le chiavi
set -a; source .env; set +a
python rassegna.py --script-only
```

## Note
- Il prompt chiede al modello di riformulare le notizie con parole proprie e citare la fonte: è un riassunto ad uso privato, non una riproduzione degli articoli.
- La tua voce clonata è un dato sensibile: tieni le chiavi nei Secrets e non condividere il Voice ID.
