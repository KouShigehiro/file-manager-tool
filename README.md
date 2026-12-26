# File Manager

Python + Tkinter 的轻量文件管理工具：重复文件检测、缩略图预览与批量重命名。

## 功能

- **重复文件检测**：按 MD5 哈希比对，图片显示缩略图，支持批量删除
- **批量重命名**：以 `0000-1000` 数字前缀批量改名，保留原扩展名
- 多线程扫描，Tkinter 原生界面

## 结构

| 文件 | 说明 |
| --- | --- |
| `file_manager.py` | 主程序：去重扫描页与批量重命名页 |
| `FileManager.spec` | PyInstaller 打包配置 |
| `build.bat` | 一键打包为单文件 EXE |

## 环境要求

- Python 3.10+
- Pillow

## 运行

```bash
pip install pillow
python file_manager.py
```

## 打包

```bash
.\build.bat
```

## 许可

Copyright © 2026 Kou Shigehiro. 保留所有权利。
