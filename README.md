# 析言｜蛋白粉差评解读与回复工作台

帮助客服理解整条差评、保留原文依据、完成必要的人工复核、准备最终回复，并汇总同批评论中的问题。

当前源码快照：2026-11-30；最新产品需求为 [PRD v0.8](PRD-析言.md)。接口兼容标识仍为 v0.2.0。当前为本机测试版，工程测试不代表语义准确率或业务提效已经验收。

## 当前能力

- CSV预览与显式开始分析，批次持久化、失败恢复和导出。
- negative-v1整条理解：问题概述、多问题标签、连续原文依据与对象。
- complaint-triage-v4分流：可直接处理、事实存疑、影响回复的语义或信息缺口；保留实际人工复核记录。
- 人工确认、修改或保留未知，回复编辑及确认；分析依据变化后校验回复有效性。
- 可直接处理评论的一键回复，按规则复用明确模板或调用配置的模型；费用随实际请求产生。
- 最多五类的证据聚合复盘、关联评论及行动留存；复盘数量可以重叠，不代表全店发生率。

旧版四维工作台仍在根路径，新版差评工作台为 `/negative`，两者保留各自数据协议。回复仅保存在工作台，不自动发送电商平台。

## 安装与启动（Windows PowerShell）

需要带Tkinter的Python 3.10或更新版本。

```powershell
git clone https://github.com/David1975d/xiyan.git
cd xiyan
python -m venv backend/.venv
& ./backend/.venv/Scripts/python.exe -m pip install -r backend/requirements-lock.txt
& ./backend/.venv/Scripts/python.exe model-pilot/configure_model.py
& ./backend/.venv/Scripts/python.exe start.py
```

配置兼容接口的服务地址、模型、密钥及接口类型，保存到本机 `model-pilot/config.local.json`。启动后访问 <http://127.0.0.1:8461/negative>；旧版入口为 <http://127.0.0.1:8461/>。后续可双击 `启动析言.cmd`，只运行单进程。

开始分析或生成回复会向所配置的服务发送评论，并可能计费。配置窗口自身不调用模型。

## 输入与保存

CSV的 `main_text` 必填，其他可选字段为 `review_id`、`followup_text`、`source_ref`、`flavor`、`specification`、`platform_rating`。初评和追评放同一行。可参考 [空模板](review-import-template.csv)和 [虚构示例](review-import-example.csv)。

SQLite结果位于 `backend/data/`，浏览器会话关联批次；当前没有账号和跨设备同步系统。仓库不包含真实评论、人工标注表、密钥、数据库、日志、截图、研究底稿和内部迭代记录。

## 测试

公开包中的测试使用模拟模型及虚构输入，不产生模型费用。依赖未公开历史评论样本的一项测试在缺少样本时明确跳过。

```powershell
& ./backend/.venv/Scripts/python.exe -m unittest discover -s backend -p "test_*.py"
& ./backend/.venv/Scripts/python.exe -m unittest discover -s model-pilot -p "test_*.py"
& ./backend/.venv/Scripts/python.exe -m unittest test_start
```

## 版本与反馈

- [2026-10-31蛋白粉评论基线](https://github.com/David1975d/xiyan/tree/f39f50db569e32a2559c001c101a47d8123f73aa)
- 后续开发更新 main；日期基线用于定位当时源码，兼容版本号与PRD版本分别维护。
- [问题与建议](https://github.com/David1975d/xiyan/issues)
