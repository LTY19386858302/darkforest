# 黑暗森林 · Python 复刻

> **当前进度**：③（规则与数值）**已完成并通过验收** —— 147 个用例、`--smoke` 25/25、ruff 0 告警。
> ① 的骨架、② 的内核（地图生成 / 回合流程 / 存档）也都已落地。
> **④（电脑对手）、⑤（画面）、⑥（联机与打包）从现在这版接手**：看 `docs/04`、`docs/05`、`docs/06`。
> ③ 改了什么、数值怎么定的、和原版有哪 3 处差异 → `③-规则层-交付说明.md`。
> 怎么把改动并进仓库 → `如何合并到-GitHub.md`。
> 六个人分头开工的完整方案在 `docs/`（`00` 到 `06` 七份 Markdown）。

---

## 一分钟跑起来

```bash
# 零依赖自检（不需要 pygame / requests）
python -m darkforest --smoke

# 单测（同样零依赖，用 unittest）
python -m unittest discover -s tests -v

# 无头跑 50 回合：造一张图，一口气推到第 50 回合，看有没有崩
python -m darkforest --headless 50 --size medium

# 世界生成自检：换 200 个种子各造一张图，每张都要合格
python -m darkforest --selfcheck 200 --size medium

# 图形界面（需要先装 pygame-ce）
pip install pygame-ce
python -m darkforest --demo
```

Windows 的控制台默认是 GBK，直接跑可能出现怪字符。想让中文正常显示，先执行：

```powershell
$env:PYTHONIOENCODING = "utf-8"
```

`--smoke` 的输出长这样：

```
darkforest 0.0.1 · smoke
----------------------------------------------------------
  [ok  ] demo 世界已构造  (91 格)
  [ok  ] 格子数符合公式
  ...
----------------------------------------------------------
25/25 项通过
```

---

## 这个骨架包含什么

| 文件 | 作用 | 谁维护 |
|---|---|---|
| `darkforest/core/hex.py` | 六边形坐标、距离、像素互转（**完整实现**） | ② |
| `darkforest/core/state.py` | 9 个 dataclass（**契约，字段已冻结**） | ② |
| `darkforest/core/rules.py` | 地图/行星/恒星/单位四张常量表 + 文明名录 | ②③ |
| `darkforest/core/rng.py` | 可复现的随机数（**不许用 `import random`**） | ② |
| `darkforest/core/events.py` | 事件对象与收集器（**完整实现**） | ① |
| `darkforest/core/worldgen.py` | **②**：`start_game` 造世界、`validate_world` 体检 | ② |
| `darkforest/core/turn.py` | **②**：`next_turn` 一个回合的 11 步流程 | ② |
| `darkforest/core/save.py` | **②**：`to_json` / `from_json`，存档与读档 | ② |
| `darkforest/core/api.py` | 规则层唯一门面（②③ 已实现 31 个，④ 两个 + ⑥ 一个仍占位） | ① |
| `darkforest/core/demo.py` | 手搓迷你世界，给 ⑤ 画图、给 CI 跑 | ① |
| `darkforest/ui/app.py` | pygame 最小客户端：网格 + 相机 | ⑤ |
| `darkforest/ai/` `net/` `server/` `tools/` | 四个空包，占好位置，标明负责人 | ④⑥ |
| `darkforest/__main__.py` | CLI：`--smoke` / `--demo` / `--headless` / `--selfcheck` | ① |
| `tests/` | 8 个测试文件、147 个用例（unittest，零依赖） | 全员 |
| `docs/` | 六个人的完整方案（`00` 到 `06`），代码里的 `docs/04` 之类就是指向这里 | 全员 |
| `build.spec` | PyInstaller 打包配置 | ① |
| `.github/workflows/ci.yml` | CI 流水线 | ① |

---

## 三条架构铁律

1. **`core/` 与 `ai/` 不许 import pygame。**
   规则层必须能在无显示器环境跑（CI、服务端、平衡模拟）。
   检查方式：`grep -r "import pygame" darkforest/core darkforest/ai` 必须为空。

2. **规则层只 `return [GameEvent]`，不碰 UI。**
   不许 `toast()`、不许 `render()`、不许改全局变量。

3. **所有人只从 `darkforest.core.api` import。**
   不许直接 import `economy` / `combat` 这些实现模块，否则 ③ 重写内部时会波及全队。

---

## 第 0 周的活儿：① 的 checklist

半天到一天能全做完。

