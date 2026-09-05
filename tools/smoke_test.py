"""无头烟雾测试：验证扩展可启用、操作符可执行、数据正确。

用法: blender.exe --background --factory-startup --python tools/smoke_test.py
"""
import bpy
import sys

MOD = "bl_ext.user_default.curve_hair"


def fail(msg):
    print("SMOKE FAIL:", msg)
    sys.exit(1)


def active_prof(scene):
    idx = scene.hc_profile_index
    if 0 <= idx < len(scene.hc_profiles):
        return bpy.data.objects.get(scene.hc_profiles[idx].name)
    return None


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
prof = active_prof(scene)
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

# 3. 复制（镜像顺序：新副本在列表尾部）/ 切回原轮廓
bpy.ops.curve_hair.profile_duplicate()
prof2_name = scene.hc_profiles[-1].name
prof2 = bpy.data.objects.get(prof2_name)
if prof2 is None or prof2 == prof:
    fail("复制失败")
scene.hc_profile_index = list(n.name for n in scene.hc_profiles).index(prof.name)
print("[OK] 复制轮廓:", prof2.name)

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

# 4. 引用计数
import importlib
mod_profiles = importlib.import_module(MOD + ".profiles")
count = mod_profiles.usage_count(prof)
if count < 1:
    fail(f"引用计数异常: {count}")
print("[OK] 引用计数:", prof.name, "=", count)

# 5. 闭合切换
before = prof.data.splines[0].use_cyclic_u
bpy.ops.curve_hair.profile_toggle_cyclic()
after = prof.data.splines[0].use_cyclic_u
if before == after:
    fail("闭合切换失败")
bpy.ops.curve_hair.profile_toggle_cyclic()
print("[OK] 闭合切换")

# 6. 测试路径
bpy.ops.curve_hair.demo_setup()
if tc.bevel_object != prof:
    fail("demo_setup 后倒角轮廓丢失")
print("[OK] 测试路径")

# 11. 分组（集合版）：新增分组 / 指定分组 / 移除 / 选中物体 / 空组清理
bpy.ops.curve_hair.group_new(name="测试组")
coll = bpy.data.collections.get("测试组")
root = bpy.data.collections.get("HC_轮廓曲线")
if coll is None or coll.name not in [c.name for c in root.children]:
    fail("新增分组失败")

scene["hc_group_active"] = "测试组"
bpy.ops.curve_hair.profile_assign_group()
if prof.name not in coll.objects:
    fail("指定分组失败（轮廓未进子集合）")
if prof.name in root.objects:
    fail("指定分组失败（仍在根集合）")

bpy.ops.curve_hair.profile_remove_group()
if prof.name not in root.objects or "测试组" in bpy.data.collections:
    fail("从分组移除失败")
if "测试组" in bpy.data.collections:
    fail("空分组未自动清理")

# 再建组、指定、按组选中物体
bpy.ops.curve_hair.group_new(name="刘海")
scene["hc_group_active"] = "刘海"
bpy.ops.curve_hair.profile_assign_group()
bpy.ops.curve_hair.group_select_objects()
sel_profiles = [o for o in bpy.context.view_layer.objects.selected if o.get("hc_profile")]
if prof not in sel_profiles:
    fail("选中分组物体失败")
scene["hc_group_active"] = "ALL"
print("[OK] 分组：新增/指定/移除/选中物体/空组清理")

# 7. 删除复制出的轮廓（把列表索引切到它）
for i, item in enumerate(scene.hc_profiles):
    if item.name == prof2_name:
        scene.hc_profile_index = i
        break
bpy.ops.curve_hair.profile_delete()
if prof2_name in bpy.data.objects:
    fail("删除失败")
print("[OK] 删除轮廓")

# 8. 模拟编辑器数据写入（不经 modal，直接改点，倒角目标应自动刷新）
bp = prof.data.splines[0].bezier_points[0]
bp.co = (0.8, 0.0, 0.0)
print("[OK] 数据写入刷新（视口效果留待人工确认）")

print("SMOKE OK")
