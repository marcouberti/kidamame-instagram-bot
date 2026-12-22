# Kidamame Instagram bot

Automatically publishes nature facts from the Kidamame Discovery app to Instagram (@kidamame.official)
and to the Kidamame Facebook Page: a post every day, four reels and three carousels a week. It runs for free on GitHub Actions.

```
config.toml                  schedule, language, hashtags, scene names
template/base.html           shared slide layout (Jinja2, one <section class="slide"> = one image)
template/<format>.html       cover of each carousel format: animal.html, mix.html, habitat.html
template/reel.html           fact reel (also the rush reel); template/promo.html: app teaser; template/question.html: question reel; template/cta.html: the others' closing card; template/app_tag.html: the app's tag at the top of all but the question reel
template/captions/           caption template for each format
data/items.json              animals/plants/places exported from the Unity project, with their facts
data/short_facts.json        a short hook version of every fact, used by the reels
data/images/                 covers and fact illustrations
data/music/                  reel audio: nature ambiences, songs/ (music), sounds/ (animal sounds)
state/posted.json            history of published posts (avoids repeats)
bot/                         the bot's code
tools/export_facts.py        exports the facts from the Unity project
.github/workflows/           publishing (hourly, checks config.toml) and token refresh
```

## How it works

1. The `Post to Instagram` workflow is started every hour (see [Hourly trigger](#4-hourly-trigger)) and
   checks `config.toml` for a slot that is due and what that day publishes (`[schedule] week`, at 19:00
   Italian time, daylight saving time included):

   | Mon | Tue | Wed | Thu | Fri | Sat | Sun |
   |---|---|---|---|---|---|---|
   | question reel | animal carousel | question reel | mix carousel | question reel | habitat carousel | promo reel |

2. Carousels come in three formats (with `carousel` in the calendar the format is random, weighted by `[formats]`):
   - **animal**: one animal with 3 of its facts.
   - **mix**: 3 animals from 3 different habitats, one fact each ("around the world").
   - **habitat**: 3 animals from the same habitat, one fact each.

   The cover asks a question about one of the animals and the first fact is the answer. The questions are in
   `data/cover_questions.json`; when they are used up, those of the question reels (`data/questions.json`), and
   then a plain cover with the title. Only animals: plants, objects and places (`[rush] skip` and `place` in
   `[scenes.*]`) go out only by hand, with `--item` or the `item` field.

   No fact repeats until all of them have been used (about 100 posts), then a new cycle starts.
   Animal posts pick animals whose facts are all still new; mix and habitat use up partly used animals
   first. The bot also avoids the previous post's scene and, for mix and habitat, animals from the
   latest posts.

   Reels are vertical videos of about 15 seconds. Their audio has up to three layers: a song
   (`data/music/songs/`), a nature ambience (alone, or quiet under the song) and an animal sound at the
   end, with the song dipping while it plays. `[reel] mix`, `[promo] mix` and `[rush] mix` choose the layers;
   `alternate` switches between nature only and music, and the state records which one each reel had:
   - **reel**: 3 animals from 3 different habitats, one short fact each (`data/short_facts.json`).
     Reels have their own fact cycles, separate from the carousels'.
   - **question**: one animal, a question and its answer, about 9 seconds (`data/questions.json`, 30 of them
     for now). They go out in the order of the file; one repeats only when all have been out. No tag at the top
     and no closing card: the app and the store badges appear at the end, over the animal. Always with music.
   - **promo**: the app teaser for parents (hook, montage of illustrations, closing card with the app).
     Style and hook rotate: the least recently used one goes out.
   - **rush**: the fact reel with 7 animals, gently picking up the pace: each one stays a little less
     than the one before, always long enough to look at it; the caption speaks to parents. Only animals
     (`[rush] skip` leaves out plants, places and things).
3. It renders the slides (JPEG 1080x1350) or the video (MP4 1080x1920, with ffmpeg) from the HTML templates
   with Chromium, and the caption from its text template. Each slide's background is a dark tone taken
   from the bottom edge of its illustration (see `[colors]`).
4. It uploads the slides or the video to the repo's `media` branch (a single commit, overwritten every time,
   so the repo does not grow) and gets their public `raw.githubusercontent.com` URLs.
5. It publishes with the official Instagram API and records the post in `state/posted.json`. Instagram first
   downloads and processes a reel (a few minutes), then publishes it, also to the feed.
6. Then it publishes the same post to the Facebook Page (if the `FB_PAGE_TOKEN` secret is set): the same
   images (one post with all of them) or the same video (as a Facebook reel), uploaded from the run's files.
   The caption is the Instagram one with `Link in bio` replaced by the link and fewer hashtags (`[facebook]`).
   If Facebook fails the Instagram post still counts: the run turns red and the error is in the log and in
   the post's `facebook_error` in the state.
7. Every post is also published as a story, on Instagram right after its post and on Facebook right after
   its own (`[stories]`). A reel's story is the reel itself; a carousel's is `story.jpg`, its cover as a
   card on a blurred background with "New post!" (and sparkles) and "Swipe through it on our profile" (stories take no
   caption or link through the APIs). A failed story turns the run red but never repeats the post
   (`instagram_story_error` / `facebook_story_error` in the state). Highlights cannot be managed through
   the API: add the stories to them by hand from the archive.
8. Last, it saves the post as a release of this repo (`[archive]`), to reuse it by hand on TikTok,
   LinkedIn and the like: the video and cover (or the slides) attached, and both captions ready to copy in
   the notes, the Instagram one with `Link in bio` (for TikTok) and the Facebook one with the link (for
   LinkedIn). Only the newest 20 are kept: older releases and their tags are deleted. Release files stay
   out of the git history, so the repo does not grow. Releases are public, like the repo. A failed archive
   never turns the run red.

### Reusing the posts elsewhere

Open the repo's **Releases** page (also from the phone): every post has its own, titled with date,
format and animal. Download `reel.mp4` (or the slides), copy the caption from the notes and post it by
hand. They are the original files, without the watermark Instagram adds to downloaded reels.

## Setup (once)

### 1. Professional Instagram account

In the Instagram app: Settings > Account type and tools > Switch to professional account
(Creator or Business, it is free). No Facebook Page is needed.

### 2. Meta app and token

1. Go to https://developers.facebook.com, register as a developer and create a new app
   (Business type, use case "Manage messaging & content on Instagram"). Connect it to Kidamame's
   business portfolio.
2. In **App roles > Roles** add the Instagram account (kidamame.official) as an **Instagram Tester**
   and accept the invitation at https://www.instagram.com/accounts/manage_access/ ("Tester invites" tab).
3. In the app dashboard open **Instagram > API setup**, section "Generate access tokens":
   add the account and click **Generate token**. In the popup choose "Continue with Instagram".
4. Copy the token (it is shown only once). The bot recognizes both kinds by itself:
   - `EAA...`: API with **unified login**, the default for new apps. It uses graph.facebook.com; its
     expiry depends on the app's login configuration and the bot does **not** refresh it.
     The current token does not expire (`check-token` shows `never`); it stops working only if the
     Facebook password changes or the app loses its permissions, and then it has to be generated again.
   - `IGAA...`: API with Instagram login (older apps). It lasts 60 days and the weekly workflow
     refreshes it by itself.

Check the token before putting it on GitHub (it prints only its length and first 4 characters, the account,
the publishing permission and, for `EAA` tokens, the expiry):

```bash
IG_ACCESS_TOKEN="$(pbpaste)" python -m bot check-token
```

The app can stay in **development mode**: since it only publishes to an account with a role in the app,
no App Review is needed.

### 3. GitHub repo

1. Create the **public** repo `kidamame-instagram-bot` and push this folder.
2. In **Settings > Secrets and variables > Actions** add:
   - `IG_ACCESS_TOKEN`: the token from step 2.
   - `GH_PAT`: a [fine-grained token](https://github.com/settings/personal-access-tokens/new) limited to
     this repo, with the **Secrets: Read and write** permission. The weekly workflow uses it to refresh
     the Instagram token before it expires (only for `IGAA` tokens; with `EAA` tokens it is not used).
3. Try it: **Actions > Post to Instagram > Run workflow** with `dry_run` on. It renders and uploads the
   slides without publishing: check the log and open the image URLs.
4. First real post: **Run workflow** with `force` on.

### 4. Hourly trigger

The workflows have a `schedule` cron, but GitHub's cron is unreliable: for this repo it did not fire for
the first day (it started only after disabling and re-enabling the workflow), and it is often 10–30 minutes
late or skipped. So the hourly run is also started from outside, by a free [cron-job.org](https://cron-job.org)
job that calls the workflow's `workflow_dispatch` through the GitHub API. Its runs show up in Actions as
"Manually run by" the token's owner; GitHub's own ones as "Scheduled". Keep both: either one is a backup
for the other.

1. Create a [fine-grained token](https://github.com/settings/personal-access-tokens/new) named e.g.
   `kidamame cron trigger`: **Only select repositories** > `kidamame-instagram-bot`, **Repository
   permissions > Actions: Read and write**, nothing else; 1 year expiry (set a reminder to renew it).
   It can only start or cancel this repo's workflows: it cannot read the secrets or touch the code.
2. On cron-job.org create a cronjob, use **Import from curl** with this command (with the token):

   ```
   curl -X POST "https://api.github.com/repos/marcouberti/kidamame-instagram-bot/actions/workflows/post.yml/dispatches" -H "Authorization: Bearer YOUR_TOKEN" -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" -H "Content-Type: application/json" -d '{"ref":"main"}'
   ```

3. Schedule: **Every 1 hour** (minute 0), Europe/Rome. Leave "Save responses" off.
4. **Test run** must answer **204** (401/403: token or its permissions; 404: URL, or the token has no
   access to the repo), and a new run shows up in Actions, ending in a few seconds without publishing.

Without inputs the workflow runs as `auto` without `force`, so it follows the weekly calendar. The two
triggers do not double-post: the bot publishes each slot once and the runs are queued one at a time. The token
refresh workflow does not need an external trigger as long as the token is an `EAA` one.

### 5. Facebook Page

Optional: without the `FB_PAGE_TOKEN` secret the bot publishes to Instagram only.

1. In the same Meta app add the use case for managing Pages ("Manage everything on your Page"), with
   the permissions `pages_show_list`, `pages_read_engagement` and `pages_manage_posts`.
2. **Put the app in Live mode** (App settings > Basic needs a privacy policy URL, then the
   Development/Live switch at the top). Posts published by an app in development mode are visible only
   to the people with a role in the app. The permissions stay at Standard access, which is enough to
   publish to a Page you manage: no App Review.
3. Get a Page token that never expires:
   1. In the [Graph API Explorer](https://developers.facebook.com/tools/explorer/) choose the app,
      "User token", add the three permissions and click **Generate Access Token** (allow the Page).
   2. In the [Access Token Debugger](https://developers.facebook.com/tools/debug/accesstoken/) paste it and
      click **Extend Access Token**: a long-lived user token (60 days).
   3. Back in the Explorer, with the long-lived token, run `GET me/accounts`: the `access_token` next to the
      Kidamame Page is the Page token, and it does not expire.
4. Check it (it prints only its length and first 4 characters, the Page, the permissions and the expiry,
   which must be `never`):

   ```bash
   FB_PAGE_TOKEN="$(pbpaste)" python -m bot check-fb-token
   ```

5. Add it to the repo secrets as `FB_PAGE_TOKEN`, then run the workflow with `dry_run` on: the log shows
   the Page it publishes to and the Facebook caption.

The Page token stops working if the Facebook password changes or the app loses its permissions: generate
it again the same way. `[facebook] enabled = false` in `config.toml` turns Facebook off without touching
the secret.

### Publishing on demand

**Actions > Post to Instagram > Run workflow**, with `force` on, and choose what to publish in the `post` menu:

- `auto`: a carousel in a random format, with the weights of `[formats]` in `config.toml`;
- `reel`: a reel with 3 animals, one short fact each; `promo`: the app teaser reel, in the next style in turn;
  `question`: the next question about an animal, with its answer;
  `rush`: the fact reel with 7 animals, gently picking up the pace;
- `animal`, `mix`, `habitat`: a carousel in that format, with randomly picked content;
- `habitat Alps`, `habitat Amazon`, `habitat Arctic`, `habitat Australia`, `habitat Savannah`, `habitat Sonoran`:
  the habitat format for that biome;
- `promo app_phone`, `promo app_tablet`, `promo classic`, `promo grid`, `promo tour`, `promo wall`: the promo in
  that style. It counts in the rotation like any other.

The `item` field (e.g. `alps/fox`) publishes a specific animal or plant: use it with `auto` or `animal`.
The `to` field chooses where: `auto` (Instagram, plus Facebook if its token is set), `both`, `instagram`
or `facebook`.
With `dry_run` instead of `force` the slides or video are rendered without publishing. For a reel the dry
run also has Instagram download and process the video, without publishing it: it is the way to check
that Instagram accepts it.

Posts published on demand do not take the place of the calendar's: the scheduled slot still goes out.

### LinkedIn carousels

Made once in a while and posted by hand. Each one is a file in `data/linkedin/` (see the comments in
`sample.toml`): every slide is an illustration of the app, whole and large (an animal's title picture or a
fact's), with one short line under it; the last one shows the app with the store badges.

```bash
python -m bot linkedin                   # the carousels in data/linkedin/
python -m bot linkedin sample            # out/linkedin/sample/: slide_N.jpg and carousel.pdf
```

On LinkedIn: start a post, **Add a document**, upload `carousel.pdf`. If the file has a `caption` (and a
`comment` for the link: LinkedIn shows fewer posts with links), they are in `caption.txt` / `comment.txt`.

## Local use

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pyyaml
python -m playwright install chromium

python -m bot prepare                    # preview of a random post in out/
python -m bot prepare --format mix       # preview of a specific format (animal, mix, habitat)
python -m bot prepare --item alps/fox    # animal format with a specific animal
python -m bot prepare --scene Artic      # habitat format with a specific scene
python -m bot prepare --format reel      # preview of the calendar's reel post (video + caption in out/)
python -m bot promo                      # promo reel for parents in out/promo/ (random style and hook)
python -m bot promo --style grid         # styles: classic, grid, wall, tour, app_phone, app_tablet (the app on a floating device); only with --style: app, app_big (they need the screen recording, not in the repo)
python -m bot question                   # question reel: the next one of data/questions.json, in out/question/
python -m bot question savannah/ostrich/2 # a chosen question
python -m bot reel                       # reel: 3 animals from different places, one short fact each, in out/reel/
python -m bot reel --items alps/fox,artic/narwhal,savannah/lion   # chosen animals
python -m bot reel --facts "First *fact*.;Second.;Third."         # short facts written by hand
python -m bot reel --mix music           # audio: ambience, music (song + ambience) or music_only
python -m bot reel --song "Forest Watchers_2" --sound lion_1 --images cover   # chosen song, final sound,
                                         # and the animals' main illustrations instead of the facts' ones
python -m bot promo --mix ambience       # same for the promo
python -m bot rush                       # rush reel: 7 animals, gently picking up the pace, in out/rush/
python -m bot rush --count 10 --song "Forest Watchers_2"
python -m bot rush --items savannah/lion,artic/orca,alps/fox     # chosen animals, in this order
python -m bot archive --dry-run          # the release notes of the published post in out/ (out/release.md)
```

Previews do not change the state and publish nothing. The caption is saved next to the slides or the video,
also by `reel`, `question`, `promo` and `rush`, ready to copy: `caption.txt` with `Link in bio`, `caption_facebook.txt`
with the link.

## Updating the facts

When you add facts to the app:

```bash
python tools/export_facts.py --unity ../kidamame-discovery-unity
git add data && git commit -m "Update facts" && git push
```

Reels use a short hook version of every fact (5–8 words, one `*highlighted*` word) from
`data/short_facts.json`. For a new fact add its line there, with the fact's id; until it is there,
the reel uses the `[reel] placeholders` and prints a warning.

## Customizing

- **Calendar and times**: `[schedule]` in `config.toml`: `week` says what goes out each day
  (`carousel`, `animal`, `mix`, `habitat`, `reel`, `question`, `promo`, `rush`; nothing on days not listed),
  `times = ["09:00", "18:00"]` for two posts a day (both of the day's kind). `[schedule.dates]` plans single
  posts by date and time, e.g. for the holidays: on top of the week's, or in their place at the same time;
  a promo there can have its own style and hook.
- **Formats**: `[formats.*]` in `config.toml`. `weight` sets how often each one goes out (0 = never).
- **Design**: `template/base.html` for the shared slides, `template/<format>.html` for the covers.
  The available variables and instructions are at the top of `base.html`.
- **Text and hashtags**: `template/captions/<format>.txt` (also `reel.txt`, `question.txt`, `promo.txt` and `rush.txt`) and
  `[caption]` / `[scenes.*]` in `config.toml`.
- **Reels**: `[reel]` (facts, timing, audio mix and levels), `[promo]` (hooks, texts, chips, audio mix)
  and `[rush]` (how many animals, how fast, audio mix, items that are not animals)
  in `config.toml`; songs, ambience beds and sounds in `data/music/` (see its README).
- **Stories**: `[stories]` in `config.toml` (on/off for Instagram and Facebook); the carousel story image
  is drawn in `bot/story.py`.
- **LinkedIn carousels**: `data/linkedin/<name>.toml` (lines and illustrations) and
  `template/linkedin.html` (the look).
- **Archive**: `[archive]` in `config.toml`: on/off and how many releases to keep.
- **Facebook**: `[facebook]` in `config.toml`: on/off, the link that replaces `Link in bio`, how many
  hashtags to keep.
- **Language**: `language` in `config.toml` (en, it, fr, de, es, pt).
- **Facts per post**: `facts_per_post` in `[content]`.
- **Background color**: `[colors]` in `config.toml` (brightness, saturation, fallback color for
  gray/white illustrations). To set a slide's color by hand use `[colors.overrides]`, with the animal's
  id for the cover (`"alps/fox"`) or the fact's for a fact slide (`"alps/fox/1"`).

## Notes

- If a run is missed, the next hour's run catches up (up to `max_delay_hours`).
- Meta retires API versions after about 2 years: if publishing one day fails because of the version,
  update `api_version` in `config.toml`.
- The cron-job.org token expires after the period chosen when creating it: when it does, the hourly runs
  stop (cron-job.org shows 401 errors). Generate a new one and update the job's `Authorization` header.

## License

All rights reserved: see [LICENSE](LICENSE). The repo is public only so that GitHub Actions and
Instagram can read it; the code, illustrations, fact texts and slides may not be reused without written
permission. The fonts have their own licenses (SIL OFL 1.1 and Apache 2.0), listed in the same file.
