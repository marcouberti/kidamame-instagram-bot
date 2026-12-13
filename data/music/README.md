Audio for reels (mp3, m4a, aac, wav, ogg, flac), see [reel] and [scenes.*] in config.toml.

- Ambience beds, one per place: the file named by `ambience` in each [scenes.*]. A fact reel uses the
  ambience of its animal's place; promo reels pick a random file from this folder.
- sounds/: animal sounds, one picked at random and played when the closing card arrives, cut at
  `sound_max_seconds` and always faded out over the last `sound_fade` seconds.

Every file is loudness-normalized when mixed, so recordings at different levels sound the same.
Use only audio you have the rights to publish on Instagram (royalty-free / licensed for social media).
