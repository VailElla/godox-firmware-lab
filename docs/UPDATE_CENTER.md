# OpenFlash 更新中心与免重打包更新

> r7 新增：README 自动拉取页、G1 驱动一键安装（V860II / G1）、重启启动环境修复；r6 新增：EXE 安装版 / 客户端自动更新 / 固件内容包 / 服务器更新公告 / 管理员与更新者角色 / GitHub 自动同步。
> 服务地址：`https://studio.zero-ai.cloud/openflash/`（控制台入口：`https://studio.zero-ai.cloud/openflash/admin`，中控台侧栏「OpenFlash 更新中心」；`zero-ai.cloud/openflash/admin` 与 `www.zero-ai.cloud/openflash/admin` 也会 302 跳转到 studio 域名）。

## 一、为什么要分 Core 与 Content

| 层 | 内容 | 更新方式 |
|---|---|---|
| **Core** | EXE 安装器 / APK 本体、Kotlin/桌面 UI、Studio 静态页面、更新器 | 发布新 Core 版本，客户端检查后下载、验签、提示/自动重启安装 |
| **Content Pack** | `keypatch/` 运行模块：设备规格、`families` 补丁引擎、HSS / Direct EV / 群拍 / 单组等固件规则 | 服务器发布后 EXE/APK 自动下载、验签、原子安装，**下次启动生效，无需重打 EXE/APK** |

- 固件规则（新增机型/选项、HSS、TTL、布局补丁等）只要不改变 Core 接口，就可以只发内容包。
- 改变 Core 接口、Kotlin/桌面 UI、新增原生权限/依赖时，发新 Core；客户端会自动提示更新。
- 内容包**不包含任何原厂固件**；原厂固件仍由客户端从神牛官方拉取或用户本地提供。
- 内容包是**可执行 Python 补丁代码**：服务器用 RSA-2048 私钥签名，客户端用内置公钥验签；未通过验签的内容不会被加载。

## 二、角色与权限

| 能力 | 管理员（中控台 ADMIN_USER） | 更新者（管理员创建） |
|---|---|---|
| 发布/编辑/删除更新公告 | ✅ | ✅ |
| 上传/发布固件内容包 | ✅ | ✅ |
| 触发 GitHub 手动同步 | ✅ | ✅ |
| 查看版本、同步状态、审计日志 | ✅ | ✅ |
| 上传/回滚 Core 安装包（EXE/APK） | ✅ | ❌ |
| 回滚内容包 | ✅ | ❌ |
| 创建/停用/重置/删除更新者账号 | ✅ | ❌ |

- 管理员登录使用 `/opt/zero-studio/.env` 中的 `ADMIN_USER / ADMIN_PASSWORD`（与控制台一致）。
- 更新者账号只保存在更新中心 SQLite（`openflash.db`），密码使用 PBKDF2-HMAC-SHA256 加盐存储。
- 所有发布/回滚/账号/同步操作写入 `audit` 审计表。

## 三、发布流程

### 1. 更新公告
后台「更新公告」→ 填写标题、正文、级别（普通/重要/紧急）、平台、置顶、是否发布 → 保存。
客户端启动时读取 manifest 中的公告；新公告会弹窗，面板中可随时查看。

### 2. 固件内容包（手动）
后台「固件内容包」上传 `zip`（内含 `keypatch/` 运行模块，可附带 `openflash-pack.json` 指定版本/notes/commit）。服务端会：
1. 解压并定位 `keypatch/`；
2. `compileall` + 设备注册表加载校验（`keypatch/keypatch.py list`）；
3. 生成规范 `openflash-pack.json`（含每个文件 SHA-256、`min_core`、版本/提交/说明）；
4. RSA-2048 签名；打包 zip；
5. 按勾选立即发布或等待「设为当前」。

版本格式建议 `YYYY.MM.DD-<短提交>`；相同版本可重新上传覆盖（会重新签名）。

### 3. 固件内容包（GitHub 自动同步）
- 服务器 `openflash-github-sync.timer` **每 10 分钟**拉取 `main`（持久浅克隆 + git fetch；网络失败自动重试，必要时重建克隆）。
- 仅当 GitHub Actions 检查全部通过、且本地 `compileall` + 设备注册表校验通过时，才自动构建、签名并发布内容包。
- 发布后自动生成一条公告（`固件内容自动更新 · <version>`），并记录 `github_last_sha / result / error`。
- 可在后台「GitHub 同步」查看状态、手动「立即同步」或强制重建（`github_sync.py --force`）。
- 如果 GitHub/CI 暂不可用，会保持上一版本，不会发布半成品。

