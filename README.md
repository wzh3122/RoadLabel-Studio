# RoadLabel Studio

RoadLabel Studio 是面向道路研究场景的 Windows 本地图像标注工具。第一版仅连接用户配置的一个 OpenAI-compatible 视觉模型 API，不包含本地模型或训练能力。

## 安装与运行

```powershell
python -m pip install -e ".[test]"
python -m roadlabel.main
pytest
```

主流程全部在桌面端完成：创建/打开项目、导入 JPG/PNG/WEBP、配置并测试
OpenAI-compatible 视觉模型、生成策略、自动标注、编辑与审核、质量分析，最后
导出 YOLO、VOC XML、JSONL、预览图和 ZIP 数据集。项目状态会原子写入项目目录，重新打开后可恢复。

V2 增加了多条件图片筛选、批量重新标注且保护人工框、策略 JSON 导入导出与回滚、
高风险审核队列、切片请求估算与坐标映射、质量指标扩展、固定随机种子的
train/val/test 划分和导出检查报告。

质量分析页提供可处理的问题队列，会列出待审核、空标注、缺失文件、模型风险、
低置信度、高重叠重复框、未知类别、禁用类别、无效 bbox 和缺失等级等问题，并可导出
`qa_report.json` 与 `qa_issues.csv`。

模型页必须依次通过连接、视觉、结构化 JSON 与 bbox 坐标测试。坐标测试未通过时，
只有明确确认风险后才允许继续，且自动结果必须进入人工审核。

API Key 仅通过系统凭据存储保存。项目数据库、日志、诊断和导出文件不得包含明文密钥。
