"""Importing this module registers every event handler (consumer groups)."""
from roados.modules.billing import handlers as _billing  # noqa: F401
from roados.modules.dispatch import handlers as _dispatch  # noqa: F401
from roados.modules.notifications import handlers as _notifications  # noqa: F401
from roados.modules.shipments import handlers as _shipments  # noqa: F401
