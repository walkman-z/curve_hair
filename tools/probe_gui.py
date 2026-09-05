"""GUI 探针：验证选择状态与事件触发（后台模式行为不同，必须在 GUI 跑）。"""
import bpy

sc = bpy.context.scene
for n in ("C1", "C2"):
    c = bpy.data.curves.new(n, "CURVE")
    o = bpy.data.objects.new(n, c)
    sc.collection.objects.link(o)
bpy.context.view_layer.update()
c1 = bpy.data.objects["C1"]
c2 = bpy.data.objects["C2"]

# depsgraph 触发计数（验证 GUI 下选择变化是否有事件）
hits = {"n": 0}
def _h(scene, deps):
    hits["n"] += 1
bpy.app.handlers.depsgraph_update_post.append(_h)

def P(tag, *a):
    print("PROBE::%s %s" % (tag, " ".join(str(x) for x in a)))

P("base", c1.select_get(), c2.select_get(), "dg_hits=", hits["n"])

# A. 选中两条 → 本地隐藏 C1（H 键等价）：选择是否保留
c1.select_set(True); c2.select_set(True); sc.frame_set(sc.frame_current)
P("A1_both_selected", c1.select_get(), c2.select_get(), "dg_hits=", hits["n"])
c1.hide_set(True); sc.frame_set(sc.frame_current)
P("A2_after_local_hide", c1.select_get(), c2.select_get(), "dg_hits=", hits["n"])

# B. 对隐藏物体 select_set：能否持有
c1.select_set(True); sc.frame_set(sc.frame_current)
P("B1_select_hidden", c1.select_get(), "dg_hits=", hits["n"])
c1.select_set(False)
c1.hide_set(False)

# C. 全局隐藏（显示器图标）
c1.hide_viewport = True
c1.select_set(True); sc.frame_set(sc.frame_current)
P("C1_global_hidden", c1.select_get(), "dg_hits=", hits["n"])
c1.hide_viewport = False

# D. GUI 下纯选择变化是否触发 depsgraph（C2 切换两次）
base_hits = hits["n"]
c2.select_set(False); sc.frame_set(sc.frame_current)
after1 = hits["n"]
c2.select_set(True); sc.frame_set(sc.frame_current)
after2 = hits["n"]
P("D_selection_events", "before=", base_hits, "after_off=", after1, "after_on=", after2)

print("PROBE::DONE")
