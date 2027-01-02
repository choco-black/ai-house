"""Self-cognition v1 package for resident self-model, goals, interests, and reflection.

This package intentionally has zero imports from ``server.py`` or ``habitat.py``
so it can be safely imported anywhere without circular dependencies.
"""

from . import goals, reflection, self_model

__all__ = ["goals", "reflection", "self_model"]
