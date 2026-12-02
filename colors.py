import random


def random_color_code() -> str:
    """Return a random color code as a '#RRGGBB' hex string."""
    return "#{:06X}".format(random.randrange(0x1000000))
