# contrib/ai-balance-m1 —— ④ 与工具组的 M1 提案

> 这个目录**不覆盖任何现有文件**。它是"待评审"的独立包，评审通过后再由对应 owner
> 把里面的文件搬到主干位置（路径已经按主干结构摆好，1:1 对应）。

## 里面是什么

| 路径 | 归属 | 说明 |
|---|---|---|
| `darkforest/ai/simple_ai.py` | ④ | 简版 AI：造兵、扩张、攻城。对外只暴露 `ai_turn()` |
| `darkforest/tools/balance.py` | 工具 | 批量无头对局 + 统计 + CSV |
| `tests/test_balance.py` | 工具 | 平衡工具的自测（3 个用例，跑得很快） |
| `docs/M1-无头可跑.md` | ④ | 说明、调参记录、已知问题 |
| `scaffold/*.py` | **不是提案** | 临时内核，仅用于让上面三样能跑起来，见下 |

## scaffold 是什么

`scaffold/` 里的 6 个文件（worldgen / economy / units / combat / turn / victory）
是 ④ 为了**验收自己的 AI** 临时写的内核，用来跑通 `--headless` 和平衡工具。
它们属于 ②③ 的职责，**不应该合并**——真实实现落地后整文件覆盖即可。

`ai/` 和 `tools/` 只通过 `darkforest.core.api` 调用，不 import scaffold 里的任何模块。

## 怎么评审

1. 先看 `darkforest/ai/simple_ai.py`：行为是否合理、有没有偷看 `Game` 的私有状态；
2. 再看 `darkforest/tools/balance.py`：统计口径对不对（一局一行、种子可复现）；
3. 最后看 `docs/M1-无头可跑.md` 的"调参记录"，那里有四次实测数据，
   能解释为什么现在这套数字是这样；
4. `scaffold/` 只需要确认"没被 ai/tools 依赖"，不必细看。

## 在本地验证（不动主干）

```bash
# 1) 把提案放到主干旁边
cp -r contrib/ai-balance-m1/darkforest/ai/*      darkforest/ai/
cp -r contrib/ai-balance-m1/darkforest/tools/*   darkforest/tools/
cp    contrib/ai-balance-m1/tests/test_balance.py tests/

# 2) 只有 ②③ 还没落地时，才需要临时内核（不要提交）
cp contrib/ai-balance-m1/scaffold/*.py darkforest/core/

# 3) 跑
python -m darkforest --smoke
python -m unittest discover -s tests
python -m darkforest --headless 30 --size small --seed 3
python -m darkforest.tools.balance --games 20 --turns 150 --size medium
```

②③ 的真实实现合进来之后，第 2 步可以删掉，其余命令不变。

## 当前实测数字

```
smoke     19/19
unittest  37 个用例
中型图 8 局：平均 102 回合结束，elimination 4 局 / timeout 4 局，耗时 3.2 秒
```

已知问题写在 `docs/M1-无头可跑.md` 末尾（座位胜率不均、仍有 30~50% 僵局）。
