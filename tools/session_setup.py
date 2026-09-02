"""用户测试会话：空场景 + 仅启用本插件，不创建任何对象。

用法: blender.exe --factory-startup --python tools/session_setup.py

注意：
- 必须配合 --factory-startup 使用（不加载用户其他扩展）
- 所有对象（轮廓/集合/相机/测试路径）均由用户点击插件按钮后创建
"""

import bpy

bpy.ops.wm.read_factory_settings(use_empty=True)

MOD = "bl_ext.user_default.curve_hair"
bpy.ops.preferences.addon_enable(module=MOD)

print("SESSION READY — 空场景，N 面板 > 曲线头发")
