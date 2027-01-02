# GitHub 发布与版本管理操作指南（通用模板）

> 适用对象：需要把本地 Git 项目规范发布到 GitHub 的场景。
> 使用方式：将文中的 `<OWNER>`、`<REPO>`、`<BRANCH>`、`<VERSION>`、`<TAG>`、`<AUTHOR>` 等占位符替换为实际值。
> 说明：本指南来自一次完整的真实发布实践，按实际执行顺序组织，并区分“一次性配置”与“每次发布流程”。它不绑定任何具体项目。

---

## 0. 阅读约定与变量模板

| 变量 | 含义 | 示例格式 |
| --- | --- | --- |
| `<OWNER>` | GitHub 账号或组织名 | `yourname` |
| `<REPO>` | 仓库名 | `YourProject` |
| `<BRANCH>` | 主分支名 | `main` 或 `master` |
| `<VERSION>` | 语义化版本号 | `1.2.3` |
| `<TAG>` | 附注标签名 | `v1.2.3` |
| `<AUTHOR>` | 作者署名 | `张三（zhangsan）` |
| `<DESC>` | 仓库简介 | 一两句话说明项目用途 |
| `<ARTIFACT>` | 发布产物 | `dist/App.exe`、`dist/source.zip` |
| `<TOKEN>` | GitHub 访问令牌 | 仅在脚本内存中读取，禁止打印 |

**版本规则（SemVer）**
- `MAJOR.MINOR.PATCH`：破坏性变更升 MAJOR；向后兼容新增功能升 MINOR；文档/文案/缺陷修复升 PATCH。
- 已发布的标签和 Release 附件视为不可变；若需更正已发布内容，发布新的 PATCH 版本，并在旧 Release 中加“更正提示”，不要强制改写历史。

---

# 第一部分：一次性配置（每个项目/每台机器首次）

## 1. 本地 Git 基础配置

```bash
git config user.name "<NAME>"
git config user.email "<EMAIL>"
git config core.autocrlf false
```

- `core.autocrlf false`：避免签出时自动改写行尾，保证校验清单中的哈希在克隆后仍一致。
- 建议仓库根目录加入 `.gitattributes`：

```gitattributes
* text=auto eol=lf
*.py text eol=lf
*.sh text eol=lf
*.md text eol=lf
*.txt text eol=lf
*.json text eol=lf
*.ico binary
*.png binary
*.exe binary
*.zip binary
```

- 建议 `.gitignore` 排除：`build/`、`dist/screenshots/`、`__pycache__/`、临时文件、本地配置、任何含密钥的文件。
- 注意：不要把发布产物、日志、凭据写入版本库，除非明确需要随源码分发。

## 2. 检查网络与代理（易踩坑）

某些环境存在失效代理（例如 `http.proxy` 指向已关闭的本地端口），导致 GitHub 连接失败。检查：

```bash
git config --global --get http.proxy
git config --global --get https.proxy
env | grep -i proxy
```

若确认需要直连，可在单条 Git 命令中绕过代理，不修改全局配置：

```bash
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u ALL_PROXY -u all_proxy \
  git -c http.proxy= -c https.proxy= ls-remote https://github.com/<OWNER>/<REPO>.git
```

参数含义：
- `-c http.proxy=`、`-c https.proxy=`：本次命令临时清空 Git 代理。
- `env -u ...`：清除环境变量中的代理设置。
- `ls-remote`：只读检查远端可达性与引用。

## 3. GitHub 授权

优先使用本机 Git Credential Manager（GCM）或平台提供的 GitHub 连接器。若连接器权限不足（例如创建仓库返回集成权限错误），改用本机 GCM 设备授权：

```bash
git credential-manager github login
```

流程：
1. 命令会显示授权 URL 与设备配对码，或打开浏览器。
2. 用目标 GitHub 账号登录并授权。
3. 授权成功后，GCM 会把凭据存入本机凭据管理器。

**验证凭据是否存在，但不打印令牌：**

