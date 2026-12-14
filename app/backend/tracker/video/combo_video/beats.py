"""A song's beats, found once when it is added (numpy only; no new dependency) and kept in its song record.

The method is the usual one (Ellis 2007, what librosa's beat tracker does): ffmpeg decodes the song to mono
22.05 kHz; an onset strength per 512-sample hop is the spectral flux of the log magnitude spectrum (how much
louder each frequency got than the hop before, summed); the tempo is the lag where that curve best matches itself
(autocorrelation) between 60 and 200 BPM, weighted toward 120 BPM by a log-normal prior a little over an octave
wide; the beats are the path of onset peaks that best keeps that spacing (dynamic programming: each beat adds its
onset strength and pays for any step away from one beat period). Weak beats before the music starts or after it
ends are dropped. -> {"v", "seconds", "tempo", "beats"} (seconds into the song).
"""
import logging
import math
import subprocess

import numpy as np

logger = logging.getLogger(__name__)

VERSION = 1
RATE = 22050
HOP = 512
N_FFT = 2048
BPM_LOW, BPM_HIGH, BPM_PRIOR = 60.0, 200.0, 120.0
TIGHTNESS = 100.0
LAG = 2                        # hops from a frame's centre to where its beat is placed (see analyse_samples)
SILENCE = 1e-3                 # RMS below this (about -60 dBFS) is silence: no beats
FLAT = 1e-9                    # an onset curve with no more spread than this has no beats
# Spectral flux below this anywhere is no onset at all (measured 12-04: a steady tone peaks at 0.0006, white noise
# at 0.17, clicks at 5, a song at 2): such a curve is not normalised up into beats.
FLUX_FLOOR = 0.01
MAX_SECONDS = 20 * 60          # a longer file is read up to here


def decode(path, ffmpeg, timeout=120):
    """The song as mono float samples at RATE."""
    from core.config import get_subprocess_args
    proc = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(path), "-t", str(MAX_SECONDS),
                           "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
                          capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **get_subprocess_args())
    if proc.returncode != 0:
        said = (proc.stderr or b"").decode("utf-8", "replace").strip()[-200:]
        raise ValueError(f"ffmpeg could not read the song: {said or 'it failed'}")
    return np.frombuffer(proc.stdout, dtype="<f4").astype(np.float64)


def onset_strength(samples):
    """Spectral flux of the log magnitude spectrum, one value per hop, normalised to unit spread."""
    if len(samples) < N_FFT:
        return np.zeros(0)
    count = 1 + (len(samples) - N_FFT) // HOP
    window = np.hanning(N_FFT)
    flux = np.zeros(count)
    previous = None
    for at in range(0, count, 256):        # a block of frames at a time keeps memory small
        idx = np.arange(at, min(count, at + 256))[:, None] * HOP + np.arange(N_FFT)[None, :]
        spectrum = np.log1p(100.0 * np.abs(np.fft.rfft(samples[idx] * window, axis=1)))
        if previous is not None:
            spectrum = np.vstack([previous, spectrum])
        rises = np.maximum(0.0, np.diff(spectrum, axis=0)).mean(axis=1)
        flux[at + (1 if previous is None else 0):at + len(idx)] = rises
        previous = spectrum[-1:]
    flux -= np.convolve(flux, np.ones(16) / 16, mode="same")   # take out the slow loudness changes
    flux = np.maximum(0.0, flux)
    spread = flux.std()
    if not len(flux) or float(flux.max()) < FLUX_FLOOR or spread <= FLAT:
        return np.zeros_like(flux)
    return flux / spread


