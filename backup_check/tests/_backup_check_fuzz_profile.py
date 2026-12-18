"""Deterministic Hypothesis profile for every ``@given`` suite in ``backup_check``.

Importing this module registers and loads the ``deterministic`` profile. Every suite
holding a property imports it before its first ``@given`` so the suite can run alone
without relying on import order.
"""

from __future__ import annotations

from hypothesis import HealthCheck, settings

#: Profile name recognized by fuzz presence checks as deterministic.
PROFILE = "deterministic"

settings.register_profile(
    PROFILE,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
settings.load_profile(PROFILE)
