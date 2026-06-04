# -*- coding: utf-8 -*-
from __future__ import annotations

import math

from .models import ExpressionTemplate, LayerParams, NumericParameterTemplate
from .templates import (
    DEFAULT_EXPRESSION_TEMPLATES,
    DEFAULT_LAYERS,
    DEFAULT_NUMERIC_PARAMETER_TEMPLATES,
    DEFAULT_PICKUP_TEMPLATES,
)

def default_layer_params(grating_height: float = 0.25) -> list[LayerParams]:
    layers = [
        LayerParams(
            key=key,
            label=label,
            entity_name=name,
            width=width,
            height=height,
            thickness=thickness,
            x=0.0,
            y=0.0,
            z=0.0,
            material=material,
        )
        for key, label, name, width, height, thickness, material in DEFAULT_LAYERS
    ]
    auto_stack_layers(layers, grating_height)
    return layers


def auto_stack_layers(layers: list[LayerParams], grating_height: float) -> None:
    current_z = 0.0
    for layer in layers:
        layer.z = current_z
        current_z += layer.thickness


def grating_bottom_z(layers: list[LayerParams]) -> float:
    return max(layer.z + layer.thickness for layer in layers)


def parse_value(text: str):
    for parser in (int, float):
        try:
            return parser(text)
        except ValueError:
            pass
    return text


def numeric_template_by_name(name: str) -> NumericParameterTemplate:
    for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES:
        if template.name == name:
            return template
    raise KeyError(name)


def expression_template_by_name(name: str) -> ExpressionTemplate:
    for template in DEFAULT_EXPRESSION_TEMPLATES:
        if template.name == name:
            return template
    raise KeyError(name)


def evaluate_parameter_expression(expression: str, values: dict[str, float], fallback: float = 0.0) -> float:
    allowed = {name: getattr(math, name) for name in ("sin", "cos", "tan", "sqrt", "radians", "degrees")}
    allowed.update(values)
    try:
        return float(eval(expression.replace("^", "**"), {"__builtins__": {}}, allowed))
    except Exception:
        return fallback


def pickup_expression_for(name: str, fallback: str) -> str:
    for template in DEFAULT_PICKUP_TEMPLATES:
        if template.name == name and template.pickup_expression:
            return template.pickup_expression
    return fallback
