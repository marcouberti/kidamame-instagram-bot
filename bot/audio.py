"""Reel soundtracks, mixed with ffmpeg into one wav. Up to three layers:

  music     a song from [reel] songs_dir (its quiet intro skipped), at music_level
  ambience  a nature bed from [reel] music_dir (or the place's, [scenes.*] ambience): at ambience_level
            alone, at ambience_under_level when it plays under a song
  sound     an animal sound from [reel] sounds_dir at a given time, always with a fade-out; the song
            ducks (gets quieter) while it plays

Which layers a reel gets is its mix ([reel] mix and [promo] mix): ambience, music (song + ambience
under it), music_only, or alternate (ambience and music in turn, see bot/__main__.py).
Every input is loudness-normalized, so quiet and loud recordings end up at the same level.
"""

from __future__ import annotations

import random
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .core import ROOT

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}
DEFAULTS = {
    "music_dir": "data/music",
    "songs_dir": "data/music/songs",
    "sounds_dir": "data/music/sounds",
    "ambience_level": -24.0,    # LUFS of the bed
    "music_level": -18.0,       # LUFS of a song
    "ambience_under_level": -32.0,  # LUFS of the ambience under a song: just some air
    "duck": 0.35,               # the song's volume while the animal sound plays (1 = no ducking)
    "sound_level": -15.0,       # LUFS of an animal sound: clearly above the bed
    "sound_max_seconds": 3.5,   # longer sounds are cut
    "sound_fade": 1.0,          # seconds of fade-out at the end of every animal sound
    "crossfade": 0.3,           # seconds, between the beds of two places
}


MIXES = ("ambience", "music", "music_only")


@dataclass
class Bed:
    path: Path
    start: float              # seconds into the reel
    end: float
    level: Optional[float] = None   # LUFS; default ambience_level
    offset: float = 0.0       # seconds skipped at the start of the file
    duck: bool = False        # quieter while animal sounds play


@dataclass
class Plan:
    """What a reel's soundtrack is made of: its mix and beds (sounds are added by the reel)."""
    mix: str
    beds: list[Bed] = field(default_factory=list)

    @property
    def song(self) -> Optional[str]:
        return next((b.path.name for b in self.beds if b.duck), None)

    def describe(self) -> str:
        return " + ".join(b.path.name for b in self.beds) or "silent"


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **cfg.get("reel", {})}


def configured_mix(cfg: dict, kind: str) -> str:
    """[reel] mix for fact reels, [promo] / [rush] mix for those: ambience, music, music_only or alternate."""
    section = kind if kind in ("promo", "rush") else "reel"
    return str(cfg.get(section, {}).get("mix", "ambience"))


def lead_in(path: Path, limit: float = 4.0) -> float:
    """Seconds of quiet at the start of a song (its intro fading in, under -28 dB), at most limit."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-t", str(limit + 1), "-i", str(path),
                          "-af", "silencedetect=n=-28dB:d=0.2", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", out)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]
    if starts and ends and starts[0] <= 0.05:
        return min(ends[0], limit)
    return 0.0


def random_song(cfg: dict, rng: random.Random) -> Optional[Path]:
    candidates = tracks(ROOT / settings(cfg)["songs_dir"])
    return rng.choice(candidates) if candidates else None


def plan(cfg: dict, mix: str, duration: float, rng: random.Random,
         bed: Optional[Path] = None, song: Optional[Path] = None) -> Plan:
    """The beds of a reel for a mix. bed: a file to use as the ambience (e.g. --music); song: the song
    (e.g. --song). A mix with a song falls back to the ambience alone when songs_dir is empty."""
    st = settings(cfg)
    if mix not in MIXES:
        mix = rng.choice(["ambience", "music"])
    ambience = bed or bed_for(cfg, None, rng)
    song = (song or random_song(cfg, rng)) if mix != "ambience" else None
    if not song:
        return Plan("ambience", [Bed(ambience, 0.0, duration)] if ambience else [])
    beds = [Bed(song, 0.0, duration, level=st["music_level"], offset=lead_in(song), duck=True)]
    if mix == "music" and ambience:
        beds.append(Bed(ambience, 0.0, duration, level=st["ambience_under_level"]))
    return Plan(mix, beds)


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
                     beds: list, sounds: list[tuple[Path, float]]) -> Optional[Path]:
    """Mix beds (Bed, or (file, start, end)) and sounds [(file, at)] into out (wav, 48 kHz stereo).
    Beds loop if shorter than their slot; a ducked bed gets quieter while the sounds play.
    Returns None if there is nothing to mix."""
    beds = [b if isinstance(b, Bed) else Bed(*b) for b in beds]
    beds = [b for b in beds if b.path]
    sounds = [s for s in sounds if s[0]]
    if not beds and not sounds:
        return None
    st = settings(cfg)
    xf = st["crossfade"]
    norm = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    parts, labels = [], []
    # Play at most sound_max_seconds of each sound, never past the end of the reel, and always fade out
    # over the last sound_fade seconds of what is played: a long sound fades instead of stopping.
    plays = [min(audio_length(path) or st["sound_max_seconds"], st["sound_max_seconds"], max(0.5, duration - at))
             for path, at in sounds]
    # A ducked bed (the song) dips to `duck` from just before each sound to a little after it.
    d = max(0.0, min(1.0, float(st["duck"])))
    dips = "*".join(
        f"(1-{1 - d:.3f}*clip((t-{at - 0.25:.3f})/0.25,0,1)*clip(({at + play + 0.6:.3f}-t)/0.6,0,1))"
        for (_, at), play in zip(sounds, plays)
    )

    # Beds of the same level follow one another (crossfading); beds of different levels are layers.
    for n, b in enumerate(beds):
        if b.offset > 0:
            cmd += ["-ss", f"{b.offset:.3f}"]
        cmd += ["-stream_loop", "-1", "-i", str(b.path)]
        level = b.level if b.level is not None else st["ambience_level"]
        follows = [o for o in beds if o is not b and o.level == b.level]
        last = not any(o.start > b.start for o in follows)
        first = not any(o.start < b.start for o in follows)
        length = (b.end - b.start) + (0 if last else xf)
        chain = [f"atrim=0:{length:.3f}", "asetpts=PTS-STARTPTS", f"loudnorm=I={level}:TP=-3:LRA=11", norm]
        if not first:
            chain.append(f"afade=t=in:st=0:d={xf}")
        elif b.offset > 0:
            chain.append("afade=t=in:st=0:d=0.4")  # the song starts after its intro: no click
        if not last:
            chain.append(f"afade=t=out:st={b.end - b.start:.3f}:d={xf}")
        delay = int(round(b.start * 1000))
        chain.append(f"adelay={delay}|{delay}")
        if b.duck and dips and d < 1:
            chain.append(f"volume='{dips}':eval=frame")
        parts.append(f"[{n}:a]{','.join(chain)}[b{n}]")
        labels.append(f"[b{n}]")
    for m, ((path, at), play) in enumerate(zip(sounds, plays)):
        n = len(beds) + m
        cmd += ["-i", str(path)]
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