- [x] 建包、`pyproject.toml`、CLI 入口
- [x] `api.py` 30 个签名占位（带 owner 标记）
- [x] `events.py` 事件总线
- [x] `state.py` 九个 dataclass
- [x] `hex.py`（几何是刚需，先给全）
- [x] `demo.py` 迷你世界
- [x] `ui/app.py` 网格 + 相机 demo
- [x] 4 个测试文件 + `--smoke`
- [x] `build.spec` + CI
- [ ] **评审会**：6 个人逐一确认 `api.py` 的签名
- [ ] 打 tag `v0-contract`
- [ ] 把方案文档里的接口表同步成"已冻结"

### 评审会上要逐条确认的 8 个签名

```python
start_game(size_key, ai_strength, pace, *, seed) -> Game
next_turn(g, *, player_id) -> list[GameEvent]
civ_income(g, c) -> Income
ai_turn(g, c, *, player_id) -> list[GameEvent]
snapshot_for(g, slot) -> dict
power(u) -> float
reach_map(g, u) -> set[Coord]
to_json(g) -> dict
```

> 只要这 8 个没争议，剩下 22 个都是它们的变体，不会卡住并行开发。

**② 落地时动过的三处契约**（都写进了代码注释）：

- `Civ` 加了 `home_gal` 字段 —— 原版把"老家在哪个星系"藏在 `Game` 的私有字典里，
  存档会丢。
- `api.py` 加了 4 个原版有、第 0 周漏了的函数：`spawn_fractures`、`process_fractures`、
  `random_event`、`auto_goto`（都归 ③）。
- `next_turn` 多了一个可选参数 `autosave_dir`：传了才自动存档，测试就不必碰磁盘。

---

## 怎么验证骨架是合格的

四条硬标准，缺一条就说明契约还没冻结：

1. `python -m darkforest --smoke` 退出码 0，且打印 `25/25 项通过`
2. `python -m unittest discover -s tests` 全绿（当前 147 个用例）
3. `grep -rn "import pygame" darkforest/core` 无输出
4. `python -m darkforest --demo` 能弹出窗口，拖拽/滚轮正常（装了 pygame 的前提下）

---

## ② 交付了什么

② 负责"地图 + 回合 + 存档"。三个新文件，加上 `api.py` 里的转发：

| 函数 | 位置 | 干什么 |
|---|---|---|
| `start_game(size_key, ai_strength, pace, *, seed)` | `core/worldgen.py` | 造一张完整的星图：星系、行星、尘埃、文明、初始部队、视野 |
| `validate_world(g)` | `core/worldgen.py` | 体检：天体齐不齐、行星数对不对、有没有可居住星球、单位有没有孤儿 |
| `next_turn(g, *, player_id, autosave_dir)` | `core/turn.py` | 一个回合的 11 步流程（见下） |
| `to_json(g)` / `from_json(d)` | `core/save.py` | 存档 / 读档，纯字典，不含随机数发生器 |

一个回合里发生的事，顺序不能换：

```
 1 清理上一回合的临时状态、裁剪日志
 2 玩家文明结算（③ process_civ_turn）
 3 判负：被灭的文明退场（③ check_elimination）
 4 每个 AI（不是玩家、还活着、或者虽然是人但托管了）跑一轮（④ ai_turn）
 5 远端的真人玩家各结算一次
 6 结算星际打击（⑥ process_strikes）
 7 随机事件（⑦ random_event）
 8 行星、恒星回血 +10（残骸不回）
 9 单位：休整 / 改造曲率 / 补行动力 / 被围的睡着单位被叫醒
10 残骸掉 20 血，掉到 0 就散架
11 自动航行 → 威慑倒计时 → 回合 +1 → 裂缝 → 视野 → 胜负
   → 每 10 回合刷新裂缝 → 每 5 回合自动存档
```

两个关键设计，也是接手的 ③/④ 必须知道的：

- **③/④ 没实现时，回合照样能推。** `next_turn` 里每一步都通过 `api.*` 调用，
  捕获 `NotImplementedError` 后记一笔"这步跳过了"再继续。所以现在跑 `--headless 200`
  不会崩，只是没有经济、没有 AI。哪个钩子被跳过，可以用 `turn.skipped_hooks()` 查。
- **存档是"字典 ↔ dataclass"的显式翻译。** 没有用 `pickle`、没有用 `asdict` 反射，
  每个字段都手写一行。这样加字段时"忘了存"会在测试里立刻暴露，而不是上线后丢档。

三条读档铁律（`tests/test_save.py` 里各有一条用例盯着）：

1. 集合（`explored`、`met`、`researched`）读回来必须是**排好序**的，
   否则"存→读→再存"两次文本不一样。
