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

# 11. 分组（集合版）：新增/指定/移除/删除分组
bpy.ops.curve_hair.group_new(name="测试组")
coll = bpy.data.collections.get("测试组")
root = bpy.data.collections.get("HC_轮廓曲线")
if coll is None or coll.name not in [c.name for c in root.children]:
    fail("新增分组失败")

# 指定分组（按名称，来自菜单选择）：物体移入子集合
scene["hc_group_active"] = "ALL"  # 即使显示全部也应可用
for o in bpy.data.objects:
    if o.get("hc_profile"):
        o["hc_selected"] = False
        o.select_set(False)
prof["hc_selected"] = True
prof.select_set(True)
bpy.ops.curve_hair.profile_assign_group(name="测试组")
if prof.name not in coll.objects:
    fail("指定分组失败（轮廓未进子集合）")
if prof.name in root.objects:
    fail("指定分组失败（仍在根集合）")

# 从分组移除：回到根集合；空分组保留（不自动删除）
bpy.ops.curve_hair.profile_remove_group()
if prof.name not in root.objects or prof.name in coll.objects:
    fail("从分组移除失败")
if "测试组" not in bpy.data.collections:
    fail("空分组被意外删除")

# 删除分组（不删物体）：物体回到根集合，子集合删除，复选框记忆关闭
scene["hc_group_active"] = "测试组"
bpy.ops.curve_hair.profile_assign_group(name="测试组")
bpy.ops.curve_hair.group_delete(delete_contents=False)
if "测试组" in bpy.data.collections:
    fail("删除分组失败")
if prof.name not in root.objects:
    fail("删除分组时物体丢失（应移回根集合）")
if scene.get("hc_group_del_contents", False):
    fail("复选框记忆失败")

# 删除分组（连同物体）：副本轮廓入组后整组删除
bpy.ops.curve_hair.group_new(name="临时组")
bpy.ops.curve_hair.profile_duplicate()
prof2 = active_prof(scene)
for o in bpy.data.objects:
    if o.get("hc_profile"):
        o["hc_selected"] = False
        o.select_set(False)
prof2["hc_selected"] = True
prof2.select_set(True)
bpy.ops.curve_hair.profile_assign_group(name="临时组")
scene["hc_group_active"] = "临时组"
name_dup = prof2.name
bpy.ops.curve_hair.group_delete(delete_contents=True)
if "临时组" in bpy.data.collections:
    fail("删除分组（含物体）失败")
if name_dup in bpy.data.objects:
    fail("组内物体未被删除")
scene["hc_group_active"] = "ALL"
print("[OK] 分组：新增/指定/移除/删除(含/不含物体)/复选框记忆")

# 12. 整行选择（后台无修饰键 → 单选语义）：唯一选中
bpy.ops.curve_hair.profile_select(name=prof.name)
if not prof.get("hc_selected", False):
    fail("整行单选失败")
others = [o for o in bpy.data.objects if o.get("hc_profile") and o.name != prof.name
          and o.get("hc_selected", False)]
if others:
    fail("单选未清除其他选择")
if scene.hc_profile_index != [it.name for it in scene.hc_profiles].index(prof.name):
    fail("编辑目标索引未同步")
print("[OK] 整行选择：单选/清他选/索引同步")

print("SMOKE OK")
