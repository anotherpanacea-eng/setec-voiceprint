#!/usr/bin/env python3
"""Permanent schema-1.x launcher for zero_shot_provenance_read.

Written without a ``__file__`` bootstrap: direct execution already puts scripts/ first on
sys.path, and new launchers may not add exemption rows (specs/svp-packaging-conversion.md).
"""

import sys

from setec.surfaces import zero_shot_provenance_read as _mod
from setec.surfaces.zero_shot_provenance_read import TASK_SURFACE

if __name__ == "__main__":
    sys.exit(_mod.main())
else:
    sys.modules[__name__] = _mod
