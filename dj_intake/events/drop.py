from . import Bars, Event, Found

PHRASE_BARS = 8  # drops land on a phrase boundary, every 8 bars from the first downbeat
LOOK_BARS = 8  # bars of drop measured after a boundary
QUIET_BARS = 4  # bars just before a boundary, where a buildup drops its bass and drums
NEAR_BEST = 0.7  # the first drop is the earliest boundary scoring at least this share of the best one
LOUDNESS_WEIGHT = 2  # how much a drop's own power counts, against how sharp its entry is


class Drop(Event):
    id = "drop"
    name = "Drop"
    purpose = "mix-in"

    def find(self, bars: Bars, genre) -> list[Found]:
        """Phrase boundaries where bass and drums come in hardest, in track order, strong ones only.

        Tested against your hotcue A on hand-set playlists: first drop right on 45 of 80.
        """
        power = bars.bass / max(bars.bass.max(), 1e-9) + bars.hits / max(bars.hits.max(), 1e-9)
        loudest = power.max()
        scored = []
        for bar in range(PHRASE_BARS, bars.first + bars.count - LOOK_BARS + 1, PHRASE_BARS):
            i = bars.index(bar)
            if i - QUIET_BARS < 0:
                continue
            after = power[i:i + LOOK_BARS].mean()
            before = power[i - QUIET_BARS:i].mean()
            scored.append((bar, after / max(before, 1e-9) * (after / loudest) ** LOUDNESS_WEIGHT))
        if not scored:
            return []
        best = max(score for _, score in scored)
        return [Found(bar, float(score / best)) for bar, score in scored if score >= NEAR_BEST * best]
