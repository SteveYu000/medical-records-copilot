# 数据集模拟测试数据库

从项目根目录构建独立 SQLite 库（需要项目 `.venv` 依赖）：

```powershell
.venv/Scripts/python.exe scripts/build_dataset_db.py 'C:\Users\Steve\Documents\Tencent Files\2507189255\FileRecv\processed_data.zip'
```

默认输出 `work/processed-data/simulation.db`。可通过 `--output 路径` 指定新库，已有文件会拒绝覆盖。构建采用项目 Alembic 迁移，不修改现有开发库或 `.env`。数据库与数据集内容存放在被 Git 忽略的 `work/`，请勿随源码分发。

本次数据集实际包含 189 个场景：clean 84、current 84、history 21；dev 97、test 92。数据包 README 中的“20 条历史变体”与实际文件不符，以 JSONL 为准。21 条历史冲突是合成场景，标签来自缺陷注入，不能视为临床裁决。

应用表包含患者、住院、授权、查房、病历版本、临床事实与事实快照。每个场景独立建患者，避免基准病例与变体互相覆盖；同一场景的历史住院仍关联同一患者。所有当前场景设为在院，以便患者列表可见。姓名和住院号为合成值，性别设未知，出生日期留空。原始日期和身份哈希完整保存在数据集表中。

源章节按项目入院模板归并为主诉、病史、查体、评估、计划，保留所有原文；这是一份用于测试的综合病历草稿，并非真实入院记录。历史场景创建已确认病历供项目历史检索使用，当前草稿保持未确认。未自动运行模型或生成审查结果。

附加表：

| 表 | 内容 |
| --- | --- |
| `dataset_cases` | 场景分组、dev/test、缺陷类型、病种、业务记录 ID、完整 `payload_json` 与 `gold_json` |
| `dataset_files` | 原始 JSONL、README、manifest、划分文件的字节内容及 SHA-256 |
| `dataset_metadata` | 本次构建统计和源压缩包 SHA-256 |

查询场景与病历对应关系：

```sql
SELECT case_id, scenario_group, split, variant, encounter_id, document_id
FROM dataset_cases ORDER BY split, scenario_group, case_id;

SELECT case_id, json_extract(gold_json, '$.expected_findings')
FROM dataset_cases WHERE scenario_group = 'history';
```

在新的 PowerShell 终端中启动使用此库的后端（前端仍可通过项目原有方式启动）：

```powershell
$env:DATABASE_URL = 'sqlite:///' + (Resolve-Path 'work/processed-data/simulation.db').Path.Replace('\', '/')
$env:APP_ENV = 'development'
$env:TEXT_MODEL_PROVIDER = 'disabled'
$env:ASR_PROVIDER = 'demo'
$env:DOCUMENT_NORMALIZATION_WEB_ENABLED = 'false'
$env:REASONABLENESS_WEB_ENABLE = 'false'
$env:REASONABLENESS_WEB_SUPPLEMENT = 'false'
$env:PDF_RETRIEVAL_URL = ''
$env:STORAGE_ROOT = '../work/processed-data/audio'
$env:COMPLETION_CORPUS_ENABLED = 'false'
Set-Location backend
../.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

启动前需释放已有后端占用的 8000 端口。测试账号 `doctor`，密码 `demo-change-me`。本终端环境变量仅对当前终端及子进程生效。数据导入不调用外部服务；以上启动配置禁用远程文本模型、语音和联网核对。`seed-demo` 检测到 `dataset_cases` 表时会跳过默认演示病例，避免正常开发启动时混入额外病例。

本地已将此库替换为 `backend/data/dev.db`，原库备份为 `work/database-backups/dev-before-dataset-20261028-001530.db`。项目正常启动入口仍为 `scripts/start-dev.ps1`，使用原有 `.env` 配置；若需禁用外部服务，使用上面的环境变量配置。

验证构建器：

```powershell
.venv/Scripts/python.exe -m unittest discover -s scripts/tests -p test_dataset_db.py
```
