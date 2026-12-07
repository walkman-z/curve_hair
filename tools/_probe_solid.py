"""探针：实体模式下能否按分组给曲线/网格上不同颜色。

实体模式（Solid）的颜色来源由 View3D space 的 shading.color_type 决定：
  'MATERIAL' / 'OBJECT' / 'ATTRIBUTE' / 'SINGLE' / 'RANDOM' / 'TEXTURE'
分别测试哪些对「曲线对象」和「C&T 生成的管体」有效。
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

# ---------- 1) 实体模式颜色选项
P('=== 1) shading.color_type 可选值')
try:
    items = bpy.types.View3DShading.bl_rna.properties['color_type'].enum_items
    P('  ' + ', '.join(f'{i.identifier}={i.name}' for i in items))
except Exception as e:
    P('  读取失败:', e)

# ---------- 2) 对象颜色属性是否存在于曲线/网格
P('')
P('=== 2) ob.color 属性')
cc = bpy.data.curves.new('c', 'CURVE')
cc.dimensions = '3D'
sp = cc.splines.new('POLY')
sp.points.add(1)
for i in range(2):
    sp.points[i].co = (0.5, 0, i * 0.4, 1)
cv = bpy.data.objects.new('c', cc)
sc.collection.objects.link(cv)

me = bpy.data.meshes.new('m')
me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1), (1, 2), (2, 0)], [])
me.update()
mo = bpy.data.objects.new('m', me)
sc.collection.objects.link(mo)

for ob in (cv, mo):
    P(f'  {ob.name}({ob.type}) ob.color = {tuple(round(x,3) for x in ob.color)}')

P('')
P('=== 3) 材质 viewport display color')
mat = bpy.data.materials.new('probe_mat')
P('  新建材质 diffuse_color =', tuple(round(x, 3) for x in mat.diffuse_color))
mat.diffuse_color = (1.0, 0.2, 0.2, 1.0)
P('  设置后 =', tuple(round(x, 3) for x in mat.diffuse_color))
mo.data.materials.append(mat)
P('  网格材质数:', len(mo.data.materials))
cv.data.materials.append(mat)
P('  曲线材质数:', len(cv.data.materials))

P('')
P('=== 4) 曲线在实体模式下的着色机制')
# 曲线本身没有面，靠 bevel/geometry 生成面。检查是否有 object color 支持
P('  曲线 data 有 color 属性?', hasattr(cc, 'color'))
P('  曲线样条 use_smooth?', hasattr(sp, 'use_smooth'))

# ---------- 5) 属性（Attribute）方式：加 color attribute
P('')
P('=== 5) color attribute 方式')
try:
    ca = me.color_attributes.new('hc_group_color', 'BYTE_COLOR', 'POINT')
    P('  网格创建 color attribute OK:', ca.name, ca.domain, ca.data_type)
    for i in range(len(ca.data)):
        ca.data[i].color = (0.2, 0.4, 1.0, 1.0)
    P('  写入颜色 OK')
except Exception as e:
    P('  网格 color attribute 失败:', type(e).__name__, e)

try:
    ca2 = cc.color_attributes.new('hc_group_color', 'BYTE_COLOR', 'POINT')
    P('  曲线创建 color attribute OK:', ca2.name)
except Exception as e:
    P('  曲线 color attribute 失败:', type(e).__name__, e)

# ---------- 6) 找到 3D 视图 space，检查能否设定
P('')
P('=== 6) 3D 视图 shading 设置可达性')
found = 0
for win in bpy.context.window_manager.windows:
    for area in win.screen.areas:
        if area.type == 'VIEW_3D':
            for space in area.spaces:
                if space.type == 'VIEW_3D':
                    found += 1
                    P(f'  space found: color_type={space.shading.color_type} '
                      f'single_color={tuple(round(x,2) for x in space.shading.single_color)}')
P('  3D 视图数量:', found)
P('  （--background 下通常为 0；真实 UI 里可用 space.shading.color_type 设置）')

# ---------- 7) 检查 Curve 的 object color 是否影响视口显示（无法在后台验证渲染）
P('')
P('=== 7) 说明')
P('  实体模式的颜色来源是【全局】的 shading.color_type，不是逐对象设置。')
P('  可用的逐对象颜色有两条路：')
P('    A) ob.color + shading.color_type = OBJECT')
P('    B) 材质 diffuse_color + shading.color_type = MATERIAL')
P('  两条都是全局切换，会影响场景里所有对象，不只是插件管理的。')

with open(os.path.join(ROOT, '_probe_solid.txt'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(L))
