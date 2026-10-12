"""Steps shown in the menu but not built yet. Each moves to its own module when built."""

from . import Step


class Planned(Step):
    built = False
