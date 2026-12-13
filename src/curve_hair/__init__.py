"""Curve Hair Tools 曲线头发工具

动漫头发混合建模插件（Blender 5.2 LTS）。
v0.22.0：三面板架构（轮廓曲线/发型 M/发型曲线 C），通用列表+选择+分组机制。
v0.37.0：支持热重载（bl_ext.user_default.curve_hair.hot_reload() 或 F3 搜「热重载插件」）。
"""

bl_info = {
    "name": "Curve Hair Tools 曲线头发工具",
    "author": "Curve Hair Dev",
    "version": (0, 37, 0),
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
from . import hair_sets
from . import hair_outliner
from . import mesh_tools
from . import hair_init
from . import curve_tilt
from . import reference
from . import object_snapshots
from . import reload as hotreload

# 注意：hotreload 放最后 —— 它的 unregister 只摘自己，不会误伤别的模块；
# 真正的重载顺序由 hotreload.MODULE_ORDER 控制。
_modules = (items, profiles, profile_frame, tube2, marks, hair, panel,
            hair_sets, hair_outliner, mesh_tools, hair_init, curve_tilt,
            reference, object_snapshots,
            hotreload)


def register():
    for m in _modules:
        m.register()


def unregister():
    for m in reversed(_modules):
        m.unregister()


def hot_reload():
    """在 Blender 内热重载本插件（不必重启）。

    控制台用法：
        import bl_ext.user_default.curve_hair as m; m.hot_reload()
    """
    ok, _log = hotreload.hot_reload(verbose=True)
    return ok
