"""用户测试会话：空场景 + 仅启用本插件 + 演示内容。

必须用以下方式启动（--factory-startup 保证不加载任何用户扩展）:
    blender.exe --factory-startup --python tools/session_setup.py

注意：不要把本脚本用于普通启动方式——运行时禁用用户扩展可能触发
第三方扩展（如 CleanPanels）的 unregister 崩溃。
"""
import bpy

MOD = "bl_ext.user_default.curve_hair"
bpy.ops.preferences.addon_enable(module=MOD)

# 演示：默认轮廓 + 测试路径（已应用倒角）
bpy.ops.curve_hair.profile_new()
bpy.ops.curve_hair.demo_setup()

# 自测：主场景加一个方块（隔离正常时不应出现在轮廓面板）
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(5.0, 0.0, 0.0))

# 自测：自动打开轮廓编辑面板（调用两次以验证复用路径不破坏隔离）
for area in bpy.context.screen.areas:
    if area.type != 'VIEW_3D':
        continue
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(area=area, region=region,
                                   window=bpy.context.window,
                                   screen=bpy.context.screen):
        bpy.ops.curve_hair.profile_edit_window()
        bpy.ops.curve_hair.profile_edit_window()  # 复用/聚焦路径
    break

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
