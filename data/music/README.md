Audio for reels (mp3, m4a, aac, wav, ogg, flac), see [reel] in config.toml. Three layers:

- Ambience beds (the files directly in this folder): nature sounds of the places. A reel picks one at
  random; under a song it plays much quieter (`ambience_under_level`).
- songs/: real music (instrumental, calm). A reel with music picks one at random and skips its quiet
  intro; it gets quieter (`duck`) while the animal sound plays. Use songs of 1 minute or more: shorter
  ones loop.
- sounds/: animal sounds, one picked at random and played when the closing card arrives, cut at
  `sound_max_seconds` and always faded out over the last `sound_fade` seconds.

Which layers a reel gets is `[reel] mix` (fact reels) and `[promo] mix`: ambience, music (song +
ambience), music_only, alternate.

Every file is loudness-normalized when mixed, so recordings at different levels sound the same.
Use only audio you have the rights to publish on Instagram and Facebook (royalty-free / licensed for
social media; songs generated with Suno only from a paid plan active when they were generated).
