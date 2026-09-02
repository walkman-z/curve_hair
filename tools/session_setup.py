"""用户测试会话：空场景 + 仅启用本插件 + 演示内容。

用法: blender.exe --python tools/session_setup.py
注意：本会话基于出厂设置（不加载用户其他扩展），请勿点击“保存偏好设置”。
"""
import bpy

bpy.ops.wm.read_factory_settings(use_empty=True)

MOD = "bl_ext.user_default.curve_hair"
bpy.ops.preferences.addon_enable(module=MOD)

# 演示：默认轮廓 + 测试路径（已应用倒角）
bpy.ops.curve_hair.profile_new()
bpy.ops.curve_hair.demo_setup()

# 视口显示与取景
for area in bpy.context.screen.areas:
    if area.type != 'VIEW_3D':
        continue
    for space in area.spaces:
        if space.type != 'VIEW_3D':
            continue
        space.shading.type = 'SOLID'
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with bpy.context.temp_override(area=area, region=region):
            bpy.ops.view3d.view_all(center=False)

print("SESSION READY — 打开 N 面板 > 曲线头发 > 轮廓曲线")
