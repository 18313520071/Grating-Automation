# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from .controller_support import *


class ParametricControlMixin:
    @staticmethod
    def _cmd_quote(text: object) -> str:
        return f'"{str(text).replace(chr(34), chr(39))}"'

    def lt_command(self, command: str, action: str, warn: bool = True) -> bool:
        try:
            result = self.lt.Cmd(command)
        except Exception as exc:
            if warn:
                print(f"Warning: {action} failed: {exc}")
            return False
        try:
            if int(result) == 0:
                return True
        except Exception:
            pass
        if str(result) == "ltStatusSuccess":
            return True
        if warn:
            print(f"Warning: {action} failed, return code = {result}; command = {command}")
        return False

    def list_parametric_items(self, filter_name: str) -> list[str]:
        self.refresh_pointer()
        try:
            item_list, status = self.lt.DbList("PARAMETRIC_CONTROLS[1]", filter_name, 0)
        except Exception:
            return []
        if int(status) != 0:
            return []
        try:
            count_result = self.lt.ListSize(item_list, 0)
            count = int(count_result[0] if isinstance(count_result, tuple) else count_result)
        except Exception:
            return []
        keys: list[str] = []
        for index in range(1, count + 1):
            try:
                item_result = self.lt.ListAtPos(item_list, index, 0)
                key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
            except Exception:
                continue
            if key:
                keys.append(key)
        return keys

    def parametric_item_name(self, key: str) -> str:
        try:
            result = self.lt.DbGet(key, "Name", 0, 0, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    def find_parametric_item(self, filter_name: str, name: str) -> str:
        for key in self.list_parametric_items(filter_name):
            if self.parametric_item_name(key) == name:
                return key
        return ""

    def read_numeric_parameter_values(self, names: list[str] | tuple[str, ...] | set[str]) -> dict[str, float]:
        values: dict[str, float] = {}
        for name in names:
            key = self.find_parametric_item("NUMERIC_PARAMETER", name)
            if not key:
                continue
            value = self.db_get_value(key, "Value", None)
            try:
                values[name] = float(value)
            except (TypeError, ValueError):
                continue
        return values

    def read_expression_parameter_values(self, names: list[str] | tuple[str, ...] | set[str]) -> dict[str, str]:
        values: dict[str, str] = {}
        for name in names:
            key = self.find_real_expression_item(name)
            if not key:
                continue
            for field in ("Pickup Expression", "Expression"):
                expression = self.db_get_text(key, field).strip()
                if expression:
                    values[name] = expression
                    break
        return values

    def ensure_numeric_parameter(self, name: str, value: float | int, description: str) -> bool:
        key = self.find_parametric_item("NUMERIC_PARAMETER", name)
        if key:
            ok = self._warn_if_failed(self.lt.DbSet(key, "Value", float(value), 0, 0), f"Update numeric parameter {name}")
            self._warn_if_failed(self.lt.DbSet(key, "Description", description, 0, 0), f"Update numeric parameter description {name}")
            return ok
        command = f"AddParameter {self._cmd_quote(name)} {float(value):.12g} {self._cmd_quote(description)}"
        return self.lt_command(command, f"Add numeric parameter {name}")

    def ensure_string_parameter(self, name: str, value: str, description: str) -> bool:
        key = self.find_parametric_item("STRING_PARAMETER", name)
        if key:
            ok = self._warn_if_failed(self.lt.DbSet(key, "Value", value, 0, 0), f"Update string parameter {name}")
            self._warn_if_failed(self.lt.DbSet(key, "Description", description, 0, 0), f"Update string parameter description {name}")
            return ok
        command = f"AddStringParameter {self._cmd_quote(name)} {self._cmd_quote(value)} {self._cmd_quote(description)}"
        return self.lt_command(command, f"Add string parameter {name}")

    def remove_numeric_parameter(self, name: str) -> bool:
        ok = False
        for _ in range(20):
            key = self.find_parametric_item("NUMERIC_PARAMETER", name)
            if not key:
                return ok
            command = f"RemoveParameter {self._cmd_quote(name)}"
            self.lt_command(command, f"Remove numeric parameter {name}", warn=False)
            ok = True
            self.refresh_pointer()
            System.Threading.Thread.Sleep(50)
        print(f"Warning: could not remove all existing numeric parameters named {name}")
        return ok

    def clear_numeric_parameters_except(self, keep_names: set[str]) -> None:
        for _ in range(20):
            names = []
            for key in self.list_parametric_items("NUMERIC_PARAMETER"):
                name = self.parametric_item_name(key)
                if name and name not in keep_names and name not in names:
                    names.append(name)
            if not names:
                return
            for name in names:
                self.remove_numeric_parameter(name)
        print("Warning: could not clear all numeric parameters")

    def ensure_expression_group(self, group_name: str, parent_group: str = "Parametric Expressions") -> None:
        if not group_name or self.find_parametric_item("PARAMETRIC_EXPRESSION_GROUP", group_name):
            return
        command = f"AddExpressionGroup {self._cmd_quote(group_name)} {self._cmd_quote(parent_group)}"
        self.lt_command(command, f"Add expression group {group_name}", warn=False)

    def ensure_numeric_parameter_group(self, name: str, group_name: str) -> None:
        if not group_name:
            return
        self.ensure_expression_group(group_name)
        command = f"MoveNumericParameter {self._cmd_quote(name)} {self._cmd_quote(group_name)}"
        self.lt_command(command, f"Move numeric parameter {name}", warn=False)

    def publish_numeric_parameters(self) -> None:
        self.clear_numeric_parameters_except({"sc"})
        for name, value, description, group_name in DEFAULT_NUMERIC_PARAMETERS:
            self.ensure_numeric_parameter(name, value, description)
            self.ensure_numeric_parameter_group(name, group_name)
            self.set_control_variable(name, value)

    def list_real_expression_items(self) -> list[str]:
        keys: list[str] = []
        for key in self.list_parametric_items("EXPRESSION"):
            try:
                keystr_result = self.lt.DbKeyStr(key, 0)
                keystr = str(keystr_result[0] if isinstance(keystr_result, tuple) else keystr_result)
            except Exception:
                continue
            if ".PARAMETRIC_EXPRESSION_GROUP[" in keystr and ".EXPRESSION[" in keystr:
                keys.append(key)
        return keys

    def find_real_expression_item(self, name: str) -> str:
        for key in self.list_real_expression_items():
            if self.parametric_item_name(key) == name:
                return key
        return ""

    def remove_parametric_expression(self, name: str) -> bool:
        ok = False
        for _ in range(20):
            key = self.find_real_expression_item(name)
            if not key:
                return ok
            command = f"RemoveParameter {self._cmd_quote(name)}"
            self.lt_command(command, f"Remove expression {name}", warn=False)
            ok = True
            self.refresh_pointer()
            System.Threading.Thread.Sleep(50)
        print(f"Warning: could not remove all existing expressions named {name}")
        return ok

    def clear_parametric_expressions(self) -> None:
        for _ in range(20):
            names = []
            for key in self.list_real_expression_items():
                name = self.parametric_item_name(key)
                if name and name not in names:
                    names.append(name)
            if not names:
                return
            for name in names:
                self.remove_parametric_expression(name)
        print("Warning: could not clear all parametric expressions")

    def publish_parametric_expressions(self) -> None:
        self.clear_parametric_expressions()

    def set_control_variable(self, name: str, value) -> bool:
        try:
            result = self.lt.SetVar(name, value)
        except Exception:
            return False
        return str(result) == "ltStatusSuccess"

    def pickup_connection(self, key: str) -> str:
        try:
            result = self.lt.DbGet(key, "ConnectionString", 0, 0, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    @staticmethod
    def _normalized_connection(text: str) -> str:
        value = text.strip().strip("{}").lower()
        for prefix in ("lens_manager[1].components[components].", "components[1]."):
            if value.startswith(prefix):
                value = value[len(prefix):]
        return value

    @classmethod
    def _connection_matches(cls, connection: str, data_access: str) -> bool:
        target = cls._normalized_connection(data_access)
        current = cls._normalized_connection(connection)
        if not target or not current:
            return False
        return current == target or current.endswith(target) or target.endswith(current)

    def find_pickup_by_connection(self, data_access: str) -> str:
        for key in self.list_parametric_items("PICKUP"):
            if self._connection_matches(self.pickup_connection(key), data_access):
                return key
        return ""

    def ensure_pickup_group(self, group_name: str) -> None:
        if self.find_parametric_item("PICKUP_GROUP", group_name):
            return
        command = f"AddPickupGroup {self._cmd_quote(group_name)} {self._cmd_quote('Pickups')}"
        self.lt_command(command, f"Add pickup group {group_name}", warn=False)

    def ensure_pickup(
        self,
        name: str,
        data_access: str,
        description: str,
        group_name: str,
        pickup_expression: str | None = None,
    ) -> bool:
        key = self.find_pickup_by_connection(data_access)
        if not key:
            command = f"AddPickup {self._cmd_quote(data_access)}"
            for attempt in range(8):
                if self.lt_command(command, f"Add pickup {name}", warn=attempt == 7):
                    for _ in range(15):
                        key = self.find_pickup_by_connection(data_access)
                        if key:
                            break
                        System.Threading.Thread.Sleep(100)
                    if key:
                        break
                System.Threading.Thread.Sleep(250)
        if not key:
            print(f"Warning: could not locate pickup after creation: {name}")
            return False
        self._warn_if_failed(self.lt.DbSet(key, "Name", name, 0, 0), f"Rename pickup {name}")
        self._warn_if_failed(self.lt.DbSet(key, "Description", description, 0, 0), f"Describe pickup {name}")
        if pickup_expression is not None:
            self._warn_if_failed(
                self.lt.DbSet(key, "Pickup Expression", pickup_expression, 0, 0),
                f"Set pickup expression {name}",
            )
        if group_name:
            actual_name = self.parametric_item_name(key) or name
            command = f"MovePickup {self._cmd_quote(actual_name)} {self._cmd_quote(group_name)}"
            self.lt_command(command, f"Move pickup {actual_name}", warn=False)
        return True

    def parametric_item_key_string(self, key: str) -> str:
        try:
            result = self.lt.DbKeyStr(key, 0)
        except Exception:
            return ""
        if isinstance(result, tuple) and len(result) >= 2 and int(result[1]) == 0:
            return str(result[0])
        return ""

    @staticmethod
    def _group_path_from_key_string(
        key_string: str,
        group_type: str,
        root_names: str | tuple[str, ...],
    ) -> tuple[str, ...]:
        names = re.findall(rf"\.{group_type}\[([^\]]+)\]", key_string, flags=re.IGNORECASE)
        roots = {root_names} if isinstance(root_names, str) else set(root_names)
        return tuple(name for name in names if name and name not in roots)

    def expression_group_path(self, key: str) -> tuple[str, ...]:
        return self._group_path_from_key_string(
            self.parametric_item_key_string(key),
            "PARAMETRIC_EXPRESSION_GROUP",
            ("Parametric Expressions", "Parametric_Expressions"),
        )

    def pickup_group_path(self, key: str) -> tuple[str, ...]:
        return self._group_path_from_key_string(self.parametric_item_key_string(key), "PICKUP_GROUP", "Pickups")

    def ensure_expression_group_path(self, group_path: tuple[str, ...]) -> None:
        parent = "Parametric Expressions"
        for group_name in group_path:
            self.ensure_expression_group(group_name, parent)
            parent = group_name

    def ensure_pickup_group_path(self, group_path: tuple[str, ...]) -> None:
        parent = "Pickups"
        for group_name in group_path:
            if not self.find_parametric_item("PICKUP_GROUP", group_name):
                command = f"AddPickupGroup {self._cmd_quote(group_name)} {self._cmd_quote(parent)}"
                self.lt_command(command, f"Add pickup group {group_name}", warn=False)
            parent = group_name

    def ensure_numeric_parameter_template(self, template: NumericParameterTemplate) -> None:
        self.ensure_expression_group_path(template.group_path)
        self.ensure_numeric_parameter(template.name, template.value, template.description)
        if template.group_path:
            command = f"MoveNumericParameter {self._cmd_quote(template.name)} {self._cmd_quote(template.group_path[-1])}"
            self.lt_command(command, f"Move numeric parameter {template.name}", warn=False)
        self.set_control_variable(template.name, template.value)

    def ensure_expression_template(self, template: ExpressionTemplate) -> None:
        self.ensure_expression_group_path(template.group_path)
        key = self.find_real_expression_item(template.name)
        if not key:
            commands = [
                f"AddExpression {self._cmd_quote(template.name)} {self._cmd_quote(template.expression)}",
                f"AddParameter {self._cmd_quote(template.name)} {self._cmd_quote(template.expression)}",
            ]
            for index, command in enumerate(commands):
                if self.lt_command(command, f"Add expression {template.name}", warn=index == len(commands) - 1):
                    break
            key = self.find_real_expression_item(template.name)
        if key:
            for field in ("Pickup Expression", "Expression"):
                self.lt.DbSet(key, field, template.expression, 0, 0)
            self.lt.DbSet(key, "Description", template.description, 0, 0)
        if template.group_path:
            command = f"MoveParameter {self._cmd_quote(template.name)} {self._cmd_quote(template.group_path[-1])}"
            self.lt_command(command, f"Move expression {template.name}", warn=False)

    def update_numeric_parameter_value(self, name: str, value: float) -> None:
        key = self.find_parametric_item("NUMERIC_PARAMETER", name)
        if key:
            self._check(self.lt.DbSet(key, "Value", float(value), 0, 0), f"Update numeric parameter {name}")
        else:
            template = numeric_template_by_name(name)
            self.ensure_numeric_parameter_template(replace(template, value=float(value)))
        self.set_control_variable(name, value)

    def update_expression_value(self, name: str, expression: str) -> None:
        key = self.find_real_expression_item(name)
        if key:
            updated = False
            for field in ("Pickup Expression", "Expression"):
                try:
                    if self._status_value(self.lt.DbSet(key, field, str(expression), 0, 0)) == 0:
                        updated = True
                except Exception:
                    pass
            if not updated:
                raise RuntimeError(f"Update expression {name} failed")
        else:
            template = expression_template_by_name(name)
            self.ensure_expression_template(replace(template, expression=str(expression)))

    def export_expression_group_templates(self) -> list[tuple[str, ...]]:
        groups: list[tuple[str, ...]] = []
        for key in self.list_parametric_items("PARAMETRIC_EXPRESSION_GROUP"):
            group_path = self.expression_group_path(key)
            if group_path and group_path not in groups:
                groups.append(group_path)
        return groups

    def export_pickup_group_templates(self) -> list[tuple[str, ...]]:
        groups: list[tuple[str, ...]] = []
        for key in self.list_parametric_items("PICKUP_GROUP"):
            group_path = self.pickup_group_path(key)
            if group_path and group_path not in groups:
                groups.append(group_path)
        return groups

    def publish_expression_group_templates(self, group_templates: list[tuple[str, ...]]) -> None:
        for group_path in group_templates:
            self.ensure_expression_group_path(group_path)

    def publish_pickup_group_templates(self, group_templates: list[tuple[str, ...]]) -> None:
        for group_path in group_templates:
            self.ensure_pickup_group_path(group_path)

    @staticmethod
    def inferred_expression_group_path(name: str) -> tuple[str, ...]:
        if name in {"H_CF", "H_POL", "H_OCA", "H_basal", "H_grating"}:
            return ("各层厚度",)
        if name == "R":
            return ("R_柱镜光栅半径",)
        if name == "xtrans":
            return ("xtrans_x向偏移",)
        if name == "THETA":
            return ("旋转角度",)
        if name in {"LCD_X", "LCD_Y", "subpix_x", "subpix_y", "resolution_x", "resolution_y"}:
            return ("LCD规格",)
        return ()

    def export_numeric_parameter_templates(self) -> list[NumericParameterTemplate]:
        templates: list[NumericParameterTemplate] = []
        for key in self.list_parametric_items("NUMERIC_PARAMETER"):
            name = self.parametric_item_name(key)
            if not name:
                continue
            value = self.db_get_value(key, "Value", 0.0)
            try:
                value = float(value)
            except Exception:
                value = 0.0
            group_path = self.expression_group_path(key)
            if not group_path:
                group_path = self.inferred_expression_group_path(name)
            templates.append(
                NumericParameterTemplate(
                    group_path=group_path,
                    name=name,
                    value=value,
                    description=self.db_get_text(key, "Description"),
                )
            )
        return templates

    def export_expression_templates(self) -> list[ExpressionTemplate]:
        templates: list[ExpressionTemplate] = []
        for key in self.list_real_expression_items():
            name = self.parametric_item_name(key)
            if not name:
                continue
            expression = ""
            for field in ("Expression", "Pickup Expression", "Value"):
                expression = self.db_get_text(key, field)
                if expression:
                    break
            group_path = self.expression_group_path(key)
            if not group_path:
                group_path = self.inferred_expression_group_path(name)
            templates.append(
                ExpressionTemplate(
                    group_path=group_path,
                    name=name,
                    expression=expression,
                    description=self.db_get_text(key, "Description"),
                )
            )
        return templates

    @staticmethod
    def inferred_pickup_group_path(name: str, data_access: str = "") -> tuple[str, ...]:
        lower_name = name.lower()
        lower_access = data_access.lower()
        if lower_name.startswith("pickup_h_") or lower_access.endswith(".length"):
            return ("H_厚度",)
        if lower_name.startswith("pickup_z_") or lower_access.endswith(".z"):
            return ("Z_高度定位",)
        if lower_name.startswith("width_") or lower_access.endswith(".width"):
            return ("Width_长",)
        if lower_name.startswith("height_") or lower_access.endswith(".height"):
            return ("Height_宽",)
        return ()

    def export_pickup_templates(self) -> list[PickupTemplate]:
        templates: list[PickupTemplate] = []
        for key in self.list_parametric_items("PICKUP"):
            name = self.parametric_item_name(key)
            data_access = self.pickup_connection(key)
            if not name or not data_access:
                continue
            group_path = self.pickup_group_path(key)
            if not group_path:
                group_path = self.inferred_pickup_group_path(name, data_access)
            templates.append(
                PickupTemplate(
                    group=group_path[-1] if group_path else "Pickups",
                    name=name,
                    data_access=data_access,
                    pickup_expression=self.db_get_text(key, "Pickup Expression"),
                    description=self.db_get_text(key, "Description"),
                    group_path=group_path,
                )
            )
        return templates

    def publish_parameter_templates(
        self,
        numeric_templates: list[NumericParameterTemplate],
        expression_templates: list[ExpressionTemplate],
    ) -> None:
        self.clear_parametric_expressions()
        self.clear_numeric_parameters_except(set())
        for template in numeric_templates:
            self.ensure_numeric_parameter_template(template)
        for template in expression_templates:
            self.ensure_expression_template(template)

    def publish_pickup_templates(self, templates: list[PickupTemplate]) -> None:
        for template in templates:
            self.ensure_pickup_group_path(template.resolved_group_path())
        for template in templates:
            group_path = template.resolved_group_path()
            self.ensure_pickup(
                template.name,
                self.resolve_pickup_data_access(template.data_access),
                template.description,
                group_path[-1] if group_path else template.group,
                pickup_expression=template.pickup_expression,
            )

    @staticmethod
    def group_templates_source(name: str, templates: list[tuple[str, ...]]) -> str:
        if not templates:
            return f"{name}: list[tuple[str, ...]] = []"
        lines = [f"{name}: list[tuple[str, ...]] = ["]
        for group_path in templates:
            lines.append(f"    {group_path!r},")
        lines.append("]")
        return "\n".join(lines)

    @staticmethod
    def numeric_parameter_templates_source(templates: list[NumericParameterTemplate]) -> str:
        if not templates:
            return "DEFAULT_NUMERIC_PARAMETER_TEMPLATES: list[NumericParameterTemplate] = []"
        lines = ["DEFAULT_NUMERIC_PARAMETER_TEMPLATES: list[NumericParameterTemplate] = ["]
        for template in templates:
            lines.extend(
                [
                    "    NumericParameterTemplate(",
                    f"        group_path={template.group_path!r},",
                    f"        name={template.name!r},",
                    f"        value={template.value!r},",
                    f"        description={template.description!r},",
                    "    ),",
                ]
            )
        lines.append("]")
        return "\n".join(lines)

    @staticmethod
    def expression_templates_source(templates: list[ExpressionTemplate]) -> str:
        if not templates:
            return "DEFAULT_EXPRESSION_TEMPLATES: list[ExpressionTemplate] = []"
        lines = ["DEFAULT_EXPRESSION_TEMPLATES: list[ExpressionTemplate] = ["]
        for template in templates:
            lines.extend(
                [
                    "    ExpressionTemplate(",
                    f"        group_path={template.group_path!r},",
                    f"        name={template.name!r},",
                    f"        expression={template.expression!r},",
                    f"        description={template.description!r},",
                    "    ),",
                ]
            )
        lines.append("]")
        return "\n".join(lines)

    @staticmethod
    def pickup_templates_source(templates: list[PickupTemplate]) -> str:
        if not templates:
            return "DEFAULT_PICKUP_TEMPLATES: list[PickupTemplate] = []"
        lines = ["DEFAULT_PICKUP_TEMPLATES: list[PickupTemplate] = ["]
        for template in templates:
            lines.extend(
                [
                    "    PickupTemplate(",
                    f"        group={template.group!r},",
                    f"        name={template.name!r},",
                    f"        data_access={template.data_access!r},",
                    f"        pickup_expression={template.pickup_expression!r},",
                    f"        description={template.description!r},",
                    f"        group_path={template.resolved_group_path()!r},",
                    "    ),",
                ]
            )
        lines.append("]")
        return "\n".join(lines)

    @classmethod
    def write_control_templates_to_source(
        cls,
        expression_group_templates: list[tuple[str, ...]],
        numeric_templates: list[NumericParameterTemplate],
        expression_templates: list[ExpressionTemplate],
        pickup_group_templates: list[tuple[str, ...]],
        pickup_templates: list[PickupTemplate],
        source_path: str | None = None,
    ) -> None:
        path = Path(source_path or templates_module.__file__).resolve()
        source = path.read_text(encoding="utf-8")
        parameter_block = (
            "# BEGIN GENERATED PARAMETER TEMPLATES\n"
            f"{cls.group_templates_source('DEFAULT_EXPRESSION_GROUP_TEMPLATES', expression_group_templates)}\n"
            f"{cls.numeric_parameter_templates_source(numeric_templates)}\n"
            f"{cls.expression_templates_source(expression_templates)}\n"
            "# END GENERATED PARAMETER TEMPLATES"
        )
        pickup_block = (
            "# BEGIN GENERATED PICKUP TEMPLATES\n"
            f"{cls.group_templates_source('DEFAULT_PICKUP_GROUP_TEMPLATES', pickup_group_templates)}\n"
            f"{cls.pickup_templates_source(pickup_templates)}\n"
            "# END GENERATED PICKUP TEMPLATES"
        )

        def replace_marked_block(text: str, begin: str, end: str, replacement: str) -> str:
            begin_index = text.find(begin)
            end_index = text.find(end, begin_index + len(begin))
            if begin_index < 0 or end_index < 0:
                raise RuntimeError(f"Could not find generated template block: {begin}")
            return text[:begin_index] + replacement + text[end_index + len(end):]

        source = replace_marked_block(
            source,
            "# BEGIN GENERATED PARAMETER TEMPLATES",
            "# END GENERATED PARAMETER TEMPLATES",
            parameter_block,
        )
        source = replace_marked_block(
            source,
            "# BEGIN GENERATED PICKUP TEMPLATES",
            "# END GENERATED PICKUP TEMPLATES",
            pickup_block,
        )
        path.write_text(source, encoding="utf-8")

    def sync_control_templates_to_source(self, source_path: str | None = None) -> tuple[int, int, int]:
        expression_group_templates = self.export_expression_group_templates()
        numeric_templates = self.export_numeric_parameter_templates()
        expression_templates = self.export_expression_templates()
        pickup_group_templates = self.export_pickup_group_templates()
        pickup_templates = self.export_pickup_templates()
        self.write_control_templates_to_source(
            expression_group_templates,
            numeric_templates,
            expression_templates,
            pickup_group_templates,
            pickup_templates,
            source_path,
        )
        return len(numeric_templates), len(expression_templates), len(pickup_templates)

    def cube_primitive_key(self, solid_name: str) -> str:
        self.refresh_pointer()
        try:
            primitive_list, status = self.lt.DbList("COMPONENTS[1]", "CUBE_PRIMITIVE", 0)
        except Exception:
            return ""
        if int(status) != 0:
            return ""
        try:
            count_result = self.lt.ListSize(primitive_list, 0)
            count = int(count_result[0] if isinstance(count_result, tuple) else count_result)
        except Exception:
            return ""
        marker = f"SOLID[{solid_name}]."
        for index in range(1, count + 1):
            try:
                item_result = self.lt.ListAtPos(primitive_list, index, 0)
                key = str(item_result[0] if isinstance(item_result, tuple) else item_result)
                keystr_result = self.lt.DbKeyStr(key, 0)
                keystr = str(keystr_result[0] if isinstance(keystr_result, tuple) else keystr_result)
            except Exception:
                continue
            if marker in keystr:
                return keystr
        return ""

    @staticmethod
    def _to_lens_manager_data_access(component_key: str) -> str:
        prefix = "COMPONENTS[1]."
        if component_key.startswith(prefix):
            return "LENS_MANAGER[1].COMPONENTS[Components]." + component_key[len(prefix):]
        return component_key

    def resolve_pickup_data_access(self, data_access: str) -> str:
        def replace_primitive(match: re.Match[str]) -> str:
            solid_name = match.group(1)
            primitive_key = self.cube_primitive_key(solid_name)
            if not primitive_key:
                return match.group(0)
            return self._to_lens_manager_data_access(primitive_key)

        return re.sub(
            r"LENS_MANAGER\[1\]\.COMPONENTS\[Components\]\.SOLID\[([^\]]+)\]\.CUBE_PRIMITIVE\[[^\]]+\]",
            replace_primitive,
            data_access,
        )

    def publish_parameter_controls(
        self,
        layers: list[LayerParams],
        grating: GratingParams,
        numeric_parameter_values: dict[str, float] | None = None,
        expression_parameter_values: dict[str, str] | None = None,
    ) -> None:
        numeric_parameter_values = numeric_parameter_values or {}
        expression_parameter_values = expression_parameter_values or {}
        if DEFAULT_EXPRESSION_GROUP_TEMPLATES:
            self.publish_expression_group_templates(DEFAULT_EXPRESSION_GROUP_TEMPLATES)
        if DEFAULT_NUMERIC_PARAMETER_TEMPLATES or DEFAULT_EXPRESSION_TEMPLATES:
            numeric_templates = [
                replace(template, value=float(numeric_parameter_values[template.name]))
                if template.name in numeric_parameter_values
                else template
                for template in DEFAULT_NUMERIC_PARAMETER_TEMPLATES
            ]
            expression_templates = [
                replace(template, expression=str(expression_parameter_values[template.name]))
                if template.name in expression_parameter_values
                else template
                for template in DEFAULT_EXPRESSION_TEMPLATES
            ]
            self.publish_parameter_templates(numeric_templates, expression_templates)
        else:
            self.publish_parametric_expressions()
            self.publish_numeric_parameters()
            if numeric_parameter_values or expression_parameter_values:
                self.apply_parameter_control_values(numeric_parameter_values, expression_parameter_values)
        string_values: dict[str, str] = {
            "LCD_GRATING_MATERIAL": grating.material,
        }
        texture_key = self.find_named_zone_key(self.current_grating_entity or "LCD_05_Grating", GRATING_TEXTURE_ZONE)
        if texture_key:
            string_values["LCD_GRATING_TEXTURE_ZONE_KEY"] = texture_key

        for index, layer in enumerate(layers, start=1):
            prefix = f"LCD_LAYER_{index:02d}_{layer.key.upper()}"
            string_values[f"{prefix}_MATERIAL"] = layer.material

        for name, value in string_values.items():
            self.ensure_string_parameter(name, str(value), f"Python LCD grating parameter: {name}")
            self.set_control_variable(name, value)

        if DEFAULT_PICKUP_GROUP_TEMPLATES:
            self.publish_pickup_group_templates(DEFAULT_PICKUP_GROUP_TEMPLATES)
        if DEFAULT_PICKUP_TEMPLATES:
            self.publish_pickup_templates(DEFAULT_PICKUP_TEMPLATES)
        else:
            self.publish_thickness_pickups(layers)

    def publish_thickness_pickups(self, layers: list[LayerParams]) -> None:
        group_name = "H_厚度"
        self.ensure_pickup_group(group_name)
        layer_expression_map = {
            "cfclass": "H_CF",
            "upper_pol": "H_POL",
            "oca": "H_OCA",
            "base": "H_basal",
        }
        for layer in layers:
            expression_name = layer_expression_map.get(layer.key)
            if not expression_name:
                continue
            primitive_key = self.cube_primitive_key(layer.entity_name)
            if not primitive_key:
                print(f"Warning: could not find cube primitive for pickup: {layer.entity_name}")
                continue
            self.ensure_pickup(
                f"Pickup_{expression_name}",
                f"{primitive_key}.Length",
                f"{layer.entity_name} thickness pickup controlled by {expression_name}",
                group_name,
                pickup_expression=expression_name,
            )

        grating_primitive = self.cube_primitive_key(self.current_grating_entity or "LCD_05_Grating")
        if not grating_primitive:
            print("Warning: could not find grating cube primitive for thickness pickup")
            return
        self.ensure_pickup(
            "Pickup_H_grating",
            f"{grating_primitive}.Length",
            "LCD_05_Grating thickness pickup controlled by H_grating",
            group_name,
            pickup_expression="H_grating",
        )

    def apply_parameter_control_values(
        self,
        numeric_values: dict[str, float],
        expression_values: dict[str, str],
    ) -> None:
        self.start_lighttools()
        for name, value in numeric_values.items():
            self.update_numeric_parameter_value(name, float(value))
        for name, expression in expression_values.items():
            self.update_expression_value(name, str(expression))
        if numeric_values or expression_values:
            self.repaint()
