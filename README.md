# Grating Automation — LCD 柱镜光栅自动化设计工具

基于 LightTools 的 LCD 柱镜光栅自动化设计工具，提供 AI Agent API 和 MCP Server。
遵循 `ai_single_layer_grating_optimization_workflow.md` 定义的评价体系和优化流程。

---

## 环境要求

| 组件 | 要求 |
|------|------|
| **LightTools** | 9.0+（含 LTCOM64.dll 和 LTJumpStartNET.dll） |
| **Python** | 3.10+ |
| **操作系统** | Windows（LightTools 仅支持 Windows） |

---

## 安装

### 1. 安装 Python 依赖

```bash
cd path/to/Grating Automation
pip install -r requirements.txt
```

### 2. 验证安装

```bash
python -c "from grating_automation import ModelingAgent; print('OK')"
```

### 3. 配置 MCP（可选）

在项目的 `.mcp.json` 中配置 MCP Server 路径（已内置，通常无需修改）：

```json
{
  "mcpServers": {
    "grating-automation": {
      "command": "python",
      "args": ["-m", "grating_automation.mcp_server"],
      "env": {"PYTHONIOENCODING": "utf-8"}
    }
  }
}
```

Claude Code 会自动读取此配置。

---

## 使用方式

### 方式 A：通过 Claude Code / MCP（推荐）

配置好 `.mcp.json` 后，直接在 Claude Code 中对 AI 说：

```
帮我建一个 pitch=0.128, R=0.066 的光栅模型
对这个模型跑一次周期测量，目标 260mm
扫一下 R=[0.06, 0.07, 0.08, 0.09, 0.10]，目标 260mm
在 R=0.066 附近细扫
验证 best.lts 复验结果
```

Claude 会自动调用对应的 MCP tool。

### 方式 B：Python SDK

```python
from grating_automation.agents import EvaluationAgent, OrchestratorAgent

# 纯计算（不需要 LightTools）
metrics = EvaluationAgent.compute_score(
    centroid01=250.5, peak01=239.5,
    rms_avg=33.389, target_period=260.0,
)
print(metrics["score"])  # 40.6

# 端到端工作流（需要 LightTools）
orch = OrchestratorAgent()
report = orch.run_action("build_and_measure",
    layers=[...], grating={...},
    target_period=260.0,
)
```

### 方式 C：JSON 接口

```bash
echo '{"action": "compute_score", "centroid01": 250.5, "rms_avg": 33.4, "target_period": 260}' | \
  python -m grating_automation.agent_cli
```

---

## MCP Tools 一览（共 17 个）

| 阶段 | 工具 | 说明 |
|------|------|------|
| 建模 | `build_model` | 构建 LCD 层叠+柱镜纹理 |
| 验证 | `probe_model` | 全模型探针检查 |
| 仿真 | `simulate` | 创建光线网格+接收器+追迹 |
| 仿真 | `create_sources` | 创建 RGB/单色光源 |
| 评价 | `measure_period` | 测量分光周期+全部指标 |
| 评价 | `compute_score` | 评分计算（离线可用） |
| 评价 | `detect_view_regions` | 检测视点区域 |
| 评价 | `read_mesh_profile` | 读取照明网格轮廓 |
| 优化 | `coarse_scan` | 粗扫（遍历参数→自动建模仿真评价） |
| 优化 | `fine_scan` | 细扫（最优区域精确定位） |
| 优化 | `suggest_candidates` | 生成扫描候选参数 |
| 优化 | `rank_and_filter` | 排名+过滤假周期 |
| 复验 | `verify_model` | 独立复验已保存模型 |
| 复验 | `validate_integrity` | 验证测量结果可靠性 |
| 复验 | `batch_verify` | 批量复验 |
| 编排 | `build_and_measure` | 端到端一键跑完 |
| 工具 | `list_sessions` | 列出所有 LightTools 会话 |

---

## 项目结构

```
Grating Automation/
  .mcp.json                           # MCP 服务配置
  pyproject.toml                      # Python 包配置
  requirements.txt                    # Python 依赖
  grating_automation/
    __init__.py                       # 包入口
    controller.py                     # LightTools 主控器
    geometry_mixins.py                # 几何建模
    optical_mixins.py                 # 光学属性
    source_mixins.py                  # 光源管理
    simulation_mixins.py              # 仿真追迹
    parametric_mixins.py              # 参数控制
    defaults.py                       # 默认参数
    templates.py                      # 模板数据
    models.py                         # 数据模型
    interop.py                        # LightTools COM 绑定
    agent_api.py                      # 旧 JSON API（兼容）
    mcp_server.py                     # MCP Server（17 tools）
    agents/                           # Agent 子包
      __init__.py
      base_agent.py                   # 基类
      modeling_agent.py               # 建模 Agent
      validation_agent.py             # 验证 Agent
      simulation_agent.py             # 仿真 Agent
      evaluation_agent.py             # 评价 Agent
      optimization_agent.py           # 优化 Agent
      verification_agent.py           # 复验 Agent
      orchestrator_agent.py           # 编排 Agent
```

---

## 给其他人的配置步骤

```bash
# 1. 安装 Python 依赖
pip install -r requirements.txt

# 2. 确认 LightTools 路径（默认 C:\Program Files\...\lt.exe）
#    如果路径不同，在代码中修改 DEFAULT_LT_EXE

# 3. 测试连接
python -c "
from grating_automation.agents import OrchestratorAgent
o = OrchestratorAgent()
print(o.list_sessions())
"

# 4. 配置 Claude Code MCP
claude mcp add grating-automation -- python -m grating_automation.mcp_server
```
