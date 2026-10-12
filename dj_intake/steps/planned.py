"""Steps shown in the menu but not built yet. Each moves to its own module when built."""

from . import Step


class Planned(Step):
    built = False


class Hotcue(Planned):
    id = "hotcue"
    title = "Hotcue before the drop"
    description = "The genre's bar count before the drop. Flags the ones it is unsure of with a colour."
    order = 70
