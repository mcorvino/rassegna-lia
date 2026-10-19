"""Montaggio audio: sigla, stacchi tra le sezioni e voce, poi MP3 con copertina.

La sigla viene generata qui (musica originale sintetizzata, nessun diritto da pagare).
Se preferisci una tua musica, metti i file in assets/ e indicali in config.yaml (sigla.file_*).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

SR = 24000  # frequenza di campionamento di lavoro (quella delle voci Google)


# ── Conversioni ──────────────────────────────────────────────────────────────

def decode(data: bytes) -> np.ndarray:
    """Qualsiasi audio (mp3, wav…) -> array mono float32 a 24 kHz."""
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "f32le",
                          "-ac", "1", "-ar", str(SR), "pipe:1"],
                         input=data, capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32).copy()


def load_file(path: Path) -> np.ndarray:
    return decode(path.read_bytes())


def encode_mp3(samples: np.ndarray, dest: Path, cover: Path | None = None,
               title: str = "", artist: str = "", bitrate: str = "96k") -> None:
    pcm = np.clip(samples, -1, 1).astype(np.float32).tobytes()
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "f32le", "-ac", "1", "-ar", str(SR), "-i", "pipe:0"]
    if cover and cover.exists():
        cmd += ["-i", str(cover), "-map", "0:a", "-map", "1:v", "-c:v", "mjpeg",
                "-disposition:v", "attached_pic", "-metadata:s:v", "title=Cover"]
    cmd += ["-c:a", "libmp3lame", "-b:a", bitrate, "-id3v2_version", "3",
            "-metadata", f"title={title}", "-metadata", f"artist={artist}", str(dest)]
    subprocess.run(cmd, input=pcm, check=True)


# ── Sigla sintetizzata ───────────────────────────────────────────────────────

def _hz(note: str) -> float:
    names = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8,
             "A": 9, "A#": 10, "B": 11}
    name, octave = note[:-1], int(note[-1])
    return 440.0 * 2 ** ((names[name] + 12 * (octave + 1) - 69) / 12)


def _epiano(freq: float, dur: float, vel: float = 1.0) -> np.ndarray:
    """Nota di piano elettrico: armoniche con decadimento + un "tine" brillante iniziale."""
    t = np.arange(int(dur * SR)) / SR
    tone = sum(a * np.sin(2 * np.pi * freq * k * t) * np.exp(-t * (1.6 + 0.9 * k))
               for k, a in ((1, 1.0), (2, 0.32), (3, 0.10), (4, 0.04)))
    tine = 0.18 * np.sin(2 * np.pi * freq * 7.0 * t) * np.exp(-t * 28)
    attack = np.minimum(1, t / 0.006)
    return (tone + tine) * attack * vel


def _bass(freq: float, dur: float, vel: float = 0.5) -> np.ndarray:
    t = np.arange(int(dur * SR)) / SR
    return vel * np.sin(2 * np.pi * freq * t) * np.exp(-t * 1.2) * np.minimum(1, t / 0.02)


def _place(track: np.ndarray, sound: np.ndarray, at: float) -> None:
    i = int(at * SR)
    j = min(len(track), i + len(sound))
    track[i:j] += sound[: j - i]


def _reverb(x: np.ndarray, seconds: float = 1.4, mix: float = 0.22, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    ir = rng.standard_normal(len(t)) * np.exp(-t / 0.35)
    ir /= np.sqrt(np.sum(ir ** 2))
    n = len(x) + len(ir) - 1
    wet = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(ir, n), n)[: len(x)]
    return (1 - mix) * x + mix * wet


def _finish(x: np.ndarray, peak: float, fade_out: float = 0.0) -> np.ndarray:
    x = _reverb(x)
    if fade_out:
        n = int(fade_out * SR)
        x[-n:] *= np.linspace(1, 0, n) ** 2
    m = np.max(np.abs(x)) or 1
    return (x / m * peak).astype(np.float32)


def jingle(kind: str, peak: float = 0.5) -> np.ndarray:
    """'intro' (~6 s), 'stacco' (~1.8 s), 'outro' (~5 s): tema originale in do maggiore."""
    beat = 0.25                                            # ottavo a 120 bpm
    if kind == "intro":
        x = np.zeros(int(6.2 * SR))
        arp = ["C4", "E4", "G4", "B4", "D5", "B4", "G4", "E4", "F4", "A4", "C5", "E5"]
        for i, n in enumerate(arp):
            _place(x, _epiano(_hz(n), 1.6, 0.55), i * beat)
        _place(x, _bass(_hz("C2"), 2.0), 0.0)
        _place(x, _bass(_hz("F2"), 1.2), 8 * beat)
        for n in ("C4", "E4", "G4", "D5", "A4"):              # accordo finale C6/9, lungo
            _place(x, _epiano(_hz(n), 3.2, 0.42), 12 * beat)
        _place(x, _bass(_hz("C2"), 3.0), 12 * beat)
        return _finish(x, peak, fade_out=1.6)
    if kind == "stacco":
        x = np.zeros(int(1.9 * SR))
        for i, n in enumerate(["G4", "C5", "E5"]):
            _place(x, _epiano(_hz(n), 1.4, 0.6), i * 0.12)
        for n in ("C4", "G4"):
            _place(x, _epiano(_hz(n), 1.6, 0.3), 0.36)
        return _finish(x, peak * 0.8, fade_out=0.6)
    if kind == "outro":
        x = np.zeros(int(5.4 * SR))
        arp = ["E5", "C5", "A4", "F4", "D5", "B4", "G4", "D4"]
        for i, n in enumerate(arp):
            _place(x, _epiano(_hz(n), 1.6, 0.5), i * beat)
        _place(x, _bass(_hz("F2"), 1.0), 0.0)
        _place(x, _bass(_hz("G2"), 1.0), 4 * beat)
        for n in ("C4", "E4", "G4", "C5"):
            _place(x, _epiano(_hz(n), 3.0, 0.42), 8 * beat)
        _place(x, _bass(_hz("C2"), 2.8), 8 * beat)
        return _finish(x, peak, fade_out=1.8)
    raise ValueError(kind)


# ── Montaggio ────────────────────────────────────────────────────────────────

def _silence(sec: float) -> np.ndarray:
    return np.zeros(int(sec * SR), dtype=np.float32)


def _normalize_voice(x: np.ndarray, target_rms: float = 0.09) -> np.ndarray:
    rms = float(np.sqrt(np.mean(x ** 2))) or 1.0
    y = x * (target_rms / rms)
    return np.clip(y, -0.98, 0.98).astype(np.float32)


def assemble(voices: list[tuple[str, np.ndarray]], cfg_sigla: dict, root: Path) -> np.ndarray:
    """voices: [(sezione, audio voce)] in ordine. Restituisce l'episodio completo."""
    use = cfg_sigla.get("enabled", True)

    def music(kind: str) -> np.ndarray | None:
        if not use:
            return None
        f = cfg_sigla.get(f"file_{kind}")
        if f and (root / f).exists():
            m = load_file(root / f)
            peak = np.max(np.abs(m)) or 1
            return (m / peak * cfg_sigla.get("volume", 0.5)).astype(np.float32)
        return jingle(kind, cfg_sigla.get("volume", 0.5))

    parts: list[np.ndarray] = []
    intro, stacco, outro = music("intro"), music("stacco"), music("outro")
    voices = [(s, _normalize_voice(v)) for s, v in voices if len(v)]

    for i, (section, voice) in enumerate(voices):
        if i == 0 and intro is not None:
            # la voce entra mentre la coda della sigla sfuma (sotto, a volume ridotto)
            overlap = min(int(1.4 * SR), len(intro) // 3)
            head = intro[:-overlap]
            tail = intro[-overlap:] * 0.45
            start = voice.copy()
            start[: len(tail)] += tail[: len(start)]
            parts += [head, start]
            continue
        prev = voices[i - 1][0]
        if stacco is not None and section != prev and section not in ("chiusura",):
            parts += [_silence(0.35), stacco, _silence(0.15)]
        else:
            parts.append(_silence(0.45))
        parts.append(voice)
    if outro is not None:
        parts += [_silence(0.5), outro]
    return np.concatenate(parts).astype(np.float32)
