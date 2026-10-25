# Guida passo passo: dalla prima configurazione alla prima rassegna per Lia

Seguendo questa guida in ordine, alla fine Lia riceverà ogni mattina su Telegram
la rassegna stampa letta con la tua voce, più un PDF con gli approfondimenti e i link alle fonti.

**Tempo totale**: circa 1 ora (più il tempo per registrare la voce).
**Cosa ti serve**: un account GitHub, Telegram sul telefono (tuo e di Lia), una carta di credito per le API.

| Fase | Cosa fai | Tempo |
|---|---|---|
| 1 | Crei il repository su GitHub e carichi i file | 10 min |
| 2 | Personalizzi `config.yaml` | 10 min |
| 3 | Crei il bot Telegram e trovi il chat ID di Lia | 10 min |
| 4 | Prendi la chiave del modello linguistico (LLM) | 5 min |
| 5 | Scegli la voce: italiana di Google (consigliata), oppure clonata (ElevenLabs / Modal) | 15–30 min |
| 6 | Inserisci le chiavi nei Secrets di GitHub | 5 min |
| 7 | Fai le 4 prove in ordine e attivi la rassegna | 15 min |

> 💡 Mentre segui la guida, tieni aperto un file di testo privato (es. Note sul Mac)
> per appuntarti temporaneamente token e chiavi. Alla fase 6 li copi su GitHub e poi cancelli la nota.

---

## Fase 1 — Repository su GitHub