```bash
printf 'protocol=https\nhost=github.com\n\n' | \
  GIT_TERMINAL_PROMPT=0 GCM_INTERACTIVE=never git credential fill | \
  awk -F= '/^username=/{print "user=" $2} /^password=/{print "credential=present"}'
```

风险提示：
- 不要把令牌写入聊天、日志、代码、README 或 CI 文件。
- 使用脚本读取 `git credential fill` 的输出时，只在内存中保存令牌，打印时只输出“存在”或用户名。
- 若使用 PAT 代替设备流，应仅授予必要 scope（如 `repo`、`public_repo`、`workflow`），并设置过期时间。

## 4. 仓库治理基线（建议一次性准备）

- `README.md`：项目说明、安装/使用、仓库与发布链接。
- `CHANGELOG.md`：按版本倒序记录变更。
- `LICENSE`：公开发布必须有明确许可证与版权署名。
- `VERSION`：版本号单一来源。
- `tests/`：自动化测试。
- `SHA256SUMS.txt` 或等价校验清单：覆盖所有交付文件。
- 构建脚本：强制校验 `VERSION` 与源码常量一致，并生成版本资源与构建信息。

---

# 第二部分：每次发布流程（按实际执行顺序）

## 步骤 1：确认发布类型与新版本号

- 判断变更级别（MAJOR / MINOR / PATCH）。
- 更新 `VERSION`、源码中的版本常量、版本资源文件（如 Windows exe 的 FileVersion / ProductVersion / LegalCopyright）。
- 更新 `CHANGELOG.md`：新增版本条目，写明本版新增、变更、修复、已知限制。
- 若更正已发布版本：不在旧标签上改动，而是发布新 PATCH，并在旧 Release 中添加更正提示。

## 步骤 2：发布前准备与本地检查

按顺序执行：

```bash
# 1) 工作区必须干净
git status --porcelain

# 2) 编译/静态检查（按项目语言替换）
python -m py_compile <源文件列表>
python -m pyflakes <源文件列表>

# 3) 自动化测试
python -m unittest discover -s tests -v

# 4) 生成校验清单（脚本中固定 UTF-8 + LF，排除清单自身）
python tools/release_manifest.py

# 5) 校验清单
python tools/release_manifest.py --check

# 6) 生成源码归档（包含源码、测试、工具、文档，排除二进制产物与 .git）
python tools/package_source.py
```

发布前检查要点：

| 检查项 | 通过标准 |
| --- | --- |
| 版本号 | `VERSION`、源码常量、exe 版本资源、CHANGELOG 首条一致 |
| 作者与版权 | 源码、LICENSE、README、文档、版本资源一致 |
| 测试 | 0 失败；跳过项有明确理由 |
| 文本行尾 | 全部目标文本为 LF（用 `.gitattributes` 约束） |
| 校验清单 | 实际文件与清单逐项一致，且清单自身不在清单内 |
| 源码归档 | 与当前工作树逐文件一致 |
| 发布产物 | 存在、非空、大小与 SHA256 已记录 |
| 工作区 | `git status --porcelain` 为空后再提交 |

## 步骤 3：本地提交与打标签

```bash
git add -A
git commit -m "release: v<VERSION> <简短说明>"
git tag -a <TAG> -m "<版本说明：主要功能/修复/交付物>"
git log --oneline --decorate -3
```

参数含义：
- `-a <TAG>`：创建附注标签，包含标签名、作者、时间与说明，优于轻量标签。
- 提交信息建议 Conventional Commits：`release:`、`feat:`、`fix:`、`docs:`、`build:`、`test:`、`chore:`。

若本版本只是“更正上一个已发布版本的署名/文案”，不要改写旧标签；在提交说明中写清楚更正点，并准备更新旧 Release 的说明。

## 步骤 4：首次发布时创建远端仓库与远程关联

仅新项目执行一次。

### 4.1 创建仓库（REST API 示例）

```text
POST https://api.github.com/user/repos
{
  "name": "<REPO>",
  "description": "<DESC>",
  "private": false,
  "auto_init": false,
  "has_wiki": false,
  "has_projects": false
}
```

