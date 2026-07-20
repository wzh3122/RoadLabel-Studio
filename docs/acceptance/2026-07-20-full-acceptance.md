# RoadLabel Studio 全功能验收记录（2026-07-20）

## 结论

- 10 个核心页面均可实例化并共享同一份可恢复项目状态。
- 项目创建、图片导入、模型配置与四项诊断、策略生成、自动标注、人工编辑、审核、质量分析、三格式导出已联通。
- 自动化回归全部通过；唯一跳过项是“未安装 Qt 时应给出清晰错误”的反向环境测试，当前环境已安装 Qt，因此不适用。
- 真实第三方模型调用仍需用户提供 API Base URL、API Key 与 Model Name；本次未持有用户凭据，远端服务质量和计费行为不在本地验收结论内。

## 修复记录

### RL-ACC-001

- 问题描述：除模型页外，主窗口页面均为占位页。
- 影响模块：完整用户流程、页面联通。
- 原因：桌面壳未接入已有领域服务与导出器。
- 修改文件：`src/roadlabel/workflow.py`、`src/roadlabel/ui/workflow_pages.py`、`src/roadlabel/ui/main_window.py`。
- 修复方案：增加共享持久化工作流，接入项目、图片、策略、自动标注、编辑、审核、质量与导出页面。
- 测试结果：主窗口离屏烟雾测试加载 10/10 页面；端到端测试通过。

### RL-ACC-002

- 问题描述：模型诊断显示“适配器尚未连接”。
- 影响模块：模型配置、能力测试、自动标注。
- 原因：主入口使用占位 CapabilityTester。
- 修改文件：`src/roadlabel/ui/model_center/desktop_service.py`、`src/roadlabel/main.py`。
- 修复方案：接入统一 OpenAI-compatible 客户端、模型列表、连接/视觉/JSON/bbox 测试、安全密钥存储及自动标注。
- 测试结果：模型中心 UI 测试、请求边界测试和主窗口烟雾测试通过。

### RL-ACC-003

- 问题描述：默认道路类别缺少“护栏”。
- 影响模块：策略、检测类别、导出类别映射。
- 原因：默认常量仅定义五类。
- 修改文件：`src/roadlabel/domain/dto.py`。
- 修复方案：新增 `guardrail`，固定为 class_id 5。
- 测试结果：六类完整性、唯一性、默认启用测试通过。

### RL-ACC-004

- 问题描述：UI 测试被静默跳过，运行环境缺少 PySide6、pytest-qt 和 keyring。
- 影响模块：桌面回归、安全凭据适配器。
- 原因：测试依赖未完整声明/安装。
- 修改文件：`pyproject.toml`。
- 修复方案：声明 pytest-qt，安装项目声明的 Qt 与 keyring 组件，启用离屏 UI 回归。
- 测试结果：Qt UI 用例通过；Windows 主窗口可启动。

### RL-ACC-005

- 问题描述：桌面闭环缺少持久化撤销/重做和可核验审核历史。
- 影响模块：标注编辑器、审核中心。
- 原因：图形画布与项目状态未联通。
- 修改文件：`src/roadlabel/workflow.py`、`src/roadlabel/ui/workflow_pages.py`。
- 修复方案：所有创建、编辑、删除、确认写入历史；撤销/重做按图片恢复前后快照。
- 测试结果：创建 → 编辑 → 撤销 → 重做 → 确认 → 重启恢复测试通过。

### RL-ACC-006

- 问题描述：火山方舟模型配置有效，但四项能力检测在成功响应后失败。
- 影响模块：模型连接检测、视觉/JSON/bbox 检测、后续自动标注。
- 原因：方舟响应的 `usage` 包含嵌套 token 明细，客户端契约误限定为 `dict[str, int]`，Pydantic 在解析成功响应时抛出 ValidationError。
- 修改文件：`src/roadlabel/model_api/models.py`、`src/roadlabel/domain/dto.py`、`src/roadlabel/dto.py`。
- 修复方案：允许 OpenAI-compatible 提供商返回嵌套 usage 结构，并增加方舟形式的回归样例。
- 测试结果：实际配置下连接、视觉、结构化输出与坐标四项均通过；坐标 IoU 0.976；全量回归通过。

## 验证证据

- 全量回归：`python -m pytest -q -ra`，全部适用测试通过。
- 桌面烟雾：10/10 页面离屏加载并正常关闭。
- 端到端：WEBP 导入 → 模型候选框 → 人工修改 → 审核确认 → YOLO/VOC/JSONL 导出，通过。
- 导出结构：`images/train`、`labels/train`、`data.yaml`、`Annotations/train`、`metadata/*.jsonl` 均验证。
- 规模：1000 张图片状态保存与恢复；6000×4000 图片在模型请求前压缩至 1536×1024。
- 安全：配置文件不写入 API Key；硬编码密钥模式扫描无命中；诊断输出脱敏测试通过。
- 异常：损坏图片、API/网络/JSON、bbox 越界、导出与数据库异常均有自动化覆盖；界面错误包含位置、原因、修复建议。
