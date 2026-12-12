# Kidamame Instagram bot

Pubblica automaticamente su Instagram (@kidamame_original) un carosello con un fatto
curioso preso a caso dall'app Kidamame Discovery. Gira gratis su GitHub Actions.

```
config.toml                  orari, lingua, hashtag, nomi delle scene
template/carousel.html       template delle slide (una <section class="slide"> = una immagine)
template/caption.txt         template della caption
data/facts.json              fatti esportati dal progetto Unity (419)
data/images/                 illustrazioni dei fatti
state/posted.json            storico dei post pubblicati (evita ripetizioni)
bot/                         codice del bot
tools/export_facts.py        export dei fatti dal progetto Unity
.github/workflows/           pubblicazione (ogni ora, controlla config.toml) e rinnovo token
```

## Come funziona

1. Il workflow `Post to Instagram` parte ogni ora e controlla in `config.toml` se c'è
   un orario da pubblicare (default: ogni giorno alle 15:00 ora italiana, ora legale inclusa).
2. Sceglie un fatto a caso tra quelli non ancora pubblicati, evitando lo stesso animale o pianta
   dei post recenti. Quando li ha pubblicati tutti, ricomincia da capo.
3. Genera le slide (JPEG 1080x1350) dal template HTML con Chromium e la caption dal template testuale.
4. Carica le slide sul branch `media` del repo (un solo commit, sovrascritto ogni volta, così il repo
   non cresce) e ottiene gli URL pubblici `raw.githubusercontent.com`.
5. Pubblica il carosello con l'API ufficiale di Instagram e salva il post in `state/posted.json`.

## Setup (una volta sola)

### 1. Account Instagram professionale

Nell'app Instagram: Impostazioni > Tipo di account e strumenti > Passa a un account professionale
(Creator o Business, è gratis). Non serve una Pagina Facebook.

### 2. App Meta e token

1. Vai su https://developers.facebook.com, registrati come sviluppatore e crea una nuova app
   (tipo Business, caso d'uso "Gestisci messaggi e contenuti su Instagram").
2. Nella dashboard dell'app apri **Instagram > Configurazione API con login di Instagram**.
3. In "Genera token di accesso" aggiungi l'account @kidamame_original (se richiesto, aggiungilo prima in
   **Ruoli dell'app > Ruoli > Tester di Instagram** e accetta l'invito dall'app Instagram).
4. Genera il token: è un token di lunga durata (60 giorni) con i permessi
   `instagram_business_basic` e `instagram_business_content_publish`.

L'app può restare in **modalità sviluppo**: siccome pubblichi solo sul tuo account,
non serve la revisione dell'app (App Review).

### 3. Repo GitHub

1. Crea il repo **pubblico** `kidamame-instagram-bot` e fai il push di questa cartella.
2. In **Settings > Secrets and variables > Actions** aggiungi:
   - `IG_ACCESS_TOKEN`: il token del punto 2.
   - `GH_PAT`: un [fine-grained token](https://github.com/settings/personal-access-tokens/new) limitato a
     questo repo, con permesso **Secrets: Read and write**. Serve al workflow settimanale che rinnova
     da solo il token Instagram prima della scadenza.
3. Prova: **Actions > Post to Instagram > Run workflow** con `dry_run` attivo. Genera e carica le slide
   senza pubblicare: controlla il log e apri gli URL delle immagini.
4. Prima pubblicazione vera: **Run workflow** con `force` attivo. Da lì in poi va da solo.

## Uso in locale

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pillow pyyaml
python -m playwright install chromium

python -m bot prepare                    # anteprima di un fatto a caso in out/
python -m bot prepare --fact alps/fox/1  # anteprima di un fatto specifico
```

L'anteprima non modifica lo stato e non pubblica nulla.

## Aggiornare i fatti

Quando aggiungi fatti nell'app:

```bash
python tools/export_facts.py --unity ../kidamame-discovery-unity
git add data && git commit -m "Update facts" && git push
```

## Personalizzare

- **Frequenza e orari**: `[schedule]` in `config.toml` (`times = ["09:00", "18:00"]` per due post al giorno,
  `days` per i giorni della settimana).
- **Grafica**: `template/carousel.html`. Segnaposto disponibili e istruzioni sono in testa al file.
- **Testo e hashtag**: `template/caption.txt` e `[caption]` / `[scenes.*]` in `config.toml`.
- **Lingua**: `language` in `config.toml` (en, it, fr, de, es, pt).

## Note

- Il cron di GitHub può partire con qualche minuto di ritardo: il post esce tra le 15:00 e le 15:30 circa.
  Se un'esecuzione salta, quella dell'ora dopo recupera (fino a `max_delay_hours`).
- I workflow schedulati vengono disattivati da GitHub dopo 60 giorni senza attività nel repo:
  i commit giornalieri del bot su `state/posted.json` lo tengono attivo.
- Meta ritira le versioni dell'API dopo circa 2 anni: se un giorno la pubblicazione fallisce per la versione,
  aggiorna `api_version` in `config.toml`.