参数含义：
- `private:false`：公开仓库；内部项目改为 `true`。
- `auto_init:false`：避免自动生成 README/LICENSE 与本地文件冲突。
- `has_wiki`、`has_projects`：按团队治理需求设置。

若使用平台连接器，注意其权限可能不足；遇到“集成无权创建仓库”时，改用本机凭据调用 REST API。

### 4.2 关联远端

```bash
git remote remove origin 2>/dev/null || true
git remote add origin https://github.com/<OWNER>/<REPO>.git
git remote -v
```

### 4.3 首次推送后再设置默认分支与元数据

新建空仓库的默认分支可能是 `main`，而本地使用 `master`；需先推送分支，再改默认分支：

```text
PATCH https://api.github.com/repos/<OWNER>/<REPO>
{
  "default_branch": "<BRANCH>",
  "description": "<DESC>",
  "has_wiki": false,
  "has_projects": false
}

PUT https://api.github.com/repos/<OWNER>/<REPO>/topics
{
  "names": ["topic1", "topic2", "topic3"]
}
```

风险提示：
- `default_branch` 指向的分支必须已存在，否则设置无效。
- Topics 使用小写字母、数字和连字符，按项目语义选择。

## 步骤 5：推送分支与标签

每次发布执行：

```bash
env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u ALL_PROXY -u all_proxy \
  git -c http.proxy= -c https.proxy= \
  push --atomic -u origin <BRANCH> --tags
```

参数含义：
- `--atomic`：分支与标签要么全部推送成功，要么全部失败，避免半发布状态。
- `-u`：设置上游跟踪分支。
- `--tags`：推送全部本地标签（包括附注标签）。

若远端不支持 atomic push，退回两条命令：

```bash
git push -u origin <BRANCH>
git push origin --tags
```

## 步骤 6：创建 GitHub Release 并上传附件

### 6.1 创建 Release

```text
POST https://api.github.com/repos/<OWNER>/<REPO>/releases
{
  "tag_name": "<TAG>",
  "target_commitish": "<BRANCH>",
  "name": "<REPO> <VERSION>",
  "body": "<Release Notes Markdown>",
  "draft": false,
  "prerelease": false,
  "make_latest": "true"
}
```

参数含义：
- `tag_name`：要发布的标签，必须与本地/远端标签一致。
- `target_commitish`：标签对应的分支或提交。
- `draft:false`：正式发布而非草稿。
- `prerelease:false`：正式版而非预发布。
- `make_latest:"true"`：设为最新 Release。

### 6.2 上传资产

从创建 Release 的响应中取 `upload_url`，去掉 `{}` 部分后追加 `?name=<文件名>`，以原始字节上传：

```text
POST https://uploads.github.com/repos/<OWNER>/<REPO>/releases/<ID>/assets?name=<文件名>
Content-Type: <MIME>
Body: <文件原始字节>
```

常见 MIME：
- 可执行程序：`application/octet-stream`
- ZIP：`application/zip`
- 文本清单：`text/plain; charset=utf-8`
- JSON：`application/json`（仍应发送原始字节，不要重复 JSON 编码）

建议资产：
- 可执行程序/安装包
- 源码归档
- `SHA256SUMS.txt`
- 构建信息文件（版本、环境、源码与产物哈希）

### 6.3 Release Notes 模板

````markdown
# <REPO> <VERSION>

<一句话说明项目与适用范围。>

## 本版更新
- <新增功能>
- <修复问题>
- <文档/构建/署名/许可证变更>

## 核心功能
- **功能一**：<说明>
- **功能二**：<说明>
- **功能三**：<说明>

## 下载与校验
| 文件 | 说明 | SHA256 |
| --- | --- | --- |
| `<ARTIFACT_1>` | <用途> | `<HASH_1>` |
| `<ARTIFACT_2>` | <用途> | `<HASH_2>` |
| `SHA256SUMS.txt` | 全量校验清单 | `<HASH_3>` |

校验示例：
```text
certutil -hashfile <ARTIFACT_1> SHA256
```

