"""Notes, target partials, and the bar set."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field

import numpy as np

_NAMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_number(note: str) -> int:
    """MIDI note number of a name like 'F3', 'Gb3', 'F#4', 'Bb5'."""
    m = re.fullmatch(r"\s*([A-Ga-g])([#b♯♭]*)(-?\d+)\s*", note)
    if not m:
        raise ValueError(f"can't read note {note!r}")
    letter, acc, octave = m.groups()
    semis = _NAMES[letter.upper()] + acc.count("#") + acc.count("♯") - acc.count("b") - acc.count("♭")
    return 12 * (int(octave) + 1) + semis


def note_freq(note: str, a4: float = 440.0) -> float:
    return a4 * 2.0 ** ((note_number(note) - 69) / 12.0)


def cents(f, ref) -> np.ndarray:
    return 1200.0 * np.log2(np.asarray(f, float) / np.asarray(ref, float))


@dataclass
class BarSpec:
    """One bar to design: its note, blank dimensions, and the partials it should hit."""

    note: str
    length: float
    width: float
    thickness: float
    targets: np.ndarray                    # Hz, one per tuned partial
    weights: np.ndarray | None = None      # relative importance of each partial
    extra: dict = field(default_factory=dict)

    @property
    def fundamental(self) -> float:
        return float(self.targets[0])

    @property
    def ratios(self) -> np.ndarray:
        return self.targets / self.targets[0]

    def w(self) -> np.ndarray:
        return np.ones(len(self.targets)) if self.weights is None else np.asarray(self.weights, float)


def targets_from_ratios(note: str, ratios, a4: float = 440.0) -> np.ndarray:
    return note_freq(note, a4) * np.asarray(ratios, float)


def load_legacy_csv(path: str, thickness: float = 12.7) -> list[BarSpec]:
    """Read the original OpenVibes BarTargets.csv (note,length,width,targetFundamental,targetHarm1,targetHarm2)."""
    bars = []
    with open(path, newline="") as fh:
        for row in csv.DictReader(fh):
            t = np.array([float(row["targetFundamental"]), float(row["targetHarm1"]), float(row["targetHarm2"])])
            bars.append(BarSpec(row["note"], float(row["length"]), float(row["width"]), thickness, t))
    return bars
