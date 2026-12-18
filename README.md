# 百度贴吧自动签到

基于 Python + PySide6（Qt6）的原生桌面签到工具：左侧为关注吧列表，右侧为事件日志，支持多账户、批量签到与本地缓存。

> 仅用于学习与个人自动化，不发帖、不灌水、不点赞；使用前请遵守贴吧用户协议。

## 界面效果

![界面效果](screenshots/demo-log.png)

## 主要功能

- **多账户管理**：最多保存 6 个账户，可添加、删除、改名与切换，各账户缓存相互隔离。
- **两种登录录入**：内嵌浏览器一键导入 `BDUSS` / `STOKEN`，也可手动粘贴 Cookie。
- **批量签到**：移动接口优先、失败回退 PC；可选并发档位或串行后备；日志实时输出经验、等级与连签天数。
- **中英双语**：界面可切换中文 / 英文，语言选择持久化到本地配置。
- **列表与排序**：离线快照先加载、后台静默刷新；支持勾选排除、`Alt + 点击` 单选、拖拽与右键排序；头像与描述本地缓存。
- **新帖提示**：记录各吧总帖数并永久缓存，悬停吧名可查看较上次刷新的新增帖数。
- **隐藏吧**：右键隐藏某吧后仍正常签到，但不参与新帖运算、不在日志输出；`Alt + Q` 临时显示 / 收起。
- **快捷键**：`F1` 快捷键总览、`F3 / F4` 切换上一 / 下一账户、`F5` 自动签到开关、`F6` 开始 / 取消查看新帖。
- **自动签到与更新**：可在启动或切换账户时自动签到；后台检索 GitHub Release 并提示新版本。

## 快速开始

源码运行：

```bash
git clone https://github.com/Jmjbi/tieba-sign.git
cd tieba-sign
python -m pip install -r requirements.txt
python tieba_sign_gui.py
```

也可在 [Releases](https://github.com/Jmjbi/tieba-sign/releases) 下载 Windows x64 免安装包，解压后双击 `TiebaSign.exe` 即可运行。

## 环境要求

Windows x64；源码运行需 Python 3.10+，依赖见 `requirements.txt`。

## 分支

- `main`：默认分支，界面为中文。
- `english`：功能与 `main` 一致，仅内置语言固定为英文。

## 隐私与许可

登录凭据（`BDUSS` / `STOKEN`）仅保存在本机，不上传第三方中转；本项目采用 GPL-3.0 许可证，详见 [LICENSE](LICENSE)。