def tempo(onset):
    """Beats per minute and the beat period in hops."""
    hop_s = HOP / RATE
    low, high = int(60 / (BPM_HIGH * hop_s)), int(math.ceil(60 / (BPM_LOW * hop_s)))
    if len(onset) < 2 * high:
        return BPM_PRIOR, 60 / (BPM_PRIOR * hop_s)
    centered = onset - onset.mean()
    size = 1 << int(math.ceil(math.log2(2 * len(centered))))
    spectrum = np.fft.rfft(centered, size)
    auto = np.fft.irfft(spectrum * np.conj(spectrum))[:high + 1]
    lags = np.arange(low, high + 1)
    bpm = 60 / (lags * hop_s)
    prior = np.exp(-0.5 * (np.log2(bpm / BPM_PRIOR) / 1.0) ** 2)
    score = auto[low:high + 1] / np.maximum(1, len(onset) - lags) * prior
    best = int(lags[int(np.argmax(score))])
    # refine to a fraction of a hop with a parabola through the peak and its neighbours
    a, b, c = (auto[best - 1], auto[best], auto[best + 1]) if low < best < high else (0, 1, 0)
    shift = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) else 0.0
    period = best + max(-0.5, min(0.5, shift))
    return 60 / (period * hop_s), period


def track(onset, period):
    """Beat positions (hops) by dynamic programming over the onset curve."""
    n = len(onset)
    if not n or float(np.max(onset)) <= FLAT:
        return []                      # nothing rises anywhere: silence or one flat tone
    local = np.convolve(onset, np.exp(-0.5 * (np.arange(-period, period + 1) * 32 / period) ** 2), mode="same")
    score = local.copy()
    back = np.full(n, -1)
    span = np.arange(-int(round(2 * period)), -int(round(period / 2)) + 1)
    cost = -TIGHTNESS * np.log(-span / period) ** 2
    for t in range(n):
        prev = t + span
        ok = prev >= 0
        if not ok.any():
            continue
        candidates = score[prev[ok]] + cost[ok]
        k = int(np.argmax(candidates))
        if candidates[k] > 0:
            score[t] = local[t] + candidates[k]
            back[t] = prev[ok][k]
    # the last beat: the best-scoring peak near the end
    peaks = [t for t in range(1, n - 1) if score[t] > 0 and score[t] >= score[t - 1] and score[t] >= score[t + 1]
             and (score[t] > score[t - 1] or score[t] > score[t + 1])]
    if not peaks:
        return []
    top = max(score[t] for t in peaks)
    last = max(t for t in peaks if score[t] >= 0.5 * top)
    beats = [last]
    while back[beats[-1]] >= 0:
        beats.append(int(back[beats[-1]]))
    beats.reverse()
    # drop weak beats at the ends (silence before the music, a fade after it)
    strength = local[beats]
    floor = 0.5 * float(np.sqrt(np.mean(strength ** 2))) if len(strength) else 0.0
    first = next((i for i, v in enumerate(strength) if v >= floor), 0)
    end = len(beats) - next((i for i, v in enumerate(strength[::-1]) if v >= floor), 0)
    return beats[first:end]


def analyse_samples(samples):
    if not len(samples) or float(np.sqrt(np.mean(np.square(samples)))) < SILENCE:
        return {"v": VERSION, "seconds": round(len(samples) / RATE, 3), "tempo": None, "beats": []}
    onset = onset_strength(samples)
    bpm, period = tempo(onset)
    beats = track(onset, period)
    # A beat's time is LAG hops after the centre of its frame, where librosa puts it: the Pichu video was cut to
    # librosa's beats (scratch song.json), and on its song these land on them (median 0 ms, measured 12-04).
    return {"v": VERSION, "seconds": round(len(samples) / RATE, 3), "tempo": round(bpm, 2),
            "beats": [round(((b + LAG) * HOP + N_FFT / 2) / RATE, 3) for b in beats]}


def analyse(path, ffmpeg):
    return analyse_samples(decode(path, ffmpeg))


def video_beats(analysis, offset, frames=None):
    """The beats on the video's clock: video frames (60 a second) at which a beat of the song plays, the song
    starting ``offset`` seconds in at video time 0."""
    out = []
    for beat in (analysis or {}).get("beats") or ():
        if beat < offset:
            continue
        frame = int(math.floor((beat - offset) * 60 + 0.5))
        if frames is not None and frame >= frames:
            break
        out.append(frame)
    return out