## 验证摘要
- 自动化测试：<N> 项，<PASS> 通过，<SKIP> 跳过，0 失败。
- 关键实测：<尺寸/颜色/流程/平台等客观结果>。
- 已知限制：<未实测平台、依赖条件、系统限制>。

> 历史版本说明：<如为更正版本，说明旧版本保留不变并指向本版本。>
````

### 6.4 更正已发布版本的说明

如果发布 PATCH 是为更正旧版本（例如作者署名拼写），保留旧标签与附件，只更新旧 Release 正文：

```text
PATCH https://api.github.com/repos/<OWNER>/<REPO>/releases/<OLD_RELEASE_ID>
{"body": "> 更正提示：本历史版本的 <字段> 已在 [<TAG>](<新ReleaseURL>) 更正为 <正确值>。历史标签与附件保持不可变。\n\n<原正文>"}
```

## 步骤 7：发布后验证

必须执行，不要只凭上传成功判断。

### 7.1 远端引用核对

```bash
git ls-remote origin | grep -E 'refs/heads/<BRANCH>|refs/tags/<TAG>'
```

确认：
- 远端 `<BRANCH>` 指向本地提交。
- `<TAG>` 存在且指向预期提交。

### 7.2 全新克隆复核

```bash
git clone https://github.com/<OWNER>/<REPO>.git /tmp/<REPO>-verify
cd /tmp/<REPO>-verify
git describe --tags --exact-match
python tools/release_manifest.py --check
python -m unittest discover -s tests -v
```

复核点：
- `git describe --tags --exact-match` 输出 `<TAG>`。
- 文本行尾符合 `.gitattributes`。
- 清单校验通过。
- 测试结果与发布前一致。

### 7.3 资产下载校验

从 Release API 取每个资产的 `browser_download_url`，下载后计算 SHA256，与以下三者比对：
1. 本地文件哈希；
2. Release Notes 中记录的哈希；
3. GitHub 返回的资产 `digest`（如提供）。

### 7.4 仓库元数据核对

```text
GET https://api.github.com/repos/<OWNER>/<REPO>
GET https://api.github.com/repos/<OWNER>/<REPO>/releases/latest
GET https://api.github.com/repos/<OWNER>/<REPO>/tags
```

确认：
- `private`、`default_branch`、`description`、`license`、`topics` 符合预期。
- 最新 Release 为 `<TAG>`，`draft=false`、`prerelease=false`。
- 附件数量、大小与哈希正确。

## 步骤 8：发布记录归档

将以下内容写入项目日志或交付记录，便于追溯：

- 版本号、标签、提交哈希；
- 仓库 URL、Release URL；
- 产物大小与 SHA256；
- 测试执行命令与结果；
- 授权方式、权限范围摘要（不记录令牌）；
- 遗留问题与后续建议。

---

# 第三部分：分支与版本管理规范

## 1. 分支策略

- 单人/小项目：单一主分支即可（`<BRANCH>` 可为 `main` 或 `master`）。
- 多人协作：主分支受保护，功能分支开发，PR 合并；发布时从主分支打标签。
- 热修复：从问题版本标签创建 `hotfix/vX.Y.Z`，修复后发布新的 PATCH 并合回主分支。

## 2. 版本与标签

- 版本常量保持单一来源：`VERSION` 文件 + 源码常量，并在构建脚本中强制校验一致。
- 每次发布打**附注标签**：`git tag -a v<VERSION> -m "..."`。
- 已发布标签和 Release 附件不可改写；更正通过新版本与旧 Release 说明实现。
- Windows 程序建议同步写入 `FileVersion`、`ProductVersion`、`LegalCopyright`。

## 3. 提交与变更记录

- 使用语义化提交信息，便于生成 CHANGELOG。
- `CHANGELOG.md` 首条必须是当前版本，测试可加入一致性断言。
- 每次发布前确认 README、CHANGELOG、版本文件、源码常量、构建信息一致。

---

# 第四部分：发布检查清单

