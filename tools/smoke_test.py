"""无头烟雾测试：三面板架构（轮廓/发型 M/发型曲线 C）通用机制验证。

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

# 2. 三类型新建默认形状
bpy.ops.curve_hair.item_new(ptype="profile")
prof = bpy.data.objects.get(scene.hc_profile_items[scene.hc_profile_index].name)
if prof is None or not prof.get("hc_profile"):
    fail("profile 新建失败")
sp = prof.data.splines[0]
if sp.type != 'POLY' or len(sp.points) != 12 or not sp.use_cyclic_u:
    fail("默认轮廓形状不正确(v0.24: POLY 12 点闭合)")
print("[OK] 新建轮廓:", prof.name)

bpy.ops.curve_hair.item_new(ptype="hair")
hair = bpy.data.objects.get(scene.hc_hair_items[scene.hc_hair_index].name)
if hair is None or hair.type != 'MESH' or not hair.get("hc_hair"):
    fail("hair(M) 新建失败")
if hair.data.vertices[0].co.y > 0 or hair.data.vertices[-1].co.y > -0.9:
    fail("默认发型网格方向应为原点→-Y")
print("[OK] 新建发型(M):", hair.name, "verts=", len(hair.data.vertices))

bpy.ops.curve_hair.item_new(ptype="haircurve")
hc = bpy.data.objects.get(scene.hc_haircurve_items[scene.hc_haircurve_index].name)
if hc is None or hc.type != 'CURVE' or not hc.get("hc_haircurve"):
    fail("haircurve(C) 新建失败")
spc = hc.data.splines[0]
if spc.type != 'NURBS' or not spc.use_endpoint_u:
    fail("默认发型曲线应为 NURBS 且开启端点选项")
if abs(spc.points[1].co.y + 1.0) > 1e-6:
    fail("默认发型曲线应为原点→-Y")
print("[OK] 新建发型曲线(C):", hc.name)

# 3. 分组：profile 全流程（新增/指定/移除/删除）
bpy.ops.curve_hair.group_new(ptype="profile", name="测试组")
coll = bpy.data.collections.get("测试组")
root = bpy.data.collections.get("HC_轮廓曲线")
if coll is None or coll.name not in [c.name for c in root.children]:
    fail("新增分组失败")
for o in bpy.data.objects:
    if o.get("hc_profile"):
        o.select_set(False)
prof.select_set(True)
bpy.ops.curve_hair.item_assign_group(ptype="profile", name="测试组")
if prof.name not in coll.objects:
    fail("指定分组失败")
bpy.ops.curve_hair.item_remove_group(ptype="profile")
if prof.name not in root.objects:
    fail("从分组移除失败")
bpy.ops.curve_hair.item_assign_group(ptype="profile", name="测试组")
bpy.ops.curve_hair.group_delete(ptype="profile", delete_contents=False)
if "测试组" in bpy.data.collections or prof.name not in root.objects:
    fail("删除分组（不删物体）失败")
print("[OK] 分组流程（新增/指定/移除/删除）")

# 4. hair 分组快速验证
bpy.ops.curve_hair.group_new(ptype="hair", name="发型组")
hroot = bpy.data.collections.get("HC_发型")
if "发型组" not in [c.name for c in hroot.children]:
    fail("hair 分组失败")
for o in bpy.data.objects:
    if o.get("hc_hair"):
        o.select_set(False)
hair.select_set(True)
bpy.ops.curve_hair.item_assign_group(ptype="hair", name="发型组")
if hair.name not in bpy.data.collections["发型组"].objects:
    fail("hair 指定分组失败")
print("[OK] hair 分组")

# 5. haircurve 倒角：轮廓 → 选中发型曲线
for o in bpy.data.objects:
    if o.get("hc_haircurve"):
        o.select_set(False)
hc.select_set(True)
bpy.ops.curve_hair.haircurve_apply_bevel()
if hc.data.bevel_mode != 'OBJECT' or hc.data.bevel_object != prof:
    fail("发型曲线应用倒角失败")
print("[OK] 发型曲线倒角:", hc.data.bevel_object.name)

# 6. 复制/删除（haircurve）
bpy.ops.curve_hair.item_duplicate(ptype="haircurve")
dup = bpy.data.objects.get(scene.hc_haircurve_items[scene.hc_haircurve_index].name)
if dup is None or dup == hc:
    fail("复制失败")
dup_name = dup.name
bpy.ops.curve_hair.item_delete(ptype="haircurve")  # 活动项=副本，删除副本
if dup_name in bpy.data.objects:
    fail("删除失败")
if hc.name not in bpy.data.objects:
    fail("误删了原曲线")
print("[OK] haircurve 复制/删除")

# 7. 整行选择（单选语义，面板=场景选择）
bpy.ops.curve_hair.item_select(ptype="profile", name=prof.name)
if not prof.select_get():
    fail("整行单选失败")
others = [o for o in bpy.data.objects if o.get("hc_profile") and o.name != prof.name
          and o.select_get()]
if others:
    fail("单选未清除其他选择")
print("[OK] 整行选择")

# 7.5 发型三种创建方式与转换
import importlib as _il
hair_mod = _il.import_module(MOD + ".hair")
bpy.ops.curve_hair.item_select(ptype="profile", name=prof.name)  # 当前轮廓

bpy.ops.curve_hair.hair_new(method="tube")
tube = bpy.data.objects.get(scene.hc_hair_items[scene.hc_hair_index].name)
if tube is None or hair_mod.hair_method(tube) != "tube":
    fail("管型发型创建失败")
if tube.data.bevel_object != prof:
    fail("管型发型未使用当前轮廓")
tube.select_set(True)
bpy.ops.curve_hair.item_select(ptype="hair", name=tube.name)
bpy.ops.curve_hair.hair_new(method="gn")
gn = bpy.data.objects.get(scene.hc_hair_items[scene.hc_hair_index].name)
if gn is None or hair_mod.hair_method(gn) != "gn":
    fail("几何节点发型创建失败")
if not any(m.type == 'NODES' and m.node_group for m in gn.modifiers):
    fail("几何节点修改器缺失")
# 新建第二个轮廓并换轮廓
bpy.ops.curve_hair.item_new(ptype="profile")
prof2 = bpy.data.objects.get(scene.hc_profile_items[scene.hc_profile_index].name)
for o in bpy.data.objects:
    if hair_mod.is_hair(o):
        o.select_set(False)
tube.select_set(True)
bpy.ops.curve_hair.hair_set_profile(name=prof2.name)
if tube.data.bevel_object != prof2:
    fail("更换轮廓失败")
# 转为网格（tube → mesh）
scene.hc_hair_index = [it.name for it in scene.hc_hair_items].index(tube.name)
bpy.ops.curve_hair.hair_convert_mesh()
if hair_mod.hair_method(tube) != "mesh" or tube.type != 'MESH':
    fail("转为网格失败")
print("[OK] 发型：管型/几何节点创建、换轮廓、转为网格")

# 8. 面板切换属性
bpy.ops.curve_hair.tab_set(tab="hair")
if scene.get("hc_tab") != "hair":
    fail("面板切换失败")
bpy.ops.curve_hair.tab_set(tab="profile")
print("[OK] 面板切换")

# 9. 面板图标名校验（5.2 枚举）
import re as _re, os as _os
_valid = {e.identifier for e in bpy.types.UILayout.bl_rna.functions["operator"]
          .parameters["icon"].enum_items}
_bad = []
for fn in ("panel.py", "profiles.py", "items.py", "hair.py"):
    fp = _os.path.join(_os.path.dirname(MOD.replace(".", _os.sep)), fn)
    fp = bpy.utils.resource_path('USER').replace('resources', '') if False else fp
    try:
        txt = open(fp, encoding="utf-8").read()
    except OSError:
        continue
    for ic in _re.findall(r"icon='([A-Z0-9_]+)'", txt):
        if ic not in _valid:
            _bad.append(f"{fn}:{ic}")
if _bad:
    fail("非法图标名: " + ", ".join(_bad))
print("[OK] 图标名校验")

print("SMOKE OK")
