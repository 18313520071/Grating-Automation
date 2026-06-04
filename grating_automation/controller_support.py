# -*- coding: utf-8 -*-
from __future__ import annotations

import math
import os
import re
from dataclasses import replace
from pathlib import Path

from . import templates as templates_module
from .defaults import expression_template_by_name, numeric_template_by_name
from .interop import DEFAULT_LT_EXE, JSNET2, LTAPIx, OPUtilities, LTJS_SmoothOptical, System, TargetLTAPI
from .models import (
    ExpressionTemplate,
    GratingParams,
    LCDGratingModel,
    LayerParams,
    NSRayGridParams,
    NumericParameterTemplate,
    PickupTemplate,
    RectangularSourceParams,
)
from .templates import (
    DEFAULT_EXPRESSION_GROUP_TEMPLATES,
    DEFAULT_EXPRESSION_TEMPLATES,
    DEFAULT_GRATING_MATERIAL,
    DEFAULT_NUMERIC_PARAMETERS,
    DEFAULT_NUMERIC_PARAMETER_TEMPLATES,
    DEFAULT_PICKUP_GROUP_TEMPLATES,
    DEFAULT_PICKUP_TEMPLATES,
    GRATING_TEXTURE_SURFACE,
    GRATING_TEXTURE_ZONE,
    GRATING_TRIM_MARGIN_PITCHES,
    RGB_SOURCE_TEMPLATES,
)