### 4. Core 安装包（仅管理员）
后台「Core 安装包」上传：
- Windows：Inno Setup 安装版 `OpenFlashStudio-Setup-<version>.exe`；
- Android：`OpenFlashStudio-Android-v<version>.apk`，填 `versionCode`。
上传即发布当前 Core，并生成签名 Core 清单；可回滚到历史版本。

## 四、客户端行为

### EXE（桌面）
- 安装版：Inno Setup 按用户安装（`%LOCALAPPDATA%\Programs\OpenFlashStudio`，无需管理员）；开始菜单/桌面快捷方式、卸载入口；数据与内容包在 `%LOCALAPPDATA%\OpenFlashStudio`。
- 顶栏「使用说明」→ `/readme` 自动拉取并渲染最新 README；
- 启动/运行期间：Studio 右下角「更新」；自动检查 manifest → 自动下载/验签/安装内容包（提示重启生效）→ 展示未读公告 → 若有 Core 更新，提示「下载并安装」。
- 安装 Core：下载安装器 → 校验签名/SHA → 静默安装 → 自动重启新版本。
- 当前对外仅分发按用户安装版；便携构建只保留用于开发/应急，不再在官网或 GitHub Release 提供。
- 安装脚本：`installer/OpenFlashStudio.iss`；构建：`ISCC.exe installer\OpenFlashStudio.iss`。

### APK（Android v4.4.0）
- `OpenFlashApplication` 启动时启用已安装内容包；`MainActivity` / `FlashStudioActivity` 触发后台更新检查。
- 自动下载/验签/安装内容包（Toast 提示重启 App 生效）。
- 展示更新公告；新 APK 可用时弹窗「下载并安装」→ 下载后校验 SHA/清单签名 → 系统安装器覆盖安装（沿用现有签名；Android 需用户允许「安装未知应用」）。
- Android 不允许静默自安装；此步骤必须用户点确认。

## 五、内容包与签名格式

`openflash-pack.json`：
```json
{
  "schema": 1,
  "kind": "content",
  "version": "2026.12.20-abcdef1",
  "channel": "stable",
  "min_core": {"windows": "9.1.2-r6", "android": "4.4.0"},
  "commit": "...",
  "notes": "...",
  "files": {"keypatch/common.py": "<sha256>", "...": "..."}
}
```
- zip 同时包含 `openflash-pack.json` 与 `openflash-pack.sig`（Base64 RSA-2048 PKCS#1 v1.5 / SHA-256，对 JSON 原始字节签名）。
- 客户端校验：manifest 中的 zip SHA-256 → 解压 → 验签 pack JSON → 校验每个文件的 SHA-256 → 校验 `min_core` → 原子切换到 `openflash/content/<version>/`。
- 失败自动保留旧 `current.json` 与旧目录；不会破坏当前可用内容。
- 服务端私钥：`/opt/zero-studio/shared/openflash/signing/private.pem`（600，不入库）；公钥硬编码在客户端 `openflash_update.py`。

## 六、服务端接口

公开：
- `GET /openflash/health`
- `GET /openflash/api/v1/manifest?platform=windows|android&core=<version>&channel=stable`
- `GET /openflash/api/v1/announcements`
- `GET /openflash/api/v1/readme`（最新 README.md：优先 GitHub main raw，回退同步仓库；供 EXE `/readme` 页面自动拉取）
- `GET /openflash/files/content/<version>/<filename>`
- `GET /openflash/files/core/<platform>/<filename>`

后台（Cookie `of_session`，路径 `/openflash`）：
- `POST /openflash/api/admin/login` / `logout` / `GET me` / `GET overview`
- `POST /openflash/api/admin/announcements`；`POST /{id}`；`DELETE /{id}`
- `POST /openflash/api/admin/content/upload?version=&notes=&publish=1`（raw zip）
- `POST /openflash/api/admin/content/{version}/publish`（管理员/更新者）
- `POST /openflash/api/admin/content/{version}/rollback`（管理员）
- `POST /openflash/api/admin/core/upload?platform=&version=&version_code=&notes=&filename=`（管理员，raw 文件）
- `POST /openflash/api/admin/core/{platform}/{version}/rollback`（管理员）
- `POST /openflash/api/admin/users`；`POST /{id}`；`DELETE /{id}`（管理员）
- `GET /openflash/api/admin/sync/status`；`POST /openflash/api/admin/sync/run`

## 七、服务器部署（当前环境）

