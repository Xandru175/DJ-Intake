import numpy as np

from . import Bars, Event, Found

STEP_BARS = 4  # a drop can start on any 4-bar boundary; landing on 8 or 16 counts in its favour
LOOK_BARS = 8  # bars measured after a boundary
QUIET_BARS = 4  # bars just before a boundary, where a buildup drops its bass and drums
DROP_BARS = 16  # bars after a boundary that are held against the track's loudest stretch of the same length
NEAR_LOUDEST = 0.75  # a drop's bass and drums reach this share of the loudest stretch; under it, it is an intro or a build

# Learned from your hand-set hotcue A (drop = A + 16 bars) by `python -m dj_intake.tune.train_drop`,
# one weight per feature in features(). Rerun it to retrain after setting more cues by hand.
WEIGHTS = np.array([0.316, 1.118, -0.208, -0.56, 0.524, 0.876, 2.356, -1.831, -1.058, 1.555, 1.811,
                    -8.836, 1.415, -1.982, 0.0])


class Drop(Event):
    id = "drop"
    name = "Drop"
    purpose = "mix-in"

    def find(self, bars: Bars, genre) -> list[Found]:
        """Boundaries ranked by how much they look like the first drop, most likely first.

        Exact on 61% of 837 hand-set DnB tracks (57% before the loudest check, the old rules: 49%).
        Most misses are 16 bars out, often where a hand-set A sits 32 bars before the drop rather than 16.
        The loudest check halved the picks that land early, on an intro (16% to 7% of tracks). As one
        more learned weight it changed nothing, so it is a rule: boundaries under NEAR_LOUDEST are out.
        """
        numbers, x = features(bars)
        if not len(numbers):
            return []
        score = x @ WEIGHTS
        full = near_loudest(bars, numbers) >= NEAR_LOUDEST
        if full.any():  # an intro with bass and drums scores like a drop, but plays well under the real one
            score = np.where(full, score, -np.inf)
        chance = np.exp(score - score.max())
        chance /= chance.sum()
        order = np.argsort(-chance)
        return [Found(int(numbers[i]), float(chance[i] / chance[order[0]])) for i in order if chance[i] > 0.01]


def near_loudest(bars: Bars, numbers: np.ndarray) -> np.ndarray:
    """For each boundary, the bass and drums of the DROP_BARS after it as a share of the track's loudest DROP_BARS."""
    norm = lambda a: a / max(a.max(), 1e-9)
    power = norm(bars.bass) + norm(bars.hits)
    loudest = max(np.convolve(power, np.ones(DROP_BARS) / DROP_BARS, mode="valid").max(), 1e-9)
    return np.array([power[n - bars.first:n - bars.first + DROP_BARS].mean() / loudest for n in numbers])


def features(bars: Bars) -> tuple[np.ndarray, np.ndarray]:
    """(bar numbers, one feature row each) for every candidate boundary."""
    norm = lambda a: a / max(a.max(), 1e-9)
    bass, hits, level = norm(bars.bass), norm(bars.hits), norm(bars.level)
    power = bass + hits
    first, count = bars.first, bars.count
    numbers, rows, loudest_so_far = [], [], 0.0
    for bar in range(STEP_BARS * int(np.ceil(first / STEP_BARS)), first + count - LOOK_BARS, STEP_BARS):
        i = bar - first
        if i < LOOK_BARS:
            continue

        def mean(a, begin, end):
            return a[max(i + begin, 0):max(i + end, 0)].mean() if i + end > 0 else 0.0

        after, after_long = mean(power, 0, LOOK_BARS), mean(power, 0, 2 * LOOK_BARS)
        before, before_long = mean(power, -QUIET_BARS, 0), mean(power, -LOOK_BARS, 0)
        rows.append([after, after_long, before, before_long, after - before, after - before_long,
                     mean(bass, 0, LOOK_BARS) - mean(bass, -QUIET_BARS, 0),
                     mean(hits, 0, LOOK_BARS) - mean(hits, -QUIET_BARS, 0),
                     after - loudest_so_far, bar % 8 == 0, bar % 16 == 0, (bar - first) / count,
                     mean(level, 0, LOOK_BARS), mean(level, 0, LOOK_BARS) - mean(level, -QUIET_BARS, 0), 1.0])
        numbers.append(bar)
        loudest_so_far = max(loudest_so_far, after)
    return np.array(numbers), np.array(rows, dtype=float)