1. Vai su [github.com/new](https://github.com/new).
2. **Repository name**: `rassegna-lia` · seleziona **Private** · non aggiungere README.
3. Clicca **Create repository**.
4. Nella pagina del repo vuoto clicca **uploading an existing file**.
5. Scompatta `rassegna-lia.zip` sul computer e trascina **tutto il contenuto** della cartella
   (non la cartella stessa) nella pagina.
   - ⚠️ **Cartella nascosta `.github`**: su Mac il Finder non la mostra. Premi `Cmd + Maiusc + .`
     per vedere i file nascosti e assicurati di trascinare anche `.github`. Senza di lei la rassegna non parte mai.
6. Clicca **Commit changes**.
7. Verifica: nella tab **Actions** del repo devi vedere il workflow **Rassegna quotidiana**.
   Se non c'è, la cartella `.github` non è stata caricata: ripeti il punto 5 solo per lei.

> Alternativa da terminale, se preferisci:
> ```bash
> cd rassegna-lia
> git init -b main && git add -A && git commit -m "Prima versione"
> git remote add origin https://github.com/<TUO-UTENTE>/rassegna-lia.git
> git push -u origin main
> ```

---

## Fase 2 — Personalizza `config.yaml`

Su GitHub apri `config.yaml` e clicca l'icona della matita ✏️ per modificarlo.

1. **`host`**: sostituisci `"Il tuo nome"` con il nome con cui ti presenti a Lia.
2. **`style`** e **`personal_notes`**: è la parte che rende il podcast *tuo*. Scrivi come le parleresti:
   come la chiami, battute vostre, cosa le piace, cosa evitare. Puoi cambiarle quando vuoi.
3. **Fonti svizzere**: nella sezione `feeds` le voci per la Svizzera sono commentate (iniziano con `#`)
   perché manca l'URL esatto. Per aggiungerne una:
   - vai sul sito della testata (RSI, RTS, 24 heures…), cerca "RSS" e copia il link del feed;
   - aggiungi una riga come questa (attenzione agli spazi iniziali, devono essere allineati alle altre):
     ```yaml
       - {name: RSI Svizzera, url: https://INCOLLA-QUI-IL-LINK, category: svizzera}
     ```
   - finché non c'è una fonte svizzera, quella sezione viene semplicemente saltata.
4. **`target_minutes`**: durata della puntata (7 = circa 7 minuti).
5. Clicca **Commit changes**.

> Il file usa il formato YAML: l'indentazione (gli spazi a inizio riga) conta. Se un run fallisce
> subito dopo una modifica, controlla per prima cosa gli spazi.

---

## Fase 3 — Bot Telegram

### 3a. Crea il bot
1. Su Telegram cerca **@BotFather** (ha la spunta blu) e aprilo.
2. Scrivi `/newbot`.
3. **Nome** (quello che vede Lia): ad esempio `Buongiorno Lia`.
4. **Username**: deve finire in `bot`, ad esempio `buongiorno_lia_bot` (se è occupato, provane un altro).
5. BotFather ti risponde con un **token** tipo `7123456789:AAH...`. Appuntalo: è il `TELEGRAM_BOT_TOKEN`.
   ⚠️ Chi ha il token controlla il bot: non condividerlo.
6. (Facoltativo) Con `/setuserpic` puoi dare al bot una foto, ad esempio una vostra.

### 3b. Trova il chat ID di Lia
Il bot può scrivere solo a chi gli ha scritto almeno una volta.

1. Dal telefono di Lia: apri `t.me/<username-del-bot>` (o cercalo su Telegram), premi **Avvia**
   e manda un messaggio qualsiasi, ad esempio "ciao".
2. Dal browser apri questo indirizzo, sostituendo il tuo token:
   ```
   https://api.telegram.org/bot<TOKEN>/getUpdates
   ```
   (es. `https://api.telegram.org/bot7123456789:AAH.../getUpdates`, senza le parentesi `< >`)
3. Nella pagina cerca `"chat":{"id":` seguito da un numero, es. `"chat":{"id":123456789,"first_name":"Lia"...`.
   Quel numero è il `TELEGRAM_CHAT_ID`. Controlla che il `first_name` sia quello di Lia.
4. Se vedi solo `{"ok":true,"result":[]}`: Lia non ha ancora scritto al bot, oppure è passato troppo tempo.
   Fai mandare un altro messaggio e ricarica la pagina.

> 💡 **Consiglio**: per le prime prove usa il **tuo** chat ID (scrivi tu al bot e ripeti il punto 2),
> così le rassegne di prova arrivano a te. Quando sei soddisfatto, sostituisci il Secret con il chat ID di Lia.
> Vuoi riceverla anche tu? Crea un gruppo Telegram con te, Lia e il bot e usa il chat ID del gruppo
> (è un numero negativo).

---

## Fase 4 — Chiave del modello linguistico

Scegli **una** delle due strade e imposta `llm.provider` in `config.yaml` di conseguenza.

**A) API Claude** (`provider: "anthropic"`, è l'impostazione predefinita)
1. Vai su [console.anthropic.com](https://console.anthropic.com), crea un account e aggiungi un metodo di pagamento.
2. **API Keys → Create Key** → copia la chiave: è l'`ANTHROPIC_API_KEY`.

**B) OpenRouter** (`provider: "openrouter"`, per usare qualsiasi modello, anche open source)
1. Vai su [openrouter.ai](https://openrouter.ai), crea un account e ricarica qualche credito.
2. [openrouter.ai/keys](https://openrouter.ai/keys) → **Create Key** → è l'`OPENROUTER_API_KEY`.
3. Scegli il modello su [openrouter.ai/models](https://openrouter.ai/models), copia il suo ID esatto
   e incollalo in `config.yaml` → `llm.openrouter.model`.

Il costo del testo è di pochi centesimi al giorno.

---

## Fase 5 — La voce

Scegli **una** strada e imposta `tts.provider` in `config.yaml`.

### Strada consigliata — Voce italiana di Google (`provider: "google"`)
Voci italiane native e professionali, con pronuncia affidabile (sigle, numeri, "euro").
Il livello gratuito di Google copre 1 milione di caratteri al mese per le voci Chirp 3 HD:
una rassegna di 30 minuti al giorno ne usa circa 900.000: si resta di poco nella quota gratuita,
quindi conviene impostare l'avviso di budget del punto 5 (oltre la quota il costo è di circa 30 dollari per milione di caratteri).

1. Vai su [console.cloud.google.com](https://console.cloud.google.com) e crea un progetto (es. `rassegna`).
   Google chiede di collegare un account di fatturazione anche per usare la quota gratuita.
2. Cerca **Cloud Text-to-Speech API** nella barra in alto e clicca **Abilita**.
3. **API e servizi → Credenziali → Crea credenziali → Chiave API**. Copia la chiave.
4. Clicca sulla chiave appena creata → **Limitazioni API → Limita chiave** → seleziona solo
   *Cloud Text-to-Speech API* → **Salva**. Così, se la chiave finisse in mani sbagliate, serve solo a questo.
5. (Consigliato) **Fatturazione → Budget e avvisi**: crea un budget di 5 franchi con avviso via email.
6. Aggiungi il Secret `GOOGLE_TTS_API_KEY` su GitHub (Fase 6).
7. Avvia il workflow con mode `test-voce`: nel log trovi l'elenco delle voci italiane disponibili
   e negli Artifacts `prova_voce.mp3`, una frase di prova con sigle, numeri ed euro.
   Per cambiare voce modifica `tts.google.voice` in `config.yaml` (es. `it-IT-Chirp3-HD-Kore` per una voce femminile)
   e rilancia `test-voce`.

Le strade A e B qui sotto servono solo se vuoi una voce clonata (la tua o un'altra).

### Come registrare (solo per le voci clonate)
- Stanza silenziosa, niente musica o TV, telefono in modalità aereo.
- Microfono sempre alla stessa distanza (un buon auricolare con microfono va meglio del microfono del portatile).
- Leggi ad alta voce **un vero articolo di giornale**, con il tono caldo che vuoi nella rassegna:
  il clone imita anche il ritmo e l'intonazione.
- Una sola voce, la tua. Niente effetti o ritocchi.
- Salva in **WAV** o **MP3**.

### Strada A — ElevenLabs (`provider: "elevenlabs"`, più semplice)
1. Crea un account su [elevenlabs.io](https://elevenlabs.io) e scegli un piano che includa il voice cloning.
   Controlla sul sito i crediti mensili: una puntata da 7 minuti consuma circa 6.500 caratteri al giorno.
2. Registra **3–5 minuti** di voce.
3. Nella barra laterale: **Voices → + Create Voice → Instant Voice Cloning**.
4. Carica i file, dai un nome (es. "La mia voce"), imposta la lingua **italiano**, conferma il consenso e salva.
5. **Prova**: apri **Text to Speech**, scegli la tua voce da *My Voices*, scrivi una frase e genera.
   Regola *Stability* e *Similarity* finché ti riconosci, poi riporta gli stessi valori in
   `config.yaml` → `tts.elevenlabs`.
6. **Voice ID**: in **Voices → My Voices** copia l'ID della tua voce → è l'`ELEVENLABS_VOICE_ID`.
7. **API key**: dal pannello sviluppatori → **API Keys → Create Key**. Copiala subito
   (dopo non la vedi più) → è l'`ELEVENLABS_API_KEY`.

### Strada B — Open source su Modal (`provider: "chatterbox_modal"`)
Serve una volta sola il terminale sul tuo computer (poi tutto gira nel cloud).
1. Crea un account su [modal.com](https://modal.com).
2. Registra **10–30 secondi** di voce pulita e salvali come `la_mia_voce.wav`.
3. Nel terminale, dalla cartella `rassegna-lia` (su Ubuntu/WSL usa un ambiente virtuale:
   `pip` non installa più pacchetti nel Python di sistema):
   ```bash
   sudo apt install python3-venv                 # solo la prima volta, se manca
   python3 -m venv .venv && source .venv/bin/activate
   pip install modal
   modal setup                                   # collega il terminale al tuo account
   modal volume create rassegna-voce
   modal volume put rassegna-voce la_mia_voce.wav /voce.wav
   modal deploy modal_tts.py                     # pubblica il servizio voce
   modal run modal_tts.py --text "Buongiorno Lia! Questa è una prova della mia voce."
   ```
   L'ultimo comando crea `prova_voce.mp3` e stampa quanto tempo ha impiegato la GPU.
   La prima volta scarica il modello e ci mette qualche minuto in più.
4. Ascolta `prova_voce.mp3`. Se il tono non convince, regola `exaggeration` e `cfg_weight`
   in `config.yaml` → `tts.chatterbox`, oppure prova un campione di voce diverso
   (ripeti il comando `modal volume put` e poi `modal run`).
5. Crea il token per GitHub: `modal token new` → appunta **token id** e **token secret**
   → sono `MODAL_TOKEN_ID` e `MODAL_TOKEN_SECRET`.

---

## Fase 6 — Secrets su GitHub

Nel repo: **Settings → Secrets and variables → Actions → New repository secret**.
Crea un Secret per ogni riga (nome esatto, maiuscole comprese; nel valore niente spazi o virgolette):

| Nome del Secret | Valore | Quando serve |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | token di BotFather | sempre |
| `TELEGRAM_CHAT_ID` | chat ID (tuo per le prove, poi di Lia) | sempre |
| `ANTHROPIC_API_KEY` | chiave Claude | se `llm.provider: anthropic` |
| `OPENROUTER_API_KEY` | chiave OpenRouter | se `llm.provider: openrouter` |
| `ELEVENLABS_API_KEY` | chiave ElevenLabs | se `tts.provider: elevenlabs` |
| `ELEVENLABS_VOICE_ID` | ID della tua voce | se `tts.provider: elevenlabs` |
| `MODAL_TOKEN_ID` | token id Modal | se `tts.provider: chatterbox_modal` |
| `MODAL_TOKEN_SECRET` | token secret Modal | se `tts.provider: chatterbox_modal` |
| `GOOGLE_TTS_API_KEY` | chiave API di Google Cloud | se `tts.provider: google` |

Fatto questo, cancella la nota temporanea con le chiavi.

---

## Fase 7 — Prove e attivazione

Ogni prova si lancia da: tab **Actions → Rassegna quotidiana → Run workflow** → nel campo *mode*
scrivi la modalità → **Run workflow**. Dopo pochi secondi compare il run: cliccalo per vedere il log.

Fai le prove **in quest'ordine**: ognuna verifica un pezzo in più.

| # | mode | Cosa verifica | Cosa devi vedere |
|---|---|---|---|
| 1 | `test-telegram` | bot e chat ID | un messaggio "Prova riuscita!" su Telegram |
| 2 | `script-only` | fonti, LLM, PDF | nel log il copione; in fondo alla pagina del run, sotto **Artifacts**, uno zip con copione e PDF |
| 2b | `test-voce` | la voce Google | nel log l'elenco delle voci italiane; negli Artifacts `prova_voce.mp3` |
| 3 | `no-send` | anche la voce | negli Artifacts c'è l'MP3: ascoltalo |
| 4 | `full` | tutto | audio + PDF arrivano su Telegram |
| — | `prova-recap` | la puntata del lunedì, con il recap del fine settimana (facoltativa) | come la prova 2, con la sezione «Il fine settimana» in testa |

Dopo la prova 2 rileggi il copione: se il tono non è quello giusto, ritocca `style` e
`personal_notes` e ripeti la prova 2 (costa pochissimo). Conviene farlo prima di generare l'audio.

### Attivazione
- Quando la prova 4 ti soddisfa, se finora hai usato il tuo chat ID **sostituisci il Secret
  `TELEGRAM_CHAT_ID` con quello di Lia** (Settings → Secrets → matita accanto al nome).
- **Avvio puntuale alle 05:30 (consigliato).** GitHub ritarda spesso gli avvii programmati,
  anche di ore, soprattutto sui repository nuovi. Per partire puntuali si usa un timer esterno gratuito
  che ogni mattina "preme" il pulsante Run workflow al posto tuo:
  1. **Token GitHub**: [github.com/settings/personal-access-tokens/new](https://github.com/settings/personal-access-tokens/new)
     → *Fine-grained token* → nome `cron-rassegna`, scadenza a scelta (es. 1 anno)
     → *Repository access*: **Only select repositories** → `rassegna-lia`
     → *Permissions → Repository permissions → Actions*: **Read and write** → **Generate token** e copialo.
     Il token può solo avviare workflow di questo repository.
  2. **Timer**: crea un account gratuito su [cron-job.org](https://cron-job.org) → **Create cronjob**:
     - *URL*: `https://api.github.com/repos/mcorvino/rassegna-lia/actions/workflows/rassegna.yml/dispatches`
     - *Execution schedule*: **dal lunedì al giovedì** alle **05:30**, con fuso orario **Europe/Zurich**
       (venerdì, sabato e domenica la rassegna non esce: se il timer parte comunque, il workflow si ferma subito)
       (si imposta nelle opzioni del job o del profilo: così l'ora legale è gestita da sola)
     - *Advanced → Request method*: **POST**
     - *Advanced → Headers*:
       - `Authorization` = `Bearer IL_TUO_TOKEN`
       - `Accept` = `application/vnd.github+json`
       - `X-GitHub-Api-Version` = `2022-11-28`
     - *Advanced → Request body*: `{"ref":"main","inputs":{"mode":"full"}}`
     - Salva, poi usa **Test run**: GitHub risponde `204` e in Actions compare un run "Rassegna full".
- **Riserva automatica.** Il workflow ha anche tre avvii programmati di GitHub (03:30, 04:30 e 05:30 UTC, dal lunedì al giovedì).
  Quando arrivano, anche in ritardo, un piccolo job "orario" li fa proseguire solo se quel giorno la
  rassegna non è ancora partita e sono tra le 05:25 e le 13:00 di Losanna; altrimenti si fermano subito
  (run "saltati" in Actions, senza costi). Conta anche un avvio manuale o dal timer in modalità `full`.
- Per cambiare orario: cambialo su cron-job.org (e, se vuoi, le soglie `0525`/`1300` nel job `orario`).
- Per mettere in pausa: **Actions → Rassegna quotidiana → ⋯ → Disable workflow**.

---

## Giorni di pausa e recap del lunedì

- **Venerdì, sabato e domenica la rassegna non esce**: nessuna chiamata al modello, nessuna voce, niente Telegram.
  I giorni si cambiano in `.github/workflows/rassegna.yml`, variabile `GIORNI_PAUSA` (1 = lunedì … 7 = domenica);
  se li cambi, aggiorna anche i giorni delle riserve (`1-4` nelle righe `cron`) e il timer su cron-job.org.
  Le prove manuali (`script-only`, `prova-recap`, `no-send`, `test-*`) funzionano anche nei giorni di pausa.
- **Il lunedì** (in generale: il primo giorno dopo la pausa) la puntata comincia, subito dopo l'apertura, con
  **«Il fine settimana»**: i fatti principali usciti dall'ultima rassegna del giovedì. Le altre sezioni restano
  quelle di sempre, con le notizie delle ultime 24 ore, senza ripetere quelle del recap. Il lunedì la puntata
  dura qualche minuto in più e nel PDF il recap ha la sua sezione; Lia può votarlo come le altre.
- Si regola in `config.yaml` → `recap_weekend` (nome, numero di fatti, lunghezza, minuti in più);
  `enabled: false` lo disattiva.
- Il recap usa le notizie che i feed RSS contengono ancora il lunedì mattina: per le fonti che pubblicano
  moltissimo (es. ANSA Ultima ora) i fatti di giovedì e venerdì possono essere già usciti dal feed.

## Sigla, meteo, copertina e feedback

Sono tutti attivi di default e si regolano in `config.yaml`.

- **Sigla**: musica originale generata dal programma (apertura, stacco tra le sezioni, chiusura).
  Per usare una tua musica, per esempio un brano senza diritti di Pixabay Music, carica i file
  nella cartella `assets/` e indica i percorsi in `sigla.file_intro`, `file_stacco`, `file_outro`.
  `sigla.volume` regola la musica rispetto alla voce; `sigla.enabled: false` la toglie.
- **Meteo**: due frasi in apertura con il meteo di Losanna (Open-Meteo, gratuito). Si cambia città
  con `meteo.city`, `lat` e `lon`.
- **Copertina**: immagine con titolo e data, mostrata su Telegram e incorporata nell'MP3.
- **Feedback**: dopo l'audio e il PDF il bot manda i pulsanti 👍/👎 per ogni sezione raccontata.
  Lia può anche scrivere un commento libero nella chat del bot.
  - Il workflow **Raccogli feedback** (ogni 3 ore, o a mano da Actions) scarica voti e commenti,
    segna ✓ sui pulsanti scelti, risponde "Ricevuto" ai commenti e salva tutto in `data/`.
    La spunta quindi compare con qualche ora di ritardo: è normale.
  - Ogni mattina i feedback degli ultimi 30 giorni (`feedback.days`) vengono passati al modello,
    che ne tiene conto nella scelta e nel racconto delle notizie.
  - In `data/FEEDBACK.md` trovi il riepilogo leggibile: voti per sezione e commenti. Se un desiderio
    è stabile (es. "più Svizzera romanda"), conviene renderlo permanente in `config.yaml`.
  - Telegram conserva i messaggi non letti dal bot per 24 ore: con la raccolta ogni 3 ore non si perde nulla,
    anche se GitHub ritarda qualche avvio.

## Se qualcosa non funziona

Apri il run fallito nella tab Actions e leggi le ultime righe del log.

| Messaggio o sintomo | Causa probabile | Soluzione |
|---|---|---|
| Il workflow non compare in Actions | manca la cartella `.github` | ricaricala (Fase 1, punto 5) |
| `Variabile d'ambiente mancante: X` | Secret mancante o con nome sbagliato | controlla la tabella della Fase 6 |
| `Telegram ha risposto 401` | token sbagliato | ricopia il token da BotFather (`/mybots` → bot → API Token) |
| `Telegram ha risposto 400: chat not found` | chat ID sbagliato, o Lia non ha mai scritto al bot | rifai la Fase 3b |
| `Telegram ha risposto 403` | Lia ha bloccato o fermato il bot | Lia riapre il bot e preme Avvia |
| `Nessuna notizia raccolta` | tutte le fonti non rispondono o URL errati | controlla gli URL in `feeds` |
| `! NOME_FONTE: ...` nel log | una singola fonte non risponde | nessun problema, viene saltata; se succede sempre, cambia URL |
| Errore subito dopo aver modificato `config.yaml` | indentazione YAML sbagliata | controlla gli spazi a inizio riga |
| `ElevenLabs 401` | API key sbagliata | ricreala e aggiorna il Secret |
| `ElevenLabs 402` o simili | crediti esauriti | controlla il piano su ElevenLabs |
| Errore OpenRouter "model not found" | ID modello sbagliato | ricopialo da openrouter.ai/models |
| `error: externally-managed-environment` installando con pip | Ubuntu/WSL protegge il Python di sistema | usa l'ambiente virtuale della Fase 5B (`python3 -m venv .venv && source .venv/bin/activate`) |
| Errore Modal "not found" | servizio voce non pubblicato | rifai `modal deploy modal_tts.py` |
| "risposta non in JSON… niente PDF oggi" | il modello ha risposto nel formato sbagliato | l'audio parte comunque; se capita spesso, prova un modello più capace |

---

## Costi indicativi al mese

| Voce | Costo |
|---|---|
| GitHub Actions | di norma gratis: ogni run dura pochi minuti e rientra nei minuti inclusi nel piano |
| Telegram | gratis |
| Timer cron-job.org | gratis |
| Testo con LLM (OpenRouter) | ~1–2 franchi al mese con Mistral Large 4, ~6–8 con Claude Sonnet (articoli completi, 30 minuti) |
| Voce con ElevenLabs | secondo il piano scelto (verifica i crediti per circa 200.000 caratteri al mese) |
| Voce Google (Chirp 3 HD) | gratis entro 1 milione di caratteri al mese (~900.000 usati con 30 minuti al giorno: al limite) |
| Voce con Chatterbox su Modal | pochi dollari, di solito coperti dai crediti gratuiti mensili di Modal |

Controlla sui siti dei fornitori i prezzi aggiornati.
