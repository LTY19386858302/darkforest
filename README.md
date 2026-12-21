# 黑暗森林 · Python 复刻版

「三体纪元·黑暗森林」的可玩 Python 版本。六边形星图、回合经济、科技市政、外交战争、电脑对手、存档、多人联机和 Windows 打包已经接通。

## 运行启动器与游戏

Windows 打包产物 `dist/darkforest/darkforest.exe` 会先打开游戏启动器。源码环境也可以运行：

```powershell
# 启动器：首次点击“下载游戏”，安装后按钮变为“进入游戏”
.\.venv\Scripts\python.exe launcher.py

# 或从模块入口打开启动器
.\.venv\Scripts\python.exe -m darkforest --launcher
```

当前使用本地安装模式，安装记录位于 `%LOCALAPPDATA%/DarkForest/launcher/install.json`。`darkforest/launcher.py` 中保留了可配置的 GitHub 仓库、分支、压缩包下载与解压接口；配置 `GameInstaller(repository="所有者/仓库", ref="分支")` 后即可切换到 GitHub 下载模式。

玩家第一次进入正式游戏时会自动进入独立的新手教程关卡，学习选择殖民船、移动、殖民与结束回合。完成或跳过教程后，记录写入 `%LOCALAPPDATA%/DarkForest/profile.json`，之后直接进入正式游戏。需要重玩时执行：

```powershell
.\.venv\Scripts\python.exe -m darkforest --tutorial
```

## 直接运行游戏

需要 Python 3.11 或更高版本。仓库自带虚拟环境时可直接使用：

```powershell
# 完整随机星图
.\.venv\Scripts\python.exe -m darkforest

# 91 格演示星图
.\.venv\Scripts\python.exe -m darkforest --demo

# 指定地图、难度、进程和种子
.\.venv\Scripts\python.exe -m darkforest --size small --difficulty hard --pace faster --seed 7
```

在新环境安装：

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m darkforest
```

中文终端出现乱码时：

```powershell
$env:PYTHONIOENCODING = "utf-8"
```

## 游戏操作

| 操作 | 效果 |
|---|---|
| 左键 | 选择格子或飞船；同格多艘飞船会轮流选中 |
| 按住左键拖动 | 平移星图 |
| 滚轮 / `+` / `-` | 以鼠标为中心缩放 |
| `M` / `A` / `C` / `F` | 移动 / 攻击 / 殖民 / 驻守 |
| `T` | 科技树；窗口内可切换市政与政策 |
| `D` | 外交、宣战、议和与赠礼 |
| `L` | 保存、读取、改名、删除、导入和导出 |
| `J` | 展开或收起事件日志 |
| `H` | 镜头回到母星 |
| `Enter` | 结束回合；联机时表示已准备 |
| `Esc` / 右键 | 取消操作、关闭窗口或打开菜单 |
| `F1` | 操作说明 |

单位面板还提供方舟启航、光粒和二向箔操作。方舟抵达星图边缘后可完成曲率航行胜利；光粒需要抵达敌方恒星，二向箔需要在敌方地块展开。

手动存档位于 `saves/manual`，自动存档位于 `saves/auto`，每 5 回合生成。联机重连信息位于 `saves/network.json`。字体随包携带，授权见 `darkforest/assets/fonts/OFL.txt`。

## 电脑对手与平衡模拟

AI 会通过同一套公开规则研究科技、选择市政政策、建造、殖民、移动、交战、使用特殊武器和外交，不直接修改资源或生命。五档难度使用不同的能源倍率、侵略性与偷袭概率；所有随机决策使用游戏种子。

```powershell
# 不开窗口跑 50 回合
.\.venv\Scripts\python.exe -m darkforest --headless 50 --size small --difficulty normal

# 检查 200 个种子的世界生成
.\.venv\Scripts\python.exe -m darkforest --selfcheck 200 --size small

# 自动对战并统计胜率
.\.venv\Scripts\python.exe -m darkforest.tools.balance --games 10 --difficulty normal --turns 200
```

## 双人及多人联机

房主先启动零依赖中继服务器：

```powershell
.\.venv\Scripts\python.exe -m darkforest --server --host 0.0.0.0 --port 8787
```

也可使用 `python -m darkforest.server.relay`。同一局域网的其他玩家使用房主的局域网地址，例如 `http://192.168.1.5:8787`。

所有玩家在游戏菜单或顶栏进入“联机大厅”：

1. 房主测试连接并创建房间，把四位房号告诉其他玩家。
2. 客人输入房号加入；房主点击“开始游戏”。
3. 客人下达指令后等待房主快照；双方按 `Enter` 准备后进入下一回合。
4. 断线后使用“重连”，客人会请求最新快照。迟到加入者以观察者身份观看。
5. 真人座位离线后由 AI 代管，重连后恢复控制。

房主是唯一结算方。快照按座位裁剪视野与私有数据，远端指令经过白名单和归属校验。服务器房间保存在内存中，重启后需要重新建房。

## 测试与代码检查

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m darkforest --smoke
.\.venv\Scripts\python.exe -m ruff check .
```

`第五部分/` 保留同一版本的完整副本，进入该目录后也可运行相同命令。核心、AI 和联机不依赖 pygame；未安装 pygame 时界面测试会跳过，其余测试仍可运行。

## 打包 Windows exe

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m PyInstaller build.spec
```

产物为 `dist/darkforest/darkforest.exe`，整个 `dist/darkforest/` 目录一起分发。字体会打入包内。无控制台版本的运行日志写入 `%LOCALAPPDATA%/DarkForest/logs/darkforest.log`。

## 目录结构

| 路径 | 内容 |
|---|---|
| `darkforest/core/` | 状态、地图、回合、经济、建造、战斗、外交、视野、胜负与存档 |
| `darkforest/core/api.py` | UI、AI 和联机共用的公开规则门面 |
| `darkforest/ai/` | 打分制电脑对手与掉线代管 |
| `darkforest/ui/` | 启动器、新手引导、星图、相机、单位图标、面板、存档和联机大厅 |
| `darkforest/launcher.py` | 本地安装状态与 GitHub 源码下载接口 |
| `darkforest/core/tutorial.py` | 新手教程关卡与步骤状态机 |
| `darkforest/net/` | 座位快照、指令校验、HTTP 客户端与游戏会话 |
| `darkforest/server/relay.py` | 九个接口的长轮询中继服务器 |
| `darkforest/tools/balance.py` | 批量无头对战 |
| `tests/` | 规则、AI、界面、存档、HTTP 与双人会话测试 |
| `build.spec` / `launcher.py` | PyInstaller 配置与启动入口 |

存档使用可读 JSON。为保持格式简单，存档记录随机种子而不记录随机数发生器内部状态；读档后随机序列从该种子重新开始。
