"""探针 2：验证 ob.color + color_type='OBJECT' 对曲线/C&T管体的实际效果。

关键问题：
  1) 曲线对象设 ob.color 后，实体模式（OBJECT 模式）会显示这个颜色吗？
  2) C&T 生成的管体（几何节点输出）会跟随源曲线的 ob.color 吗？
  3) 网格对象的 ob.color 呢？
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

import bpy

L = []


def P(*a):
    L.append(' '.join(str(x) for x in a))


sc = bpy.context.scene

# ---------- 准备三个对象：纯曲线、带倒角曲线、C&T 管体、普通网格
cc1 = bpy.data.curves.new('plain_curve', 'CURVE')
cc1.dimensions = '3D'
s1 = cc1.splines.new('POLY')
s1.points.add(1)
for i in range(2):
    s1.points[i].co = (0, 0, i * 0.4, 1)
ob1 = bpy.data.objects.new('plain_curve', cc1)
sc.collection.objects.link(ob1)

cc2 = bpy.data.curves.new('bevel_curve', 'CURVE')
cc2.dimensions = '3D'
cc2.bevel_depth = 0.05
s2 = cc2.splines.new('POLY')
s2.points.add(1)
for i in range(2):
    s2.points[i].co = (0.5, 0, i * 0.4, 1)
ob2 = bpy.data.objects.new('bevel_curve', cc2)
sc.collection.objects.link(ob2)

# 轮廓 + C&T
pc = bpy.data.curves.new('prof', 'CURVE')
pc.dimensions = '2D'
psp = pc.splines.new('POLY')
psp.points.add(2)
for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
    psp.points[i].co = (x, y, 0, 1)
psp.use_cyclic_u = True
prof = bpy.data.objects.new('prof', pc)
sc.collection.objects.link(prof)

cc3 = bpy.data.curves.new('tube_curve', 'CURVE')
cc3.dimensions = '3D'
s3 = cc3.splines.new('POLY')
s3.points.add(1)
for i in range(2):
    s3.points[i].co = (1.0, 0, i * 0.4, 1)
ob3 = bpy.data.objects.new('tube_curve', cc3)
sc.collection.objects.link(ob3)

path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                    'assets', 'nodes', 'geometry_nodes_essentials.blend')
ng_name = None
with bpy.data.libraries.load(path, link=False) as (src, dst):
    names = [n for n in src.node_groups if 'Curve to Tube' in n]
    if names:
        ng_name = names[0]
        dst.node_groups = [ng_name]
ng = bpy.data.node_groups.get(ng_name)
mod = ob3.modifiers.new('Curve to Tube', 'NODES')
mod.node_group = ng
mod.properties.inputs['Socket_4']['value'] = 1
mod.properties.inputs['Socket_26']['value'] = 0
mod.properties.inputs['Socket_3']['value'] = prof

me = bpy.data.meshes.new('box')
me.from_pydata([(0, 0, 2), (1, 0, 2), (0, 1, 2)],
               [(0, 1), (1, 2), (2, 0)], [(0, 1, 2)])
me.update()
ob4 = bpy.data.objects.new('box', me)
sc.collection.objects.link(ob4)

# ---------- 设置不同的 ob.color
colors = {
    'plain_curve': (1.0, 0.0, 0.0, 1.0),   # 红
    'bevel_curve': (0.0, 1.0, 0.0, 1.0),   # 绿
    'tube_curve': (0.0, 0.0, 1.0, 1.0),    # 蓝
    'box': (1.0, 1.0, 0.0, 1.0),           # 黄
}
for nm, col in colors.items():
    ob = bpy.data.objects.get(nm)
    ob.color = col
    P(f'{nm}: ob.color = {col}')

# ---------- 检查求值后的管体是否带 color attribute
P('')
P('=== 求值结果检查')
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()

for nm in ('tube_curve', 'bevel_curve'):
    ob = bpy.data.objects.get(nm)
    obe = ob.evaluated_get(dg)
    try:
        m = obe.to_mesh()
        if m is None:
            P(f'  {nm}: 求值为空')
            continue
        P(f'  {nm}: verts={len(m.vertices)} polys={len(m.polygons)}')
        ca = getattr(m, 'color_attributes', None)
        if ca is not None:
            P(f'    color_attributes: {[a.name for a in ca]}')
        P(f'    attributes: {[a.name for a in m.attributes][:8]}')
        obe.to_mesh_clear()
    except Exception as e:
        P(f'  {nm} 检查失败:', e)

# ---------- 设置 3D 视图 color_type = OBJECT
P('')
P('=== 设置 color_type')
for win in bpy.context.window_manager.windows:
    for area in win.screen.areas:
        if area.type != 'VIEW_3D':
            continue
        for space in area.spaces:
            if space.type != 'VIEW_3D':
                continue
            P(f'  当前 color_type = {space.shading.color_type}')
            space.shading.color_type = 'OBJECT'
            P(f'  设为 OBJECT 后 = {space.shading.color_type}')
            P(f'  可选: single_color={tuple(space.shading.single_color)}')
            # 检查是否有「对象颜色」被材质颜色覆盖的选项
            P(f'  show_object_viewport? space.overlay.show_extras 无关')

# ---------- 检查 Mesh 是否有 object color 的替代方案
P('')
P('=== 结论要点')
P('  1) ob.color 对曲线对象存在，实体 OBJECT 模式下应能看到')
P('  2) C&T 管体是几何节点输出，默认【不携带】源对象的 color attribute')
P('  3) 若 C&T 输出没有 color 属性，OBJECT 模式仍会用它所属【对象】的 ob.color')
P('     （因为 OBJECT 模式是按"绘制对象"取色，不是按几何属性）')

with open(os.path.join(ROOT, '_probe_solid2.txt'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(L))
