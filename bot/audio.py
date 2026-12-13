"""Reel soundtracks: an ambience bed plus animal sounds, mixed with ffmpeg into one wav.

Beds: the ambience of the place ([scenes.*] ambience in config.toml, a file in [reel] music_dir), or a
random track from music_dir (promo reels); several beds in a row crossfade.
Animal sounds: random files from [reel] sounds_dir, each at a given time, always with a fade-out.
Every input is loudness-normalized, so quiet and loud recordings end up at the same level.
"""

from __future__ import annotations

import random
import subprocess
from pathlib import Path
from typing import Optional

from .core import ROOT

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}
DEFAULTS = {
    "music_dir": "data/music",
    "sounds_dir": "data/music/sounds",
    "ambience_level": -24.0,    # LUFS of the bed
    "sound_level": -15.0,       # LUFS of an animal sound: clearly above the bed
    "sound_max_seconds": 3.5,   # longer sounds are cut
    "sound_fade": 1.0,          # seconds of fade-out at the end of every animal sound
    "crossfade": 0.3,           # seconds, between the beds of two places
}


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **cfg.get("reel", {})}


def tracks(folder: Path) -> list[Path]:
    return sorted(p for p in folder.glob("*") if p.suffix.lower() in AUDIO_EXTENSIONS) if folder.is_dir() else []


def ambience_for(cfg: dict, scene: Optional[str]) -> Optional[Path]:
    """The ambience configured for a place ([scenes.<scene>] ambience), if the file exists."""
    if not scene:
        return None
    scenes = {k.lower(): v for k, v in cfg.get("scenes", {}).items()}
    name = (scenes.get(scene.lower()) or {}).get("ambience")
    path = ROOT / settings(cfg)["music_dir"] / name if name else None
    return path if path and path.exists() else None


def bed_for(cfg: dict, scene: Optional[str], rng: random.Random) -> Optional[Path]:
    """The place's ambience, or else a random track from music_dir."""
    found = ambience_for(cfg, scene)
    if found:
        return found
    candidates = tracks(ROOT / settings(cfg)["music_dir"])
    return rng.choice(candidates) if candidates else None


def audio_length(path: Path) -> float:
    """Duration in seconds (ffprobe)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def random_sound(cfg: dict, rng: random.Random) -> Optional[Path]:
    candidates = tracks(ROOT / settings(cfg)["sounds_dir"])
    return rng.choice(candidates) if candidates else None


def build_soundtrack(cfg: dict, out: Path, duration: float,
                     beds: list[tuple[Path, float, float]], sounds: list[tuple[Path, float]]) -> Optional[Path]:
    """Mix beds [(file, start, end)] and sounds [(file, at)] into out (wav, 48 kHz stereo).
    Beds loop if shorter than their slot. Returns None if there is nothing to mix."""
    beds = [b for b in beds if b[0]]
    sounds = [s for s in sounds if s[0]]
    if not beds and not sounds:
        return None
    st = settings(cfg)
    xf = st["crossfade"]
    norm = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    parts, labels = [], []
    for n, (path, start, end) in enumerate(beds):
        cmd += ["-stream_loop", "-1", "-i", str(path)]
        last = n == len(beds) - 1
        length = (end - start) + (0 if last else xf)
        chain = [f"atrim=0:{length:.3f}", "asetpts=PTS-STARTPTS",
                 f"loudnorm=I={st['ambience_level']}:TP=-3:LRA=11", norm]
        if n > 0:
            chain.append(f"afade=t=in:st=0:d={xf}")
        if not last:
            chain.append(f"afade=t=out:st={end - start:.3f}:d={xf}")
        delay = int(round(start * 1000))
        chain.append(f"adelay={delay}|{delay}")
        parts.append(f"[{n}:a]{','.join(chain)}[b{n}]")
        labels.append(f"[b{n}]")
    for m, (path, at) in enumerate(sounds):
        n = len(beds) + m
        cmd += ["-i", str(path)]
        # Play at most sound_max_seconds, never past the end of the reel, and always fade out
        # over the last sound_fade seconds of what is played: a long sound fades instead of stopping.
        play = min(audio_length(path) or st["sound_max_seconds"], st["sound_max_seconds"], max(0.5, duration - at))
        fade = min(st["sound_fade"], play / 2)
        delay = int(round(at * 1000))
        parts.append(f"[{n}:a]atrim=0:{play:.3f},asetpts=PTS-STARTPTS,"
                     f"loudnorm=I={st['sound_level']}:TP=-1.5:LRA=11,{norm},"
                     f"afade=t=out:st={play - fade:.3f}:d={fade:.3f},adelay={delay}|{delay}[s{m}]")
        labels.append(f"[s{m}]")
    parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:dropout_transition=0,"
                 f"apad=whole_dur={duration:.3f},atrim=0:{duration:.3f}[out]")
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd += ["-filter_complex", ";".join(parts), "-map", "[out]", "-ar", "48000", "-ac", "2", str(out)]
    subprocess.run(cmd, check=True)
    return out
