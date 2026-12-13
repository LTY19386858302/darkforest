# 把 ③ 合并到 GitHub（照着做即可）

先说结论：这次一共动了 **15 个文件**（10 个新增、5 个覆盖），而且顺手把 CI 修好了。
你只要选下面 **一种** 情况，复制几条命令就行。

---

## 一、改动清单（用来核对，别漏文件）

**新增（10 个）**

```
darkforest/core/economy.py
darkforest/core/units.py
darkforest/core/build.py
darkforest/core/combat.py
darkforest/core/diplo.py
darkforest/core/darkforest.py
darkforest/core/fog.py
darkforest/core/victory.py
tests/test_rules.py
③-规则层-交付说明.md
```

**覆盖（5 个）**

```
darkforest/core/rules.py            四张表 + 18 个常量
darkforest/core/api.py              26 个占位改成转发
darkforest/__main__.py              smoke 第 5 项 + 提示文案
tests/test_contract.py              占位名单 + 新增 ③ 全量调用测试
.github/workflows/ci.yml            修掉必红的 working-directory
```

除这 15 个之外，其它文件都**没有被修改**（我动过的 ② 文件只是 ruff 自动整理格式，行为不变，147 个用例复跑通过）。

---

## 二、情况 A：队里已经有仓库（最常见）

### 1. 先把仓库拉下来

```powershell
cd D:\
git clone https://github.com/<你的账号>/<仓库名>.git dfteam
cd D:\dfteam
git switch -c feat/rule-layer-engine
```

> 开分支再合并，出问题能一键丢掉，别直接往 main 上推。

### 2. 把成品拷进去

```powershell
$src = "D:\日常软件\darkforest-②-整包"
$dst = "D:\dfteam"

robocopy $src $dst /E /XD __pycache__ .git build .venv /XF *.pyc /NFL /NDL /NJH /NJS
```

`/XD` 排除了缓存和 `.git`，不会破坏你刚 clone 的仓库元数据。

**如果你担心覆盖队友的新改动**（比如他已经往 `api.py` 加过东西），别用整包拷，
改成只拷那 15 个文件——把它们从 `$src` 里逐个复制到 `$dst` 的同名位置即可。

### 3. 看看到底改了什么，再提交

```powershell
git status
git diff --stat
```

确认列表和第一节的 15 个文件对得上，再往下走。

### 4. 提交

```powershell
git add -A
git commit -m "feat(③): 补齐规则与数值层

- 新增 economy/units/build/combat/diplo/darkforest/fog/victory 八个模块
- rules.py 填入 17 科技 / 7 市政 / 7 政策 / 14 建筑 与 18 个数值常量
- api 的 26 个 ③ 占位改为转发，公开签名未变
- 新增 tests/test_rules.py（76 例，全部手算黄金值）
- 修 ci.yml 的 working-directory（原先指向 darkforest/，CI 必红）
- ruff 告警清零

验收：147 用例 OK / --smoke 25-25 / --headless 200 回合无异常"
```

### 5. 推上去，开 PR

```powershell
git push -u origin feat/rule-layer-engine
```

然后在 GitHub 网页上点 **Compare & pull request**，把下面第五节那段话贴进 PR 描述，
自己 review 一眼、CI 绿了再合并。

---

## 三、情况 B：还没有仓库（从零建）

### 1. 网页上先建空仓库

GitHub → New repository → 名字随意（如 `darkforest-python`）→
**不要**勾 "Add a README" / "Add .gitignore" / "Choose a license"（勾了会多一个提交，push 时要先 pull）。

### 2. 本地初始化并推送

```powershell
cd "D:\日常软件\darkforest-②-整包"
git init -b main
git add -A
git commit -m "feat(③): 补齐规则与数值层（首版）"
git remote add origin https://github.com/<你的账号>/<仓库名>.git
git push -u origin main
```

第一次 push 会弹浏览器让 GitHub 授权，点同意即可。

### 3. 确认没把垃圾传上去

```powershell
git ls-files | Select-String "__pycache__|\.pyc|saves/"
```

应该什么都没有输出（`.gitignore` 已经写好了）。

---

## 四、push 之前，自己先跑这三条

```powershell
$env:PYTHONIOENCODING="utf-8"
cd "D:\日常软件\darkforest-②-整包"

python -m ruff check .                      # 必须是 All checks passed
python -m unittest discover -s tests        # 必须是 Ran 147 tests ... OK
python -m darkforest --smoke                # 必须是 25/25 项通过
```

三条都过再 push。如果本机没装 ruff：`pip install ruff`。

---

## 五、发给队友的一段话（直接复制到群里或 PR 描述）

> ③ 规则与数值补完了，代码在 `feat/rule-layer-engine` 分支（或已合并到 main），pull 一下。
>
> 1. **api 的 34 个函数签名一个都没变**，你们照原来的调用方式写就行，不用改代码。
> 2. **④ 注意**：`ai_turn` 里必须替 AI 调一次 `api.process_civ_turn(g, c)`，否则 AI 不产钱。
>    现在 AI 是"冻住"的——实测 50 回合后玩家 642 能源 / 5 项科技，两台 AI 还是 120 能源 / 0 科技。
> 3. **⑤ 可以直接接**：`reach_map`（画可达高亮）、`buildable` + `queue_info`（建造菜单）、
>    `victory_progress`（胜利进度条）、`attitude_of` + `mood_text`（外交面板）。
> 4. **⑥ 照原计划**：`snapshot_for` 仍是占位，签名没变。
> 5. CI 我修好了（原来 `working-directory` 指错目录，一 push 就红），ruff 也清零了，应该能见绿勾。
>    如果红了，先看是不是本地没跑 `ruff check .`。

---

## 六、push 之后看什么

1. 仓库页 **Actions** 里，Python 3.11 和 3.12 两个矩阵都变绿。
2. 红了最常见就两种：
   - `ruff check .` 报错 → 本地 `python -m ruff check --fix .` 再提交一次；
   - 用例挂 → 本地 `python -m unittest discover -s tests -v` 看是哪条。
3. PR 里顺手看一眼 diff：`rules.py` 那 45 条数据是最该被 review 的部分（数值是自设计的，
   队友如果有意见，改那一个文件就行，逻辑不用动）。

---

## 七、几个容易踩的点

- **别把 `saves/` 和 `__pycache__/` 提交**：`.gitignore` 里已经有了，别手动 `git add -f`。
- **中文文件名**（`③-规则层-交付说明.md`）在 Windows 上没问题，但如果队友用 Mac，
  偶尔会出现乱码文件名——真遇到了就改名成 `docs-rule-layer.md` 之类，不影响代码。
- **提交信息里的 ③ 是角色编号**，不是序号，队里约定过的话保持原样就行。
- 我这包**不是 git 仓库**（没有 `.git` 目录），所以它没有任何历史记录；
  一旦你把它推进了 GitHub，历史就从你那一次 commit 开始算。