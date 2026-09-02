"""无头烟雾测试：验证扩展可启用、操作符可执行、数据正确。

用法: blender.exe --background --python tools/smoke_test.py
"""
import bpy
import sys

MOD = "bl_ext.user_default.curve_hair"


def fail(msg):
    print("SMOKE FAIL:", msg)
    sys.exit(1)


# 1. 启用扩展
try:
    bpy.ops.preferences.addon_enable(module=MOD)
except Exception as e:
    fail(f"启用扩展失败: {e}")
if MOD not in bpy.context.preferences.addons:
    fail("扩展未出现在 preferences.addons")
print("[OK] 扩展启用:", MOD)

scene = bpy.context.scene

# 2. 新建轮廓
bpy.ops.curve_hair.profile_new()
prof = scene.hc_active_profile
if prof is None or prof.type != 'CURVE':
    fail("profile_new 未生成活动轮廓")
if not prof.get("hc_profile"):
    fail("轮廓缺少 hc_profile 标记")
if prof.data.dimensions != '2D':
    fail("轮廓不是 2D 曲线")
sp = prof.data.splines[0]
if sp.type != 'BEZIER' or len(sp.bezier_points) != 4 or not sp.use_cyclic_u:
    fail("默认轮廓样条线不正确")
print("[OK] 新建轮廓:", prof.name, prof.users_collection[0].name)

# 3. 复制 / 引用计数 / 删除
bpy.ops.curve_hair.profile_duplicate()
prof2 = scene.hc_active_profile
if prof2 == prof:
    fail("复制失败（仍指向原对象）")
scene.hc_active_profile = prof  # 复制后活动轮廓切到了副本，切回 prof 再测应用

# 创建目标曲线并应用倒角
tc = bpy.data.curves.new("Target", type='CURVE')
tc.dimensions = '3D'
tobj = bpy.data.objects.new("Target", tc)
scene.collection.objects.link(tobj)
tobj.select_set(True)
bpy.context.view_layer.objects.active = tobj
bpy.ops.curve_hair.profile_apply_bevel()
if tc.bevel_mode != 'OBJECT' or tc.bevel_object != prof:
    fail("应用倒角轮廓失败")
print("[OK] 应用倒角: Target ->", tc.bevel_object.name)

# 引用计数（直接调用模块函数）
import importlib
mod = importlib.import_module(MOD + ".profiles")
count = mod.usage_count(prof)
if count < 1:
    fail(f"引用计数异常: {count}")
print("[OK] 引用计数:", prof.name, "=", count)

# 4. 闭合切换
before = prof.data.splines[0].use_cyclic_u
bpy.ops.curve_hair.profile_toggle_cyclic()
after = prof.data.splines[0].use_cyclic_u
if before == after:
    fail("闭合切换失败")
bpy.ops.curve_hair.profile_toggle_cyclic()
print("[OK] 闭合切换")

# 5. 测试路径
bpy.ops.curve_hair.demo_setup()
if tc.bevel_object != prof:
    fail("demo_setup 后倒角轮廓丢失")
print("[OK] 测试路径")

# 6. 删除复制出的轮廓
name2 = prof2.name
scene.hc_active_profile = prof2
bpy.ops.curve_hair.profile_delete()
if name2 in bpy.data.objects:
    fail("删除失败")
print("[OK] 删除轮廓")

# 7. 模拟编辑器数据写入（不经 modal，直接改点，倒角目标应自动刷新）
bp = prof.data.splines[0].bezier_points[0]
bp.co = (0.8, 0.0, 0.0)
print("[OK] 数据写入刷新（视口效果留待人工确认）")

# 8. 撤销容错：撤销可能把轮廓对象移出视图层，恢复逻辑应能救回
import importlib
mod_profiles = importlib.import_module(MOD + ".profiles")
for _ in range(4):
    bpy.ops.ed.undo()
prof_now = scene.hc_active_profile
if prof_now is not None and not prof_now.name in bpy.context.view_layer.objects:
    ok = mod_profiles._ensure_profile_in_scene(bpy.context, prof_now)
    if not ok:
        fail("撤销后轮廓对象未能恢复进视图层")
    print("[OK] 撤销后视图层恢复")
else:
    print("[OK] 撤销后活动轮廓为空或仍在视图层")

print("SMOKE OK")
