# Kidamame Instagram bot

Pubblica automaticamente su Instagram (@kidamame.official) 4 caroselli a settimana con 3 fatti curiosi
dell'app Kidamame Discovery: copertina, 3 slide con i fatti e slide finale con l'app. Gira gratis su GitHub Actions.

```
config.toml                  orari, lingua, hashtag, nomi delle scene
template/base.html           layout comune delle slide (Jinja2, una <section class="slide"> = una immagine)
template/<formato>.html      copertina di ogni formato: animal.html, mix.html, habitat.html
template/captions/           template della caption per formato
data/items.json              animali/piante/luoghi esportati dal progetto Unity, con i loro fatti
data/images/                 copertine e illustrazioni dei fatti
state/posted.json            storico dei post pubblicati (evita ripetizioni)
bot/                         codice del bot
tools/export_facts.py        export dei fatti dal progetto Unity
.github/workflows/           pubblicazione (ogni ora, controlla config.toml) e rinnovo token
```

## Come funziona

1. Il workflow `Post to Instagram` parte ogni ora e controlla in `config.toml` se c'è
   un orario da pubblicare e cosa pubblicare quel giorno (`[schedule] week`, alle 19:00 ora italiana,
   ora legale inclusa):

   | lun | mar | mer | gio | ven | sab | dom |
   |---|---|---|---|---|---|---|
   | carosello animal | reel | carosello mix | – | carosello habitat | – | reel promo |

2. I caroselli hanno tre formati (con `carousel` nel calendario il formato è a caso, con i pesi di `[formats]`):
   - **animal**: un animale/pianta con 3 dei suoi fatti.
   - **mix**: 3 animali/piante da 3 habitat diversi, un fatto ciascuno ("around the world").
   - **habitat**: 3 animali/piante dello stesso habitat, un fatto ciascuno, con l'illustrazione del luogo
     in copertina (`place` in `[scenes.*]`).

   Nessun fatto si ripete finché non sono usciti tutti (circa 140 post), poi ricomincia un nuovo giro.
   I post animal prendono animali con tutti i fatti ancora nuovi; mix e habitat finiscono prima gli
   animali già usati in parte. Evita anche la scena del post precedente e, per mix e habitat, gli
   animali usciti negli ultimi post.
   I reel sono video verticali di circa 15 secondi, con sottofondo e il verso di un animale alla fine:
   - **reel**: 3 animali da 3 habitat diversi, un fatto corto ciascuno (`data/short_facts.json`).
     I reel hanno i loro giri di fatti, separati da quelli dei caroselli.
   - **promo**: il teaser dell'app per i genitori (hook, carrellata di illustrazioni, chiusura con l'app).
     Stile e hook ruotano: esce sempre quello usato meno di recente.
3. Genera le slide (JPEG 1080x1350) o il video (MP4 1080x1920, con ffmpeg) dai template HTML con Chromium,
   e la caption dal template testuale. Lo sfondo di ogni slide è un tono scuro preso dal bordo basso
   della sua illustrazione (vedi `[colors]`).
4. Carica slide o video sul branch `media` del repo (un solo commit, sovrascritto ogni volta, così il repo
   non cresce) e ottiene gli URL pubblici `raw.githubusercontent.com`.
5. Pubblica con l'API ufficiale di Instagram e salva il post in `state/posted.json`. Un reel viene prima
   scaricato ed elaborato da Instagram (qualche minuto), poi pubblicato anche nel feed.

## Setup (una volta sola)

### 1. Account Instagram professionale

Nell'app Instagram: Impostazioni > Tipo di account e strumenti > Passa a un account professionale
(Creator o Business, è gratis). Non serve una Pagina Facebook.

### 2. App Meta e token

