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
导出 YOLO、VOC XML 和 JSONL。项目状态会原子写入项目目录，重新打开后可恢复。

模型页必须依次通过连接、视觉、结构化 JSON 与 bbox 坐标测试。坐标测试未通过时，
只有明确确认风险后才允许继续，且自动结果必须进入人工审核。

API Key 仅通过系统凭据存储保存。项目数据库、日志、诊断和导出文件不得包含明文密钥。
