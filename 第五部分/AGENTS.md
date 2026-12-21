# DarkForest 开发说明（供 Kimi Code 阅读）

## 目录现状

- 仓库根目录的 `darkforest/`：①–⑥的当前主线代码，包含完整界面、AI、联机与打包入口。
- `第五部分/`：同一版本的完整副本；修改根目录后同步这里，并同时检查两边测试。
- `contrib/ai-balance-m1` 分支：④AI与平衡工具提案，基于旧骨架，不要直接覆盖合并到 main。

## 本机环境

- Python：使用仓库根目录的 `.venv`，不要重复创建虚拟环境。
- 解释器：`.venv/Scripts/python.exe`。
- VS Code 已配置测试、调试和 Kimi Code 扩展。

## 常用命令

在仓库根目录运行主仓库检查：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m darkforest --smoke
.\.venv\Scripts\python.exe -m ruff check .
```

运行⑤完整示例界面：

```powershell
cd "第五部分"
..\.venv\Scripts\python.exe -m darkforest --demo
```

## 修改规则

1. 修改前先阅读相关文件和现有测试，不要重写无关模块。
2. `core/` 与 `ai/` 不得依赖 pygame；界面代码只放在 `ui/`。
3. 规则调用优先经过 `darkforest.core.api`，不要随意改变公开函数签名。
4. 随机数使用项目自己的 `core/rng.py`，不要直接 `import random`。
5. 修改存档字段时同步更新序列化、读档兼容和测试。
6. 修改后运行相关测试；涉及规则或界面整合时，同时检查根目录和 `第五部分/`。
7. 不要自动提交、推送或合并分支，除非用户明确要求。
