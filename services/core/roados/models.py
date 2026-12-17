"""Imports every module's models so SQLAlchemy metadata (and Alembic) see the complete schema."""
from roados.modules.billing import models as billing  # noqa: F401
from roados.modules.customers import models as customers  # noqa: F401
from roados.modules.dispatch import models as dispatch  # noqa: F401
from roados.modules.drivers import models as drivers  # noqa: F401
from roados.modules.fleet import models as fleet  # noqa: F401
from roados.modules.freight import models as freight  # noqa: F401
from roados.modules.identity import models as identity  # noqa: F401
from roados.modules.maintenance import models as maintenance  # noqa: F401
from roados.modules.notifications import models as notifications  # noqa: F401
from roados.modules.organizations import models as organizations  # noqa: F401
from roados.modules.roadside import models as roadside  # noqa: F401
from roados.modules.shipments import models as shipments  # noqa: F401
from roados.modules.tracking import models as tracking  # noqa: F401
from roados.platform import models as platform  # noqa: F401
