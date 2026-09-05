"""Curve Hair Tools 曲线头发工具

动漫头发混合建模插件（Blender 5.2 LTS）。
v0.5.0：轮廓曲线管理 + 当前窗口内分割轮廓编辑面板（顶视正交/局部视图）。
"""

bl_info = {
    "name": "Curve Hair Tools 曲线头发工具",
    "author": "Curve Hair Dev",
    "version": (0, 17, 0),
    "blender": (5, 2, 0),
    "location": "3D视图侧边栏 (N) > 曲线头发",
    "description": "动漫头发混合建模工具集：直线网格模板(M) + 形状曲线(C)",
    "doc_url": "",
    "category": "Modeling",
}

import importlib

from . import profiles
from . import panel

_modules = (profiles, panel)

# 支持开发期热重载
for _m in _modules:
    importlib.reload(_m)


def register():
    for m in _modules:
        m.register()


def unregister():
    for m in reversed(_modules):
        m.unregister()
