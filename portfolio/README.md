# 析言作品集与本地复现

析言帮助电商运营和客服把评论整理为可直接处理或待复核的事项，保留原文、回复和复盘依据。公开作品集回放经授权公开的四个真实评论批次。本地无密钥后端另用合成样本。

## 静态演示

从仓库根目录运行：

```text
python portfolio/build.py
python -m http.server 8460 --bind 127.0.0.1 --directory portfolio-dist
```

打开 http://127.0.0.1:8460/ 。点击「导入批次」，选择康比特、赛霸、ON 或 FoYes，点「开始分析」恢复该批 50 条已有分析，再点「一键回复」载入已有回复。可以分页、搜索、查看详情、复盘和导出。刷新会清除本页导入进度。演示不接收外部文件，不调用模型。

Cloudflare Pages 连接本仓库，生产分支选 `codex/portfolio-release`，框架预设选 None，根目录为仓库根目录，构建命令 `python portfolio/build.py`，输出目录 `portfolio-dist`。启用生产分支自动部署。更新这条分支后，Pages 会重建公开资源。

## 本地后端

使用 Python 3.13（本地验证版本为 3.13.14）。在仓库根目录创建虚拟环境，激活后运行：

```text
python -m venv .venv
```

Windows PowerShell 用 `& .\.venv\Scripts\Activate.ps1`，macOS/Linux 用 `source .venv/bin/activate`。然后运行：

```text
python -m pip install -r backend/requirements-lock.txt
python backend/demo.py
```

打开 http://127.0.0.1:8462/negative ，导入 `portfolio/samples.csv`，填写虚构商品名和“演示平台”，确认导入后点“开始分析”。预置分析经过正常任务队列、结果校验和 SQLite 保存流程。切换到“待复核”打开一条评价，确认复核和回复，再查看“批次复盘”并导出 CSV。重启后用同一浏览器查看历史批次。演示数据保存于 `backend/data/portfolio-demo/`。

## 自带 Key，本地真实分析

复制 `model-pilot/config.example.json` 到 `model-pilot/config.local.json`，按所用服务商填写接口地址、协议、模型和 Key。启动：

```text
python -m uvicorn app:app --app-dir backend --host 127.0.0.1 --port 8771 --workers 1
```

打开 http://127.0.0.1:8771/negative 。开始分析、重试未完成任务、生成回复可能产生模型费用。测试前请先确认所用账户有额度，并使用合成或经授权的评论。配置文件、数据库和日志应保留在本地，发布的数据只包含获准公开的工作台展示字段。
