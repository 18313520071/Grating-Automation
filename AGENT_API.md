# AI-Agent API for Grating Automation

This project can be used in two modes:

- Human GUI: `python build_lighttools_model.py`
- Agent API: import `grating_automation.agent_api` or run JSON actions with `python -m grating_automation.agent_cli`

The Agent API returns JSON-serializable dictionaries. Failures are returned as:

```json
{
  "ok": false,
  "action": "action_name",
  "error": {
    "type": "RuntimeError",
    "message": "..."
  }
}
```

## Python API

```python
from grating_automation import GratingAutomationAgent

agent = GratingAutomationAgent()
sessions = agent.list_open_sessions()

result = agent.build_lcd_grating(
    parameters={
        "LCD_X": 110.59,
        "LCD_Y": 62.208,
        "subpix_x": 0.0192,
        "subpix_y": 0.0576,
        "numberofsubpixel": 8,
        "sc": 1.0,
        "THETA": 18.435
    },
    connection={"attach_lt_id": 26116},
    clear_existing=True
)
```

## JSON Runner

Run:

```powershell
py -3.11 -m grating_automation.agent_cli --request request.json --output response.json
```

Or through the existing project entry point:

```powershell
py -3.11 build_lighttools_model.py --agent-request request.json --agent-output response.json
```

Or pass JSON through stdin:

```powershell
Get-Content request.json -Raw | py -3.11 -m grating_automation.agent_cli
```

## Connection Spec

Use one of:

```json
{"connection": {"attach_lt_id": 26116}}
```

```json
{"connection": {"attach_existing": true}}
```

If no connection is provided, the API starts a new LightTools process and does not close other open documents.

## Supported Actions

### list_sessions

```json
{"action": "list_sessions"}
```

### build_lcd_grating

Builds the LCD stack and grating model. It reuses the verified controller path already used by the GUI.

```json
{
  "action": "build_lcd_grating",
  "connection": {"attach_lt_id": 26116},
  "clear_existing": true,
  "parameters": {
    "LCD_X": 110.59,
    "LCD_Y": 62.208,
    "subpix_x": 0.0192,
    "subpix_y": 0.0576,
    "numberofsubpixel": 8,
    "numberofpixel": 8,
    "sc": 1.0,
    "H_CF": 0.5,
    "H_POL": 0.117,
    "H_OCA": 0.025,
    "H_basal": 0.2,
    "H_grating": 0.001,
    "R": 0.37,
    "xtrans": 0.11,
    "THETA": 18.435
  }
}
```

Derived values are computed by the API:

- `lenthofpixel = numberofsubpixel * subpix_x`
- `pitch = lenthofpixel * sc`
- `resolution_x = LCD_X / subpix_x`
- `resolution_y = LCD_Y / subpix_y`

### apply_parameters

Applies only the parameter values provided in the request.

```json
{
  "action": "apply_parameters",
  "connection": {"attach_lt_id": 26116},
  "parameters": {
    "THETA": 18.435,
    "R": 0.37
  },
  "expressions": {
    "pitch": "lenthofpixel*sc"
  }
}
```

### generate_fusion_mesh

Generates a fusion BMP and LightTools MESH txt files without requiring LightTools.

```json
{
  "action": "generate_fusion_mesh",
  "mode": "white_black",
  "output_dir": "generated_stereo_fusion",
  "rgb": false,
  "angle_deg": 18.435,
  "prefix": "agent_test",
  "parameters": {
    "LCD_X": 110.59,
    "LCD_Y": 62.208,
    "subpix_x": 0.0192,
    "subpix_y": 0.0576,
    "numberofpixel": 8
  }
}
```

### generate_mesh_from_image

```json
{
  "action": "generate_mesh_from_image",
  "image_file": "input.bmp",
  "output_dir": "generated_lighttools_grids",
  "rgb": true,
  "prefix": "source_image",
  "parameters": {
    "LCD_X": 110.59,
    "LCD_Y": 62.208,
    "subpix_x": 0.0192,
    "subpix_y": 0.0576
  }
}
```

### create_sources

Creates one Red source or RGB sources. Spatial grid import uses the verified native LightTools `LoadFileName="..."` path recorded from `.ltr`.

```json
{
  "action": "create_sources",
  "connection": {"attach_lt_id": 26116},
  "rgb": true,
  "name_prefix": "",
  "grid_files": {
    "Red": "generated_stereo_fusion/source_Red_MESH.txt",
    "Green": "generated_stereo_fusion/source_Green_MESH.txt",
    "Blue": "generated_stereo_fusion/source_Blue_MESH.txt"
  },
  "parameters": {
    "LCD_X": 110.59,
    "LCD_Y": 62.208
  }
}
```

### apply_source_grids

```json
{
  "action": "apply_source_grids",
  "connection": {"attach_lt_id": 26116},
  "grid_files": {
    "Red": "generated_stereo_fusion/source_Red_MESH.txt"
  }
}
```

### create_ns_rays

```json
{
  "action": "create_ns_rays",
  "connection": {"attach_lt_id": 26116},
  "reserved_y": 0.0,
  "grid_zones": 51,
  "grid_lines": 101,
  "subtended_angle": 30,
  "parameters": {
    "LCD_X": 110.59,
    "LCD_Y": 62.208,
    "subpix_x": 0.0192,
    "subpix_y": 0.0576
  }
}
```

### create_eyebox_receiver

```json
{
  "action": "create_eyebox_receiver",
  "connection": {"attach_lt_id": 26116},
  "coord_system": "eyebox",
  "width": 300,
  "height": 300,
  "thickness": 0.01
}
```

### measure_equivalent_period

```json
{
  "action": "measure_equivalent_period",
  "connection": {"attach_lt_id": 26116},
  "receiver_name": "Eyebox_DummyPlane_Receiver"
}
```

## Interface Rule for Future LightTools Features

If an action requires a native LightTools operation that is not already verified by code, documentation, or `.ltr/.log`, mark it as unverified first. Prefer recording the operation through LightTools recover/log files and then implement the confirmed command path.
