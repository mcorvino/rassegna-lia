# ☕ Buongiorno Lia — rassegna stampa con la mia voce

Ogni mattina, in automatico:

```
RSS  →  LLM (Claude o qualsiasi modello via OpenRouter)  →  ElevenLabs (la mia voce)  →  Telegram / feed podcast
```

Gira gratis su GitHub Actions; si paga solo l'uso delle API (LLM + sintesi vocale).

---

## Setup (circa 30 minuti, una volta sola)

### 1. Clona la tua voce su ElevenLabs
1. Crea un account su [elevenlabs.io](https://elevenlabs.io).
2. *Voices → Add voice*: scegli **Instant Voice Clone** (bastano pochi minuti di audio) oppure **Professional Voice Clone** (più fedele, serve più materiale).
3. Registrati leggendo un testo in italiano, con tono naturale, in una stanza silenziosa. Più la registrazione somiglia a come vuoi suonare nella rassegna, meglio è.
4. Copia il **Voice ID** e crea una **API key** (*Profile → API keys*).

> Controlla sul sito quali piani includono il voice cloning e l'accesso API.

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

### 5. Prova
*Actions → Rassegna quotidiana → Run workflow*:
- `script-only` → genera solo il copione (costa pochissimo, utile per mettere a punto lo stile). Lo trovi nel log e negli artifact del run.
- `no-send` → genera anche l'MP3, scaricabile dagli artifact, senza mandarlo a Lia.
- `full` → tutto, Lia lo riceve.

Da quel momento parte da sola ogni mattina alle 06:45 (05:45 in inverno: GitHub ragiona in UTC). L'orario si cambia nel `cron` di `.github/workflows/rassegna.yml`.

---

## Personalizzare
Quasi tutto è in `config.yaml`:
- **`style`** e **`personal_notes`**: il cuore della cosa. Scrivi come le parleresti tu: soprannomi, battute vostre, cosa le interessa, cosa evitare.
- **`categories`**: i temi del podcast, nell'ordine in cui vengono letti. Per ognuno: `stories` (quante notizie al massimo) e `minor: true` per i temi da coprire solo se c'è qualcosa di davvero rilevante. Per aggiungere un tema basta una nuova voce con un `id`.
- **`feeds`**: le fonti RSS, ognuna con la sua `category` (l'`id` di un tema). Cerca sul sito del giornale il link "RSS". Le fonti che non rispondono vengono saltate senza bloccare tutto, e se un tema resta senza notizie viene saltato.
- **`target_minutes`**: durata (~150 parole al minuto).
- **`tts`**: `stability` più bassa = più espressiva ma meno stabile; `similarity_boost` più alta = più simile alla tua voce.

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