| 阶段 | 检查项 | 通过标准 |
| --- | --- | --- |
| 准备 | 版本号 | SemVer 正确，所有版本载体一致 |
| 准备 | 作者/版权 | 源码、LICENSE、文档、版本资源一致 |
| 准备 | 工作区 | `git status --porcelain` 为空 |
| 构建 | 静态检查 | 0 告警、0 编译错误 |
| 构建 | 测试 | 0 失败，跳过项有理由 |
| 构建 | 校验清单 | 与当前文件逐项一致 |
| 构建 | 源码归档 | 与工作树逐文件一致 |
| 提交 | 提交信息 | `release: ...` 或约定格式 |
| 提交 | 附注标签 | `v<VERSION>` 指向发布提交 |
| 推送 | 分支+标签 | `--atomic` 推送成功 |
| Release | 正文 | 含更新、功能、下载、校验、验证、限制 |
| Release | 附件 | 全部上传，非空，SHA256 一致 |
| 仓库 | 元数据 | 简介、许可证、Topics、默认分支正确 |
| 验证 | 全新克隆 | 标签、清单、测试、行尾全部通过 |
| 验证 | 资产下载 | 下载哈希与本地/Release 记录一致 |

---

# 第五部分：常见问题处理

| 现象 | 常见原因 | 处理建议 |
| --- | --- | --- |
| 创建仓库返回 403 “集成无权访问” | 平台连接器权限不足 | 改用本机 Git 凭据调用 GitHub REST API；不要强行绕过授权 |
| `git credential-manager github login --device --no-ui` 报“Cannot prompt” | 非交互终端被禁用提示 | 使用带 GUI 的 `git credential-manager github login`，按设备码流程授权 |
| `Failed to connect to github.com:443` | Git 全局代理指向失效本地端口 | 单次命令使用 `git -c http.proxy= -c https.proxy=` 并清除代理环境变量 |
| 远端默认分支为 `main`，本地为 `master` | 空仓库默认分支不匹配 | 先推送本地分支，再 `PATCH default_branch` 为本地分支名 |
| 二进制文件经文本 API 上传后损坏 | 文本接口对二进制做了编码处理 | 使用 Release 资产上传接口，发送原始字节 |
| JSON 资产上传报序列化错误 | 对 bytes 又执行了 JSON 编码 | 以 raw bytes 发送，`Content-Type: application/json`，不要二次编码 |
| 克隆后校验清单哈希不一致 | CRLF 被自动改写 | 设置 `.gitattributes` 固定 LF；生成清单时写 UTF-8+LF；重新生成清单 |
| 已发布标签内容需要更正 | 强行改标签破坏可追溯性 | 发布新 PATCH；旧 Release 加更正提示；旧标签与附件保留 |
| 推送需要反复输入用户名密码 | GCM 未登录或凭据过期 | 重新执行 `git credential-manager github login` |
| Release 资产上传 413 | 单文件大小超限或网络限制 | 拆分资产、压缩、检查网络；不要打印令牌 |
| Release 意外成为草稿/预发布 | 创建参数遗漏 | `PATCH` Release：`draft:false`、`prerelease:false`、`make_latest:"true"` |

---

# 第六部分：安全注意事项

1. **凭据保密**
   - 令牌只在脚本内存中读取，不打印、不写日志、不入仓库、不发聊天。
   - 使用 `git credential fill` 时只输出用户名和“凭据存在”。
   - 如令牌意外泄露，立即在 GitHub 撤销并轮换。

2. **最小权限**
   - 设备流/PAT 仅授予必要 scope（`repo` / `public_repo` / `workflow`）。
   - CI 使用 `GITHUB_TOKEN` 时按最小权限配置 workflow permissions。

3. **发布内容审查**
   - 公开发布前检查 README、文档、日志、示例配置中是否含隐私、内网地址、密钥。
   - `.gitignore` 必须覆盖密钥、凭据、本地配置与中间产物。

4. **版权与许可证**
   - 公开仓库应有明确 LICENSE 与作者署名。
   - 依赖第三方代码/素材时确认许可兼容性。

