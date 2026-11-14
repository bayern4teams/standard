"""The 5% audit of tier-0 approvals (20-phase-1.md P1-S14): statistics, sample and pause."""


class AuditError(Exception):
    """An audit command that cannot go on. The message says how to fix it (J11)."""
