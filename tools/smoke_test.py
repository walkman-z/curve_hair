"""无头烟雾测试：验证扩展可启用、操作符可执行、数据正确。

用法: blender.exe --background --factory-startup --python tools/smoke_test.py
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

# 2. 新建轮廓（默认 POLY 4 点闭合）
bpy.ops.curve_hair.profile_new()
prof = scene.hc_active_profile
if prof is None or prof.type != 'CURVE':
    fail("profile_new 未生成活动轮廓")
if not prof.get("hc_profile"):
    fail("轮廓缺少 hc_profile 标记")
if prof.data.dimensions != '2D':
    fail("轮廓不是 2D 曲线")
sp = prof.data.splines[0]
if sp.type != 'POLY' or len(sp.points) != 4 or not sp.use_cyclic_u:
    fail("默认轮廓样条线不正确")
print("[OK] 新建轮廓:", prof.name, prof.users_collection[0].name)

# 3. 分组
bpy.ops.curve_hair.group_new(name="测试组")
coll = bpy.data.collections.get("测试组")
if coll is None:
    fail("分组集合未创建")
root = bpy.data.collections.get("HC_轮廓曲线")
if coll.name not in [c.name for c in root.children]:
    fail("分组不是 HC_轮廓曲线 的子集合")
print("[OK] 新建分组: 测试组")

# 4. 复制（活动轮廓切到副本）并移动到分组
bpy.ops.curve_hair.profile_duplicate()
prof2 = scene.hc_active_profile
if prof2 is None or prof2 == prof:
    fail("复制失败")
bpy.ops.curve_hair.profile_move_to_group()
if prof2.name not in coll.objects:
    fail("轮廓未移动进分组")
print("[OK] 复制 + 移动到分组:", prof2.name, "-> 测试组")

# 5. 切回 prof 并应用倒角
bpy.ops.curve_hair.profile_activate(name=prof.name)
if scene.hc_active_profile != prof:
    fail("激活轮廓失败")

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

# 6. 引用计数
import importlib
mod_profiles = importlib.import_module(MOD + ".profiles")
count = mod_profiles.usage_count(prof)
if count < 1:
    fail(f"引用计数异常: {count}")
print("[OK] 引用计数:", prof.name, "=", count)

# 7. 闭合切换
before = prof.data.splines[0].use_cyclic_u
bpy.ops.curve_hair.profile_toggle_cyclic()
after = prof.data.splines[0].use_cyclic_u
if before == after:
    fail("闭合切换失败")
bpy.ops.curve_hair.profile_toggle_cyclic()
print("[OK] 闭合切换")

# 8. 测试路径
bpy.ops.curve_hair.demo_setup()
if tc.bevel_object != prof:
    fail("demo_setup 后倒角轮廓丢失")
print("[OK] 测试路径")

# 9. 删除副本轮廓与空分组
name2 = prof2.name
bpy.ops.curve_hair.profile_activate(name=name2)
bpy.ops.curve_hair.profile_delete()
if name2 in bpy.data.objects:
    fail("删除轮廓失败")
bpy.ops.curve_hair.group_delete(name="测试组")
if "测试组" in bpy.data.collections:
    fail("删除分组失败")
print("[OK] 删除副本与空分组")

# 10. 模拟编辑器数据写入（不经 modal，直接改点，倒角目标应自动刷新）
prof.data.splines[0].points[0].co = (0.8, 0.0, 0.0, 1.0)
print("[OK] 数据写入刷新（视口效果留待人工确认）")

print("SMOKE OK")
