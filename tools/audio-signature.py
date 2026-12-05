#!/usr/bin/env python3
"""Audio glitch signatures: from a mark the user took while playing, to a check
a scripted run can repeat.

The toolkit's audio smoke test (apu_stats.c) saves, at each mark (Pause in the
game window), mark-<time>.wav (the last 10 s of sound, ending at the mark) and
mark-<time>.txt (the events of the minute before, the totals, the voices mixed
in the last second, the pad input). A headless run writes the same events with
RECOMP_AUDIO_EVENTS=<file>.

  make  <mark.txt> [-o sig.json] [--around S]
        Finds the glitch in the mark's WAV (the sharpest jump in the 3 s before
        the mark: people press a moment after they hear it), takes the events
        within --around seconds of it (default 0.5) as the signature, and says
        what the mark's voices and input were. Prints the signature; -o saves it.
  match <sig.json> <events.txt> [--wav run.wav]
        Every place in a run's event file where the signature's kinds occur
        together within its window. Exit 0 when it recurred.
  scan  <file.wav>
        The sharpest jumps in a WAV (a run's RECOMP_AUDIO_WAV, or a mark's),
        with whether each sits on an APU frame edge.

Signatures name kinds of event, never voices: voice numbers change from run
to run. The WAV and event files are game output; keep them out of every
repository.
"""
import argparse
import json
import os
import re
import sys
import wave

try:
    import numpy as np
except ImportError:          # the scan needs it; make/match without a WAV do not
    np = None

RATE = 48000
FRAME = 32                   # samples per APU frame
SYMPTOMS = {"hole", "click", "frame edge", "clip"}


def read_wav(path):
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2:
            raise SystemExit(f"{path}: 16-bit PCM expected")
        ch = w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.int32)
    return data.reshape(-1, ch), w.getframerate()


