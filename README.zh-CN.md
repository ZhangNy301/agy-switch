# agy-switch

**[Antigravity CLI](https://github.com/google/antigravity)（`agy`）的多账号管理器** —— 一键切换 Google 账号，一眼看清每个账号的 Gemini / Claude 额度，并在网络或区域受限时让 `agy` 走托管代理。

[English README](README.md)

[![npm](https://img.shields.io/npm/v/agy-switch)](https://www.npmjs.com/package/agy-switch)
[![license](https://img.shields.io/npm/l/agy-switch)](LICENSE)

[![demo](https://github.com/ZhangNy301/agy-switch/releases/download/demo-assets/agy-switch-demo.gif)](https://github.com/ZhangNy301/agy-switch/releases/download/demo-assets/agy-switch-demo.mp4)

## 为什么需要它

`agy` 在磁盘上只保存一个 OAuth token，想换账号就得退出重新登录。**agy-switch** 把每个账号的 token 存成快照：

- `asw` 打开交互式选择器：↑/↓ 选择，Enter 切换**并直接进入 `agy`**
- 每个账号显示邮箱、订阅等级（Free / Pro / Ultra）、Gemini 和 Claude 的 5 小时 + 每周额度、上次活跃时间——后台实时刷新
- 内置**代理管理器**：支持多个代理，协议自动探测（`https` / `socks5h` / `http` 竞速），探测出口区域和 IP 类型（机房 / 住宅 / 移动），支持有效期，一键开关。启用后每次运行 `agy` 自动走该代理
- 当 Google API 不可达、或当前 IP 区域不被 Google AI 支持时提前警告——不再对着 `region not supported` 一头雾水

## 环境要求

- Linux、macOS 或 Windows 10+
- Python 3.7+（大多数 Linux/macOS 系统自带；Windows：`winget install Python.Python.3.12`）
- `curl`（用于代理探测和协议识别；Windows 10+ 自带）
- 使用桌面 Secret Service 钥匙环的 Linux 系统：`secret-tool`（Debian/Ubuntu 安装 `libsecret-tools`，Fedora/Arch 安装 `libsecret`）。`agy` 本体直接走 D-Bus，不依赖该命令；无桌面 / SSH / WSL / 容器环境则直接使用 token 文件
- [Antigravity CLI](https://github.com/google/antigravity) 本体

## 安装

**npm（推荐）：**

```bash
npm install -g agy-switch
```

**curl（不需要 Node.js）：**

```bash
curl -fsSL https://raw.githubusercontent.com/ZhangNy301/agy-switch/main/install.sh | bash
```

**Windows（PowerShell，不需要 Node.js）：**

```powershell
irm https://raw.githubusercontent.com/ZhangNy301/agy-switch/main/install.ps1 | iex
```

以上方式都会提供 `agy-switch` 和它的缩写别名 `asw`。在 Linux/macOS 上请确保 `~/.local/bin` 在你的 `PATH` 里（如果不在，安装器会提示你）；Windows 安装器会自动把 `%LOCALAPPDATA%\agy-switch\bin` 加入你的用户 `PATH`。

## 快速上手

```bash
agy-switch login     # 添加第一个账号（走 agy 的浏览器登录）
agy-switch login     # ……再加一个，已有账号不受影响
asw                  # 选账号 → Enter → 直接进入 agy
```

选择器按键：`↑`/`↓` 移动，`Enter` 切换并启动 agy，`r` 刷新额度，`q` 退出。

## 命令一览

| 命令 | 作用 |
| --- | --- |
| `agy-switch` / `asw` | 交互式账号选择器（切换并启动 agy） |
| `agy-switch ls` | 纯文本账号列表（显示缓存额度） |
| `agy-switch login` | 新增账号，不影响已有账号 |
| `agy-switch use <名字>` | 非交互切换 |
| `agy-switch rename <旧> <新>` | 重命名账号 |
| `agy-switch logout [名字] [--revoke]` | 从本机移除账号（`--revoke` 同时吊销 OAuth 授权） |
| `agy-switch proxy` | 交互式代理管理器 |
| `agy-switch proxy status` | 纯文本代理 + 网络状态 |
| `agy-switch proxy on [名字]` / `off` | 非交互启用 / 关闭代理 |
| `agy-switch bridge [status\|stop]` | 查看 / 停止 SOCKS 代理使用的本地转换代理（自动启动） |
| `agy-switch --version` | 打印版本号 |

### 代理管理器按键

`↑`/`↓` 选择 · `Enter` 启用并退出 · `空格` 开/关 · `a` 添加 · `e` 编辑字段 · `R` 重命名 · `d` 删除 · `r` 重新探测 · `q` 退出

添加代理只需填 `服务器`、`端口`、`用户名?`、`密码?`——协议会自动探测（用 agy 的真实 API 端点竞速 `https` / `socks5h` / `http`），某个协议被网络悄悄拦截时会自动落到能用的那个。

## 工作原理

- **配置（profile）**就是 agy OAuth 凭证的快照，切换即把快照写回。token 从不出现在命令行或输出里。agy 1.6+ 把凭证放在两个槽位之一，并由会话标记决定只读其中一个。旧槽：系统凭证库 service `gemini` / account `antigravity`（macOS 登录钥匙串、Linux 经 `secret-tool` 的 Secret Service、Windows 凭据管理器 `gemini:antigravity`）以及 `~/.gemini/antigravity-cli/antigravity-oauth-token`。统一槽：存在 `~/.gemini/antigravity-unified-session` 时（agy 不走钥匙环时则是 `~/.gemini/antigravity-cli/antigravity-oauth-token-unified-session`），同一套存储改为 account `antigravity-unified`、文件 `antigravity-oauth-token-unified`。槽内优先读系统凭证库，失败再回退到该槽的文件（无桌面 / SSH / WSL / 容器）。1.6 之前的版本还会回退到旧版 `~/.gemini/oauth_creds.json`。`login` 在启动 agy 之前会暂存并清空每一个槽，若新登录没有完成则原样恢复。在 agy 已登录的机器上首次运行会自动把当前登录收养为第一个账号。
- 数据存放在 `~/.local/share/agy-switch/`（账号快照、额度缓存、代理配置）。
- 启用代理后，agy-switch 会在 `~/.local/bin/agy` 安装一个小 shim：先注入代理环境变量，再 exec 真正的 `agy`。如果你自己在 shell 里 export 了 `http_proxy`/`https_proxy`，你的设置优先。
- **SOCKS 代理经本地转换代理（bridge）转发。** agy 运行的所有命令（shell 命令、`gh`、`git`、`npm` 等）都会继承代理环境变量，而很多工具不认 `socks5h://`：`gh` 等用 Go ≤ 1.22 编译的程序会报 `error connecting to socks5h`，npm 和 Node 根本不支持 SOCKS。因此当前代理是 SOCKS 时，shim 改为导出 `http://agy-switch:<token>@127.0.0.1:<端口>`：一个按需启动的小 HTTP 代理，把每个请求经你的 SOCKS 代理转发出去，域名交给远端解析（与 `socks5h` 相同）。它只监听本机，需要每台机器随机生成的 token（共用主机上的其他用户无法蹭用你的代理），重启后端口不变，修改代理配置无需重启 agy，空闲且没有 agy 在运行时自动退出。SOCKS 账号密码不会出现在子进程的环境变量里。用 `agy-switch bridge status` / `stop` 查看或停止，日志在 `~/.local/share/agy-switch/bridge.log`。
- 额度读取自 agy 的本地状态并后台刷新；刷新失败时显示缓存值。

### Windows

- agy 在 Windows 上把登录凭证存在 **Windows 凭据管理器**（通用凭据 `gemini:antigravity`；agy 1.6+ 在统一会话标记存在时为 `gemini:antigravity-unified`）；agy-switch 会直接读写该条目。与 agy 自身一致，写入时会保存 `id_token_email` 而非完整的 `id_token`，确保不超过凭据管理器 2560 字节的上限。
- 数据存放在 `%USERPROFILE%\.local\share\agy-switch\`。
- 代理 shim：`agy.exe` 会被重命名为 `agy.real.exe`，并由一个小型 `agy.exe` 启动器取而代之（构建方式类似 pip 的命令行入口）。它完成与 Linux/macOS bash shim 相同的事（代理环境变量、有效期、网络检查、账号重申、SOCKS bridge）；因为它是真正的 `.exe`，任何不经过 shell 直接启动 `agy` 的工具（Node、Python、编辑器等）都能继续正常工作。若环境中没有 pip，则会回退为 `agy.cmd`（仅 shell 和支持 `.cmd` 的工具可直接启动）。当 `agy` 更新覆盖了 shim 后，下次运行 `agy-switch` 会自动将其重新移回 shim 后面。
- shim 和 `agy-switch` 启动器在安装有 `py` 启动器时会优先通过 `py` 调用 Python，因此升级 Python 版本后仍可继续使用。
- 如果 Windows 凭据管理器拒绝写入，切换会直接报错停止：agy 在 Windows 上优先读取凭据管理器，降级写入 token 文件只会导致 agy 继续停留在上一个账号。
- 请使用 Windows Terminal、PowerShell 或 `cmd`。Git Bash 的 mintty 不是标准 Windows 控制台，交互式选择器无法在其中启动——可改用 `agy-switch ls` / `agy-switch use <名字>`。

## 卸载

```bash
agy-switch proxy off            # 停止注入代理
npm uninstall -g agy-switch     # 或：rm ~/.local/bin/agy-switch ~/.local/bin/asw
rm -rf ~/.local/share/agy-switch
# 如果 ~/.local/bin/agy 是 agy-switch 的 shim（文件头有注明），一并删除
```

Windows（PowerShell）：

```powershell
agy-switch proxy off
$bin = "$env:LOCALAPPDATA\agy\bin"   # agy.exe 所在目录
if (Test-Path "$bin\agy.real.exe") {
    # 仅当 agy.exe 不存在（agy.cmd shim 场景）或仍是 shim 时才还原 agy.real.exe；
    # 如果 `agy update` 已经写入了新版 agy.exe，则保留新版
    $isShim = -not (Test-Path "$bin\agy.exe") -or
        (Select-String -Path "$bin\agy.exe" -SimpleMatch "agy-switch proxy shim" -Quiet)
    if ($isShim) {
        Move-Item -Force "$bin\agy.real.exe" "$bin\agy.exe"
    } else {
        Remove-Item "$bin\agy.real.exe"
    }
    Remove-Item "$bin\agy.cmd" -ErrorAction SilentlyContinue
}
npm uninstall -g agy-switch          # 若通过 install.ps1 安装，则改为：
# Remove-Item -Recurse "$env:LOCALAPPDATA\agy-switch"
# 并从用户 PATH 中移除 "$env:LOCALAPPDATA\agy-switch\bin"
Remove-Item -Recurse "$env:USERPROFILE\.local\share\agy-switch"
```

## 参与贡献

欢迎 Issue 和 Pull Request。整个 CLI 就是一个零依赖的 Python 单文件（`bin/agy-switch`）——读懂它，改它，发 PR。

## 许可证

[MIT](LICENSE)
