# 钉子便签 PinNotes

类似 Windows 便签，但可以**真正钉在桌面最上层**的 Windows 桌面便签工具。

纯 Python + tkinter 实现，打包为单文件 exe，无需安装 Python 环境。

## 功能

- **置顶钉住**：窗口默认钉在最上层，点击图钉可切换
- **多便签管理**：便签列表面板统一查看 / 唤回 / 删除
- **富文本**：加粗、倾斜、下划线——**仅作用于选中文本**，格式随存档保留
- **字体设置**：字体族、字号（9–20pt）可调
- **5 种主题色**：黄 / 绿 / 蓝 / 粉 / 深色
- **自动编号**：行首输入 `1.` `一、` `(1)` 后回车自动递增
- **隐藏 ≠ 删除**：✕ 仅隐藏（列表保留可唤回），列表 🗑 才真正删除
- **系统托盘**：可一键显示 / 隐藏全部便签
- **单实例保护**：防止两个进程互相覆盖数据文件
- **响应式标题栏**：窗口变窄时工具按钮自动收进「···」菜单

## 使用

直接运行 `dist/钉子便签.exe`。

数据保存在 **exe 同目录**的 `notes_data.json`，可与 exe 一起复制到任意位置使用。

### 快捷键

| 快捷键 | 功能 |
|---|---|
| `Ctrl+B` / `Ctrl+I` / `Ctrl+U` | 加粗 / 倾斜 / 下划线 |
| `Ctrl+L` | 打开便签列表 |
| `Ctrl+Z` / `Ctrl+Y` | 撤销 / 重做 |
| `Ctrl+A` | 全选 |

### 右键菜单

撤销、重做、剪切、复制、粘贴、删除、全选、便签颜色、新建、隐藏。

## 从源码运行

```bash
python sticky_notes.pyw
```

依赖仅标准库（tkinter）。托盘功能需要 `pystray` 与 `Pillow`（缺失时自动降级，不影响便签本体）：

```bash
pip install pystray pillow
```

## 打包

项目根目录的 `pinnotes.spec` 是精简打包配置，包含以下优化：

- 剔除 OpenSSL（`libcrypto`/`libssl`，约 5.6MB，便签不需要网络加密）
- 剔除 PIL 无用编解码器（`_avif` 7.5MB、`_webp`、`_imagingft` 等）
- 精简 Tcl 编码表至 5 个（保留 cp936/gbk 中文）
- `optimize=2` 去除 assert / docstring

```bash
pip install pyinstaller
pyinstaller --clean pinnotes.spec
```

产物约 **10.9MB**（未精简约 16MB）。

## 已知限制

- 无边框窗口（`overrideredirect`）不显示在任务栏 / Alt+Tab 中，请通过**托盘图标**或**便签列表**找回
- 单文件 exe 首次启动需解压，约 2–3 秒
- 第三方打包的 exe 首次运行可能触发杀毒软件提示，属正常现象
- 目前仅支持 Windows

## 版本记录

见 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

MIT