def jumps(pcm, start, end, top=5):
    """The sharpest isolated jumps between sample start and end: the second
    difference against the mean one of the 512 samples around it, as the
    toolkit's click check does. Returns (index, size, ratio), largest ratio
    first, at least 50 ms apart."""
    if np is None:
        raise SystemExit("numpy is needed to read a WAV: pip install numpy")
    # d2[i] is centred on sample i: a step at sample s shows at s - 1 and s
    d2 = np.zeros(len(pcm))
    for c in range(pcm.shape[1]):
        col = pcm[:, c].astype(np.float64)
        d = np.abs(col[2:] - 2 * col[1:-1] + col[:-2])
        d2[1:-1] = np.maximum(d2[1:-1], d)
    k = 512
    mean = np.convolve(d2, np.ones(k) / k, mode="same") + 1.0
    ratio = d2 / mean
    start, end = max(1, start), min(len(pcm) - 1, end)
    seg = ratio[start:end]
    out = []
    for i in np.argsort(seg)[::-1]:
        idx = start + int(i)
        if d2[idx] < 300:
            continue
        if all(abs(idx - j) > RATE // 20 for j, _, _ in out):
            out.append((idx, int(d2[idx]), float(ratio[idx])))
        if len(out) >= top:
            break
    return out


def parse_mark(path):
    """The sections of a mark's txt."""
    mark = {"events": [], "totals": {}, "voices": [], "input": "", "run_s": None}
    section = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            m = re.match(r"# audio mark at run ([\d.]+) s", line)
            if m:
                mark["run_s"] = float(m.group(1))
                continue
            if line.startswith("["):
                section = line[1:line.index("]")]
                if section == "totals":
                    for k, v in re.findall(r"(\w[\w ]*?)=(-?\d+)", line[len("[totals]"):]):
                        mark["totals"][k.strip()] = int(v)
                continue
            if section == "events":
                m = re.match(r"\s*(-?[\d.]+) (.{10}) ?(.*)$", line)
                if m:
                    mark["events"].append((float(m.group(1)), m.group(2).strip(), m.group(3)))
            elif section == "voices" and line.strip():
                mark["voices"].append(line)
            elif section == "input" and line.strip():
                mark["input"] = line.strip()
    return mark


def cmd_make(a):
    mark = parse_mark(a.mark)
    wav = os.path.splitext(a.mark)[0] + ".wav"
    glitch = None
    if np is not None and os.path.exists(wav):
        pcm, _ = read_wav(wav)
        n = len(pcm)
        found = jumps(pcm, n - 3 * RATE, n - RATE // 10, top=3)
        if found:
            idx, size, ratio = found[0]
            # the WAV ends at the mark and starts on an APU frame
            glitch = {"rel_s": round((idx - n) / RATE, 3), "jump": size, "ratio": round(ratio, 1),
                      "frame_edge": (idx + 1) % FRAME < 2}
    centre = glitch["rel_s"] if glitch else None
    if centre is not None:
        near = [e for e in mark["events"] if abs(e[0] - centre) <= a.around]
    else:
        near = [e for e in mark["events"] if -3.0 <= e[0] <= 0]
    kinds = sorted({k for _, k, _ in near if k != "mark"})
    sig = {
        "from": os.path.basename(a.mark),
        "kinds": kinds,
        "window_s": max(a.around * 2, 0.5),
        "glitch": glitch,
        "events": [{"rel_s": t, "kind": k, "value": v} for t, k, v in near],
        "streams": [v for v in mark["voices"] if " stream " in v],
        "voices": mark["voices"],
        "input": mark["input"],
        "run_s": mark["run_s"],
    }
    print(f"mark {sig['from']} at run {mark['run_s']} s")
    if glitch:
        print(f"  glitch in the WAV {-glitch['rel_s']:.3f} s before the mark: jump {glitch['jump']},"
              f" {glitch['ratio']}x the sound around it, {'on' if glitch['frame_edge'] else 'off'} an APU frame edge")
    else:
        print("  no WAV glitch found (or no numpy): events of the 3 s before the mark used")
    print(f"  events near it: {', '.join(f'{k} {t:+.3f}' for t, k, _ in near) or 'none'}")
    print(f"  signature: {' + '.join(kinds) or '(no event: the checks did not see it)'}")
    causes = [k for k in kinds if k not in SYMPTOMS]
    if kinds and not causes:
        print("  only symptoms: the cause is inside the mix; candidates are the voices below")
    print(f"  voices mixed in the last second: {len(mark['voices'])}"
          f" ({len(sig['streams'])} streams)")
    for v in mark["voices"][:12]:
        print("    " + v)
    if mark["input"]:
        print(f"  input before the mark (RECOMP_PAD_SCRIPT from run {mark['run_s'] - 60:.1f} s): {mark['input'][:200]}")
    if a.o:
        with open(a.o, "w", encoding="utf-8") as f:
            json.dump(sig, f, indent=1)
        print(f"  saved {a.o}")
    return 0


def parse_events(path):
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"\s*([\d.]+) (.{10}) ?(.*)$", line)
            if m and not line.startswith("#"):
                out.append((float(m.group(1)), m.group(2).strip(), m.group(3)))
    return out


def cmd_match(a):
    with open(a.sig, encoding="utf-8") as f:
        sig = json.load(f)
    kinds, win = set(sig["kinds"]), sig["window_s"]
    if not kinds:
        print("the signature has no events: match it by ear or by --wav")
    ev = parse_events(a.events)
    hits = []
    for i, (t, k, _) in enumerate(ev):
        if k not in kinds:
            continue
        got = {e[1] for e in ev if abs(e[0] - t) <= win and e[1] in kinds}
        if got == kinds and not any(abs(t - h) <= win for h in hits):
            hits.append(t)
    print(f"{a.events}: signature {' + '.join(sorted(kinds))} within {win} s: {len(hits)} time(s)")
    for t in hits:
        near = [f"{k} {e:.3f} {v}" for e, k, v in ev if abs(e - t) <= win]
        print(f"  run {t:.3f} s: " + "; ".join(near))
    if a.wav:
        cmd_scan(argparse.Namespace(wav=a.wav))
    return 0 if hits else 1


def cmd_scan(a):
    pcm, rate = read_wav(a.wav)
    if rate != RATE:
        print(f"{a.wav}: {rate} Hz, frame edges assume {RATE}")
    for idx, size, ratio in jumps(pcm, 0, len(pcm), top=15):
        print(f"  {idx / RATE:9.3f} s  jump {size:6d}  {ratio:7.1f}x  {'frame edge' if (idx + 1) % FRAME < 2 else ''}")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("mark")
    m.add_argument("-o")
    m.add_argument("--around", type=float, default=0.5)
    m.set_defaults(fn=cmd_make)
    m = sub.add_parser("match")
    m.add_argument("sig")
    m.add_argument("events")
    m.add_argument("--wav")
    m.set_defaults(fn=cmd_match)
    m = sub.add_parser("scan")
    m.add_argument("wav")
    m.set_defaults(fn=cmd_scan)
    a = p.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
