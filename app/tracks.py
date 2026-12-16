"""Where a moving station or node has been, for signed-in members: the choices of how far back, shared by the APRS and mesh pages."""
CHOICES = ((24, "24 hours"), (168, "7 days"), (720, "30 days"), (2160, "90 days"))


def pick(keep_days, signed_in, arg):
    """(choices offered, hours chosen or None for the page's ordinary view). Visitors who are not signed in get no choices."""
    if not signed_in:
        return [], None
    choices = [(h, label) for h, label in CHOICES if h <= max(1, keep_days) * 24]
    try:
        hours = int(arg or 0)
    except ValueError:
        hours = 0
    return choices, hours if hours in [h for h, _l in choices] else None