5. **产物完整性**
   - 所有发布资产记录大小与 SHA256。
   - 下载后校验哈希，避免传输损坏或替换。
   - 高安全场景可对二进制签名，并提供验签说明。

6. **历史不可变**
   - 不强制推送、不移动已发布标签、不替换已发布附件。
   - 更正通过新版本与旧 Release 说明完成，保证可追溯。

7. **治理与自动化**
   - 多人协作时启用分支保护、PR 审查、CI 测试与清单校验。
   - 自动化发布流程中的 secrets 只存 GitHub Secrets，不写明文到仓库。

8. **连接器边界**
   - 平台连接器可能只覆盖部分能力；遇到权限不足时，用已授权的本机 Git/REST 方式，并向用户说明原因。

---

# 附录 A：一次性配置与每次发布的界线

| 类别 | 一次性配置 | 每次发布 |
| --- | --- | --- |
| Git 身份 | `user.name` / `user.email` / `core.autocrlf` | — |
| 仓库元数据 | 创建仓库、LICENSE、README、Topics、默认分支 | 更新版本相关文档 |
| 凭据 | GCM/设备流授权、权限范围确认 | 验证凭据仍有效 |
| 版本 | 版本号规则、单一版本源设计 | 更新版本、CHANGELOG、打标签 |
| 构建 | 构建脚本、版本资源生成规则 | 重建 exe/归档、生成清单 |
| Release | 发布模板、资产命名规则 | 创建 Release、上传资产、校验 |
| 验证 | 检查清单模板 | 克隆、清单、测试、资产哈希复核 |

# 附录 B：API 脚本骨架（只展示结构，不打印令牌）

```python
import json
import os
import subprocess
import urllib.request
from pathlib import Path

# 从本机 Git 凭据管理器读取令牌，仅在内存中使用
p = subprocess.run(
    ["git", "credential", "fill"],
    input="protocol=https\nhost=github.com\n\n",
    text=True,
    capture_output=True,
    env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"},
)
token = next(line.split("=", 1)[1] for line in p.stdout.splitlines() if line.startswith("password="))

opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 绕过失效 HTTP 代理
HEADERS = {
    "Authorization": "Bearer " + token,
    "User-Agent": "Release-Bot",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

def api(method, url, body=None, ctype="application/json", raw=False, timeout=60):
    if body is None:
        data = None
    elif raw:
        data = body
    elif ctype == "application/json":
        data = json.dumps(body).encode()
    else:
        data = body
    req = urllib.request.Request(url, data=data, method=method, headers={**HEADERS, "Content-Type": ctype})
    with opener.open(req, timeout=timeout) as r:
        content = r.read()
        return r.status, (json.loads(content or b"{}") if not raw else content)

# 示例：创建 Release
status, release = api(
    "POST",
    "https://api.github.com/repos/<OWNER>/<REPO>/releases",
    {
        "tag_name": "<TAG>",
        "target_commitish": "<BRANCH>",
        "name": "<REPO> <VERSION>",
        "body": "<Release Notes>",
        "draft": False,
        "prerelease": False,
        "make_latest": "true",
    },
)

# 示例：上传二进制资产（原始字节）
upload_url = release["upload_url"].split("{")[0]
with Path("<ARTIFACT>").open("rb") as f:
    api("POST", upload_url + "?name=<文件名>", f.read(), ctype="application/octet-stream", raw=True, timeout=240)
```

# 附录 C：发布前口头确认清单

- 这次是首次发布、功能升级，还是仅更正文案/署名？
- 版本号是否按 SemVer 正确升级？
- 是否需要同步修改 LICENSE、README、版本资源、CHANGELOG？
- 是否有已发布标签/附件需要保持不可变并加更正提示？
- 公开发布是否经过内容与密钥审查？
- 是否已在目标环境完成测试与资产校验？

---

*本指南为通用模板，可按项目语言、平台与团队规范裁剪；关键原则是：单一版本源、发布前可复现检查、发布后端到端复核、已发布内容不可变、凭据全程保密。*
