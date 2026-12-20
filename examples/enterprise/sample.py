"""Synthetic example; this file is indexed, not executed."""
def classify_ticket(priority: int) -> str:
    """Return an escalation category."""
    return "urgent" if priority >= 4 else "standard"