1. Vai su https://developers.facebook.com, registrati come sviluppatore e crea una nuova app
   (tipo Business, caso d'uso "Gestisci messaggi e contenuti su Instagram"). Collegala al portfolio
   business di Kidamame.
2. In **Ruoli dell'app > Ruoli** aggiungi l'account Instagram (kidamame.official) come **Tester di Instagram**
   e accetta l'invito da https://www.instagram.com/accounts/manage_access/ (scheda "Inviti tester").
3. Nella dashboard dell'app apri **Instagram > Configurazione API**, sezione "Genera i token d'accesso":
   aggiungi l'account e clicca **Genera token**. Nel popup scegli "Continua con Instagram".
4. Copia il token (viene mostrato una volta sola). Il bot riconosce da solo i due tipi:
   - `EAA...`: API con **accesso unificato**, il default per le app nuove. Usa graph.facebook.com; la
     scadenza dipende dalla configurazione di accesso dell'app e il bot **non** la rinnova.
   - `IGAA...`: API con login di Instagram (app più vecchie). Dura 60 giorni e il workflow settimanale
     la rinnova da solo.

Controlla il token prima di metterlo su GitHub (stampa solo lunghezza e prime 4 lettere, account,
permesso di pubblicare e, per i token `EAA`, la scadenza):

```bash
IG_ACCESS_TOKEN="$(pbpaste)" python -m bot check-token
```

L'app può restare in **modalità sviluppo**: siccome pubblichi solo su un account con un ruolo nell'app,
non serve la revisione dell'app (App Review).

### 3. Repo GitHub

1. Crea il repo **pubblico** `kidamame-instagram-bot` e fai il push di questa cartella.
2. In **Settings > Secrets and variables > Actions** aggiungi:
   - `IG_ACCESS_TOKEN`: il token del punto 2.
   - `GH_PAT`: un [fine-grained token](https://github.com/settings/personal-access-tokens/new) limitato a
     questo repo, con permesso **Secrets: Read and write**. Serve al workflow settimanale che rinnova
     da solo il token Instagram prima della scadenza (solo per i token `IGAA`; con i token `EAA` non viene usato).
3. Prova: **Actions > Post to Instagram > Run workflow** con `dry_run` attivo. Genera e carica le slide
   senza pubblicare: controlla il log e apri gli URL delle immagini.
4. Prima pubblicazione vera: **Run workflow** con `force` attivo. Da lì in poi va da solo.

### Pubblicare a comando

**Actions > Post to Instagram > Run workflow**, con `force` attivo, e nel menu `post` scegli cosa pubblicare:

- `auto`: carosello in un formato a caso, con le probabilità di `[formats]` in `config.toml`;
- `reel`: reel di 3 animali, un fatto corto ciascuno; `promo`: reel teaser dell'app;
- `animal`, `mix`, `habitat`: carosello in quel formato, con contenuti scelti a caso;
- `habitat Alps`, `habitat Amazon`, `habitat Arctic`, `habitat Australia`, `habitat Savannah`, `habitat Sonoran`:
  il formato habitat di quel bioma.

Il campo `item` (es. `alps/fox`) pubblica un animale o una pianta precisa: va usato con `auto` o `animal`.
Con `dry_run` invece di `force` generi slide o video senza pubblicare. Per un reel il dry run fa anche
scaricare ed elaborare il video a Instagram, senza pubblicarlo: è il modo di provare che lo accetta.

## Uso in locale

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pyyaml
python -m playwright install chromium

python -m bot prepare                    # anteprima di un post a caso in out/
python -m bot prepare --format mix       # anteprima di un formato specifico (animal, mix, habitat)
python -m bot prepare --item alps/fox    # formato animal con un animale specifico
python -m bot prepare --scene Artic      # formato habitat con una scena specifica
python -m bot prepare --format reel      # anteprima del post reel del calendario (video + caption in out/)
python -m bot promo                      # reel promo per i genitori in out/promo/ (stile e hook a caso)
python -m bot promo --style grid         # stili: classic, grid, wall, tour
python -m bot reel                       # reel: 3 animali di posti diversi, un fatto corto ciascuno, in out/reel/
python -m bot reel --items alps/fox,artic/narwhal,savannah/lion   # animali scelti
python -m bot reel --facts "Primo *fatto*.;Secondo.;Terzo."      # fatti corti scritti a mano
```

L'anteprima non modifica lo stato e non pubblica nulla.

## Aggiornare i fatti

Quando aggiungi fatti nell'app:

```bash
python tools/export_facts.py --unity ../kidamame-discovery-unity
git add data && git commit -m "Update facts" && git push
```

I reel usano una versione corta di ogni fatto, da hook (5–8 parole, una parola `*evidenziata*`), in
`data/short_facts.json`. Per un fatto nuovo aggiungi lì la sua riga, con lo stesso id del fatto;
finché manca, il reel usa i segnaposto di `[reel] placeholders` e lo segnala.

## Personalizzare

- **Calendario e orari**: `[schedule]` in `config.toml`: `week` dice cosa esce in ogni giorno
  (`carousel`, `animal`, `mix`, `habitat`, `reel`, `promo`; i giorni non elencati niente),
  `times = ["09:00", "18:00"]` per due post al giorno.
- **Formati**: `[formats.*]` in `config.toml`. `weight` decide quanto spesso esce ciascuno (0 = mai).
- **Grafica**: `template/base.html` per le slide comuni, `template/<formato>.html` per le copertine.
  Variabili disponibili e istruzioni sono in testa a `base.html`.
- **Testo e hashtag**: `template/captions/<formato>.txt` (anche `reel.txt` e `promo.txt`) e
  `[caption]` / `[scenes.*]` in `config.toml`.
- **Reel**: `[reel]` (fatti, tempi, volumi dell'audio) e `[promo]` (hook, testi, chip) in `config.toml`;
  sottofondi e versi in `data/music/`.
- **Lingua**: `language` in `config.toml` (en, it, fr, de, es, pt).
- **Numero di fatti per post**: `facts_per_post` in `[content]`.
- **Colore di sfondo**: `[colors]` in `config.toml` (luminosità, saturazione, colore di riserva per le
  illustrazioni grigie/bianche). Per fissare a mano il colore di una slide usa `[colors.overrides]`,
  con l'id dell'animale per la copertina (`"alps/fox"`) o del fatto per una slide fatto (`"alps/fox/1"`).

## Note

- Il cron di GitHub può partire con qualche minuto di ritardo: il post esce tra le 19:00 e le 19:30 circa.
  Se un'esecuzione salta, quella dell'ora dopo recupera (fino a `max_delay_hours`).
- I workflow schedulati vengono disattivati da GitHub dopo 60 giorni senza attività nel repo:
  i commit giornalieri del bot su `state/posted.json` lo tengono attivo.
- Meta ritira le versioni dell'API dopo circa 2 anni: se un giorno la pubblicazione fallisce per la versione,
  aggiorna `api_version` in `config.toml`.

## Licenza

Tutti i diritti riservati: vedi [LICENSE](LICENSE). Il repo è pubblico solo perché GitHub Actions
e Instagram possano leggerlo; codice, illustrazioni, testi dei fatti e slide non si possono riusare
senza permesso scritto. I font hanno le loro licenze (SIL OFL 1.1 e Apache 2.0), indicate nello stesso file.
