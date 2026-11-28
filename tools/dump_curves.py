"""把当前 .blend 里所有曲线对象的详细状态写到文件，供排查网格偏移。

用法（Blender 的 Python Console 里粘贴执行）：
    exec(open(r"D:\\DEEPSEEK\\曲线头发插件\\tools\\dump_curves.py").read())
结果写到 D:\\DEEPSEEK\\曲线头发插件\\_curves_dump.txt
"""
import bpy
import math

OUT = r'D:\DEEPSEEK\曲线头发插件\_curves_dump.txt'
L = []


def P(*a):
    L.append(' '.join(str(x) for x in a))


P('=== Blender', bpy.app.version_string, '| 对象总数:', len(bpy.data.objects))
P('')

for ob in bpy.data.objects:
    if ob.type != 'CURVE':
        continue
    c = ob.data
    P('---- 曲线对象:', ob.name)
    P('  是否本插件管型:', bool(ob.get('hc2_tube')))
    P('  位置:', tuple(round(v, 4) for v in ob.location),
      '| 旋转:', tuple(round(math.degrees(v), 2) for v in ob.rotation_euler),
      '| 缩放:', tuple(round(v, 4) for v in ob.scale))
    P('  父级:', ob.parent.name if ob.parent else None)
    P('  dimensions:', getattr(c, 'dimensions', 'n/a'))
    P('  修改器:', [(m.name, m.type, getattr(m, 'node_group', None) and m.node_group.name)
                    for m in ob.modifiers])
    P('  倒角: mode=%s object=%s' % (getattr(c, 'bevel_mode', None),
                                     getattr(c, 'bevel_object', None) and c.bevel_object.name))
    P('  splines:', len(c.splines))
    for si, sp in enumerate(c.splines):
        pts = sp.bezier_points if sp.type == 'BEZIER' else sp.points
        P(f'    [{si}] type={sp.type} cyclic={sp.use_cyclic_u} 点数={len(pts)}'
          f' order={"-" if sp.type != "NURBS" else sp.order_u}'
          f' endpoint={"-" if sp.type != "NURBS" else sp.use_endpoint_u}'
          f' res_u={sp.resolution_u}')
        for i in range(min(3, len(pts))):
            p = pts[i]
            co = p.co
            P(f'        pt{i}: co=({co.x:.4f},{co.y:.4f},{co.z:.4f})'
              f' r={getattr(p, "radius", 1.0):.3f} tilt={math.degrees(getattr(p, "tilt", 0.0)):.1f}°')
        if len(pts) > 3:
            p = pts[-1]
            co = p.co
            P(f'        pt末: co=({co.x:.4f},{co.y:.4f},{co.z:.4f})')
        # 用 Blender 求值这条 spline（临时对象、无修改器）看首尾
        tmp = bpy.data.objects.new('__probe', c)
        bpy.context.scene.collection.objects.link(tmp)
        try:
            dg = bpy.context.evaluated_depsgraph_get()
            me = tmp.evaluated_get(dg).to_mesh()
            if me and me.vertices:
                P(f'        求值: {len(me.vertices)} 顶点, {len(me.edges)} 边')
            tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()).to_mesh_clear()
        except Exception as e:
            P('        求值失败:', repr(e)[:80])
        finally:
            bpy.data.objects.remove(tmp, do_unlink=True)
    # 插件的子网格
    child_name = ob.get('hc2_mesh')
    if child_name:
        ch = bpy.data.objects.get(child_name)
        if ch:
            P('  子网格:', ch.name, '| 顶点:', len(ch.data.vertices),
              '| 世界位置:', tuple(round(v, 3) for v in ch.matrix_world.translation))
            if ch.data.vertices:
                v0 = ch.matrix_world @ ch.data.vertices[0].co
                P('    子网格首顶点世界:', tuple(round(v, 4) for v in v0))
        else:
            P('  子网格:', child_name, '（已丢失）')
    P('')

with open(OUT, 'w', encoding='utf-8') as f:
    f.write('\n'.join(L))
print('DUMP_DONE ->', OUT, len(L), '行')