2. 读档先铺默认值，再用存档里的值覆盖 —— 老存档缺字段也能读。
3. 主人已经不存在的单位要丢掉；主人已亡国的单位标成 `derelict`（残骸）。

**一个已知取舍：存档里只存随机种子，不存随机数发生器的内部状态。**
好处是存档可读（`"seed": 7` 一行），坏处是读档后随机序列会从种子重新开始。
现在 ② 的回合流程还没用随机数，所以"打 60 回合"和"打 30 回合→存档→读档→再打 30 回合"
结果完全一样（`build/manual_save_resume.py` 验过）。等 ③ 的 `random_event` 上线，
如果需要"读档不掉随机序列"，就得改成存 `random.getstate()`（一个 625 个整数的列表，
不好读但精确）。这个决定留到 ③ 时再定。

---

## 各人的下一步

| 角色 | 从哪开始 |
|---|---|
| ② | 已完成：`start_game` / `next_turn` / `to_json` / `from_json` / `validate_world` |
| ③ | ✅ 已完成：26 个函数全落地、四张表填满、147 用例全绿。细节见 `③-规则层-交付说明.md` |
| ④ | **从这里接手**：先写 `tools/balance.py`（能无头跑一局），再写 `ai/economy_ai.ai_turn`。切记：`ai_turn` 里要替 AI 调一次 `api.process_civ_turn(g, c)`，否则 AI 不产钱（现状就是冻住的：50 回合后玩家 642 能源，AI 还是 120） |
| ⑤ | 把 `ui/app.py` 拆成 `camera.py` + `render_world.py`，加静态层缓存；数据侧直接接 `reach_map` / `buildable` / `queue_info` / `victory_progress` / `attitude_of` |
| ⑥ | 先做 `server/relay.py`（不依赖别人），再做客户端；`snapshot_for` 仍是占位、签名没变；曲率航行胜利依赖你写 `g.arks_launched` |

---

## ③ 交付了什么（接手 ④⑤⑥ 必读）

一句话：**公网接口一个没变**，只是原来 `raise _todo("③")` 的 26 个函数现在真的算得出数了。

| 新增模块 | 干什么 |
|---|---|
| `core/economy.py` | 产出、维护费、科技/市政推进（`process_civ_turn` 是回合里最忙的那一步） |
| `core/units.py` | 移动、可达范围 `reach_map`、殖民、自动航行 |
| `core/build.py` | 建造下单、回合数修正、完工 |
| `core/combat.py` | 战力、对拼、攻城、占领 |
| `core/diplo.py` | 宣战、议和、停火倒计时、态度值 |
| `core/darkforest.py` | 广播、光粒、二向箔、碎片、随机事件 |
| `core/fog.py` | 视野 `visible` / `explored` / `met` |
| `core/victory.py` | 灭亡判定与四种结局 |

四张表（17 科技 / 7 市政 / 7 政策 / 14 建筑）和 18 个数值常量全部集中在 `core/rules.py` 末尾。

**④ 会踩的坑，先记住三条：**

1. AI 现在**完全不动**。`ai_turn` 是占位，`next_turn` 里那一步被捕获跳过了。
   所以 `--headless` 永远打印"有 1 个 ④/⑥ 的步骤被跳过（第 4 步 ai_turn）"。
2. 一旦实现 `ai_turn`，**必须**在里面替这个文明调 `api.process_civ_turn(g, c)`，
   否则 AI 没有产出、不推科技、不涨人口，永远停在开局水平。
3. 存档里没有 RNG 状态，只有 seed。④ 如果用随机数，读档后 AI 的随机序列会从头来。

**⑤ 能直接用的查询口**：`reach_map`（可达高亮）、`buildable` + `queue_info`（建造菜单）、
`build_turns`（按钮上显示"还要几回合"）、`victory_progress`（进度条）、
`attitude_of` + `mood_text`（外交面板一句话）、`tile_label`（格子标题）。

**⑥ 要自己补的**：`snapshot_for`（仍是占位，签名没变）、`g.arks_launched`
（曲率航行胜利读它，现在恒为 0，所以那条胜利路暂时不可达）。

> 和原版的 3 处已知差异（执剑人"天线都用过"未实现、曲率胜利依赖 ⑥、45 条数值是自设计）
> 都写在 `③-规则层-交付说明.md` 里，改之前先看那一节。

---

## 打包

```bash
pip install -e ".[dev]"
pyinstaller build.spec
# 产物：dist/darkforest/darkforest.exe
```

注意：`build.spec` 里的 `datas` 必须包含字体和图标，否则 exe 里找不到资源。
