"""Every ported Laravel controller. Importing a module registers its routes."""
from __future__ import annotations

from . import c_customer  # noqa: F401
from . import c_driver  # noqa: F401
from . import c_payment  # noqa: F401
from . import c_web  # noqa: F401
from . import c_staff
from . import c_auth  # noqa: F401
from . import c_notes  # noqa: F401
from . import c_manager  # noqa: F401
from . import c_rooms  # noqa: F401

c_staff.bind()
