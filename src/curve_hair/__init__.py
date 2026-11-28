"""Curve Hair Tools 曲线头发工具

动漫头发混合建模插件（Blender 5.2 LTS）。
v0.22.0：三面板架构（轮廓曲线/发型 M/发型曲线 C），通用列表+选择+分组机制。
"""

bl_info = {
    "name": "Curve Hair Tools 曲线头发工具",
    "author": "Curve Hair Dev",
    "version": (0, 23, 1),
    "blender": (5, 2, 0),
    "location": "3D视图侧边栏 (N) > 曲线头发",
    "description": "动漫头发混合建模工具集：直线网格模板(M) + 形状曲线(C)",
    "doc_url": "",
    "category": "Modeling",
}

import importlib

from . import items
from . import profiles
from . import profile_frame
from . import tube2
from . import marks
from . import hair
from . import panel

_modules = (items, profiles, profile_frame, tube2, marks, hair, panel)

# 支持开发期热重载
for _m in _modules:
    importlib.reload(_m)


def register():
    for m in _modules:
        m.register()


def unregister():
    for m in reversed(_modules):
        m.unregister()
