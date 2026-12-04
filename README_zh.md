# mcp-database

[![PyPI](https://img.shields.io/pypi/v/mcp-database)](https://pypi.org/project/mcp-database/)
[![CI](https://github.com/jovian-zhibai/mcp-database/actions/workflows/ci.yml/badge.svg)](https://github.com/jovian-zhibai/mcp-database/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![MCP](https://img.shields.io/badge/MCP-compatible-orange)](https://modelcontextprotocol.io)

**多数据库 MCP 服务器 —— 让 Claude、Cursor 等任意 MCP 客户端直接查询、探索和管理你的 SQLite、PostgreSQL、MySQL 数据库。**

[English](README.md) | 中文

## 为什么需要 mcp-database？

| 你的问题 | mcp-database 的解决方案 |
|---------|----------------------|
| 想在 Claude Code 里直接查数据库 | 一个 MCP 服务器，支持多种数据库 |
| 现有的数据库 MCP 要么是 JS 要么是 Go | 纯 Python，基于官方 `mcp` SDK |
| 担心 Claude 误操作数据 | 默认只读模式，写入需要显式开启 |
| 不熟悉数据库结构 | 内置表结构探索、列信息、关键词搜索 |

## mcp-database vs 竞品

| 功能 | mcp-database | @modelcontextprotocol/sqlite | 其他 MCP 数据库服务器 |
|------|:-----------:|:---------------------------:|:--------------------:|
| 多数据库 (SQLite + PG + MySQL) | ✅ | ❌ 仅 SQLite | 视产品而定 |
| 多连接 | ✅ | ❌ | ❌ |
| Schema 对比 | ✅ | ❌ | ❌ |
| ER 图 (Mermaid) | ✅ | ❌ | ❌ |
| 健康检查 | ✅ | ❌ | ❌ |
| 查询计划 | ✅ | ❌ | ❌ |
| 数据脱敏 | ✅ | ❌ | ❌ |
| 查询超时 | ✅ | ❌ | ❌ |
| 默认只读 | ✅ | ✅ | 视产品而定 |
| 纯 Python | ✅ | ❌ (TypeScript) | 视产品而定 |

## 快速开始

```bash
# 安装
pip install mcp-database

# 连接 SQLite 数据库
MCP_DATABASE_URL=sqlite:///path/to/your.db mcp-database
```

### 接入 Claude Code

```bash
# 一行命令接入
claude mcp add mcp-database -- mcp-database

# 指定数据库文件
claude mcp add mcp-database -e MCP_DATABASE_URL=sqlite:///path/to/db.sqlite -- mcp-database
```

### 接入 Claude Desktop

在 `claude_desktop_config.json` 中添加：

```json
{
  "mcpServers": {
    "database": {
      "command": "mcp-database",
      "env": {
        "MCP_DATABASE_URL": "sqlite:///path/to/your.db"
      }
    }
  }
}
```

### 接入 Cursor

在 Cursor 的 MCP 设置（Settings → MCP）中添加：

```json
{
  "mcpServers": {
    "database": {
      "command": "mcp-database",
      "env": {
        "MCP_DATABASE_URL": "sqlite:///path/to/your.db"
      }
    }
  }
}
```

### 接入 Windsurf

添加到 `~/.codeium/windsurf/mcp_config.json`：

```json
{
  "mcpServers": {
    "database": {
      "command": "mcp-database",
      "env": {
        "MCP_DATABASE_URL": "sqlite:///path/to/your.db"
      }
    }
  }
}
```

### 其他支持 MCP 的工具

mcp-database 适用于任何支持 MCP 协议的工具。配置方式一致：指向 `mcp-database` 命令并设置 `MCP_DATABASE_URL`。

## 支持的数据库

| 数据库 | 状态 | 安装方式 |
|--------|------|----------|
| **SQLite** | 内置 | `pip install mcp-database` |
| **PostgreSQL** | 可选 | `pip install 'mcp-database[postgres]'` |
| **MySQL** | 可选 | `pip install 'mcp-database[mysql]'` |
| **MongoDB** | 预览 | `pip install 'mcp-database[mongodb]'` |
| **全部** | 可选 | `pip install 'mcp-database[all]'` |

## 配置方式

### 环境变量

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `MCP_DATABASE_URL` | `sqlite:///:memory:` | 数据库连接地址 |
| `MCP_DATABASE_TYPE` | `sqlite` | 数据库类型：`sqlite`、`postgresql`、`mysql` |
| `MCP_DATABASE_READ_ONLY` | `true` | 是否启用只读模式 |
| `MCP_MAX_ROWS` | `100` | 单次查询最大返回行数 |
| `MCP_QUERY_TIMEOUT` | `30` | 查询超时时间（秒） |
| `MCP_MASK_SENSITIVE` | `false` | 脱敏敏感字段（邮箱、手机号、令牌等） |
| `MCP_DATABASE_CONFIG` | — | 指向多连接 JSON 配置文件的路径 |

### 多数据库连接

要同时连接多个数据库，创建一个 JSON 配置文件：

```json
{
  "connections": {
    "prod": {"url": "postgres://user:pass@host:5432/db", "read_only": true},
    "staging": {"url": "postgres://user:pass@host:5432/staging", "read_only": true},
    "local": {"url": "sqlite:///dev.db", "read_only": false}
  },
  "settings": {
    "max_rows": 100,
    "allow_writes": false
  }
}
```

设置 `MCP_DATABASE_CONFIG` 环境变量指向此文件。所有工具都接受可选的 `connection_name` 参数（默认为 `"default"`）。

### 连接地址格式

```bash
# SQLite
MCP_DATABASE_URL=sqlite:///path/to/db.sqlite
MCP_DATABASE_URL=sqlite:///:memory:

# PostgreSQL
MCP_DATABASE_URL=postgres://user:password@localhost:5432/mydb
MCP_DATABASE_TYPE=postgresql

# MySQL
MCP_DATABASE_URL=mysql://user:password@localhost:3306/mydb
MCP_DATABASE_TYPE=mysql
```

## 可用工具

接入后，你的 AI 助手可以使用以下工具：

| 工具名 | 说明 |
|--------|------|
| `list_databases` | 列出所有已配置的数据库连接 |
| `list_tables` | 列出数据库中的所有表 |
| `get_table_info` | 获取表的详细信息（列名、类型、行数） |
| `get_schema` | 获取完整的数据库建表语句 |
| `query` | 执行只读 SQL 查询（SELECT、SHOW、DESCRIBE） |
| `execute` | 执行写入语句（INSERT、UPDATE、DELETE）—— 需手动开启 |
| `sample_rows` | 获取表中的示例数据 |
| `search_tables` | 按关键词搜索表名和列名 |
| `schema_diff` | 比较两个数据库连接之间的表结构差异 |
| `check_health` | 获取数据库健康指标（表数量、行数、延迟） |
| `generate_er_diagram` | 从数据库结构生成 Mermaid ER 图 |
| `explain_query` | 解释 SELECT 查询的执行计划 |
| `diagnose_connection` | 诊断连接问题并提供排障提示 |

## 使用示例

你可以这样问你的 AI 助手：

- "我的数据库里有哪些表？"
- "看一下 users 表的结构"
- "查询金额最大的 10 笔订单"
- "找一下所有跟 email 相关的字段"
- "看看 products 表里长什么样"
- "比较 staging 和生产环境的表结构"
- "为我的数据库生成 ER 图"
- "我的表有多大？"

## 安全设计

- **默认只读** —— 查询操作不会修改任何数据
- **写入需授权** —— 必须设置 `allow_writes=True` 和 `MCP_DATABASE_READ_ONLY=false`
- **语句检测** —— 写入工具会拒绝 SELECT 语句（应该用 `query`）
- **行数限制** —— 可配置最大返回行数，防止意外拉取全表
- **查询超时** —— 可配置超时（默认 30 秒），防止慢查询阻塞
- **数据脱敏** —— 可通过 `MCP_MASK_SENSITIVE=true` 脱敏邮箱、手机号等敏感字段
- **数据库账号边界** —— MCP 的只读标志属于应用层约束；真正的权限边界应落到数据库账号本身：使用仅持有 SELECT 权限的最小权限账号。PostgreSQL adapter 在该守卫之上还会将会话置于只读模式。
- **托管数据库启用 TLS** —— PostgreSQL 连接支持通过配置中的 `ssl`、`ssl_ca`、`ssl_cert`、`ssl_key` 启用 TLS；对接拒绝明文连接的托管服务商时应开启。
- **库内数据属于不可信输入** —— 脱敏只保护展示出来的列；表内行数据仍可能携带提示注入风格的载荷，自动化流程中应先审阅内容再据此执行操作。

## 排障指南

| 现象 | 优先检查项 |
|---------|-------------|
| `Connection refused` / 主机不可达 | 确认数据库服务正在运行；核对主机名、端口、用户名、密码以及数据库是否存在。先用数据库客户端连通，再启动 MCP 服务器。 |
| `No module named 'psycopg2'`、`pymysql` 或 `pymongo` | 安装对应 extra：`pip install 'mcp-database[postgres]'`、`[mysql]` 或 `[mongodb]`。 |
| 修改 URL 后仍无法连接 | 协议前缀需与数据库类型匹配（`postgres://`、`mysql://`、`mongodb://`）；SQLite 使用绝对文件路径，避免受工作目录影响。 |
| 托管库报 TLS / SSL 错误 | 托管服务商可能拒绝明文连接；在连接配置中设置 `ssl`、`ssl_ca`、`ssl_cert`、`ssl_key`。 |
| 写入语句被拒绝 | 默认只读；写入需 `allow_writes=True` 且 `MCP_DATABASE_READ_ONLY=false`，数据库账号仍应保持最小权限。 |
| 结果集过大或查询缓慢 | 仅在必要时调高 `MCP_MAX_ROWS`；通过 `MCP_QUERY_TIMEOUT` 调整超时，并可用 `explain_query` 查看执行计划。 |

### 测试跳过条件

- PostgreSQL / MySQL / MongoDB adapter 单元测试在缺少对应驱动时跳过；CI 会安装 `dev` extra 中列出的驱动。
- PostgreSQL 与 MySQL 集成测试仅在 `PG_TEST_DSN` / `MYSQL_TEST_DSN` 指向真实数据库时运行；CI 不连接真实数据库。

## 与 Mergewall 集成

将 mcp-database 作为 [Mergewall](https://github.com/jovian-zhibai/Mergewall) 审计数据的存储后端：

```bash
# 1. 创建审计数据库
MCP_DATABASE_URL=sqlite:///mergewall-audit.db mcp-database

# 2. 让 Claude 帮忙："使用 schema 资源创建 mergewall_audit 表"
# 3. 配置 Mergewall 导出审计数据
#    （详见 Mergewall 文档中的数据库导出配置）
```

这样就能用 SQL 查询治理历史，而不仅仅是 JSONL 文件。

## 开发

```bash
# 克隆仓库用于开发
git clone https://github.com/jovian-zhibai/mcp-database.git
cd mcp-database
pip install -e ".[dev]"

# 运行测试
pytest

# 使用 Inspector 调试
mcp dev src/mcp_database/server.py
```

## 许可证

MIT — 详见 [LICENSE](LICENSE)。