- 代码：`/opt/zero-studio/apps/openflash-update/`（`app.py` / `store.py` / `github_sync.py` / `admin.html`）
- 数据：`/opt/zero-studio/shared/openflash/`（`openflash.db`、`content/`、`core/`、`signing/`、`sync/`、`logs/`）
- 配置：读取 `/opt/zero-studio/.env` 的 `ADMIN_USER` / `ADMIN_PASSWORD`（可选 `GITHUB_TOKEN` 提高 GitHub API 限额）
- 服务：`openflash-update.service`（uvicorn `127.0.0.1:18092`）、`openflash-github-sync.timer`（每 10 分钟，oneshot）
- Nginx：`studio.zero-ai.cloud` 增加 `/openflash/` 反代到 `127.0.0.1:18092`（见 `openflash_server/deploy/nginx-openflash.conf`）
- 模板：`openflash_server/deploy/`
- 控制台入口：`/opt/zero-studio/apps/control-center/static/index.html` 侧栏已加入「OpenFlash 更新中心」链接；修改前已备份。

## 八、验证清单

```sh
# 公开接口
curl -sS https://studio.zero-ai.cloud/openflash/health
curl -sS 'https://studio.zero-ai.cloud/openflash/api/v1/manifest?platform=windows&core=9.1.2-r6'
# 客户端（源码）
python openflash_update.py --platform windows --core 9.1.2-r5 --check
# 服务端手动同步
/opt/zero-studio/.venv/bin/python /opt/zero-studio/apps/openflash-update/github_sync.py --once
```

- 本轮已验证：管理员/更新者登录与权限、公告发布、内容上传/发布、Core 上传/回滚、GitHub 自动同步、EXE 安装/启动/更新检查/内容包安装、APK 构建与更新客户端、公网下载与签名校验。

## 九、G1 驱动与 V860II 刷机

- V860II 等 G1 `.fri` 设备在升级模式下为 `03EB:2FED`（ATxmega128A1U）或 `03EB:2FEA`（ATxmega128B1）；Windows 默认驱动无法直连，需要 libusb0/WinUSB。
- 刷机台设备卡会自动显示 G1 驱动面板：`2FED`（V860II 全系 `.fri` 等 24 款）可一键安装随包 libusb-win32 驱动（`flasher/drivers/g1_libusb/`，UAC，可离线预装）；`2FEA` 等 16 款可点「打开 Zadig」手动安装 WinUSB（内置 `flasher/drivers/zadig-2.9.exe`）。
- 扫描层在服务名未识别时，会额外尝试 libusb0 符号链接与 WinUSB 接口直连；若仍识别不到，先确认设备已进入 G1 升级模式、数据线为 USB-A 转 C 并插后置 USB 2.0 口。
- 驱动来源与许可：见 [`flasher/drivers/README.md`](../flasher/drivers/README.md)。

## 十、启动/重启异常排查（r7 修复）

- r6 及更早版本在应用内「立即重启」或 Core 更新自动重启时，可能弹「启动异常」并提示 `_MEI.../base_library.zip` 缺失或 `Failed to remove temporary directory`（原因：新实例继承 PyInstaller 临时目录环境，旧实例退出清理后新实例失去临时文件）。
- r7 起已清理 `_PYI_*`/`_MEI*` 并设置 `PYINSTALLER_RESET_ENVIRONMENT=1`；静默升级 cmd 同样处理。r6 用户请手动安装一次 r7 安装包（数据/内容保留）。
- 若仍出现旧版本错误弹窗，关闭残留 `OpenFlashStudio.exe` 后安装 r7；旧的 `%TEMP%\_MEI*` 目录可在确认无进程占用后清理。

## 十一、边界与风险

- **Core 仍需重建**：Kotlin UI、PyInstaller/依赖、Studio 静态大改属于 Core；内容包只保证固件规则/补丁/选项可在不重打包的情况下更新（前提是 Core 接口兼容）。
- **GitHub 自动发布**：当前按管理员选择开启“服务器定时拉 main 并自动发布”。已加 CI 全部通过与本地注册表校验两道门；若需更严格人工审批，可把 timer 停用、改为后台手动同步/发布。
- **内容包是可执行代码**：私钥是信任根；请备份并限制 `/opt/zero-studio/shared/openflash/signing/` 权限，轮换私钥需同时发布新 Core（内置新公钥）。
- **Windows 安装包未购买商业代码签名证书**：首次运行可能出现 SmartScreen 提示；可按需后续补签。
- **Android 签名**：当前沿用 debug 签名以支持无缝覆盖升级；长期建议迁移到固定 release keystore（需一次性重装）。
- **硬件验证**：低功率实验档、HSS 时序仍如 README 所述需实机验证。
