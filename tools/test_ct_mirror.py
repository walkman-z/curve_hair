"""v0.30.0 用户实际配置回归：Curve to Tube + Mirror(X)（镜像在管型之后）。

用真实文件 D:/tmp/curve.blend 里的 C&T 曲线，加上 X 轴镜像，
验证每条被标记的纵边都真的被标记、且没有横向边误标。

blender -b "D:/tmp/curve.blend" --factory-startup -P tools/test_ct_mirror.py
"""
import collections
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_ct_mirror.txt')
L = []
ok = [0]
fail = [0]


def P(*a):
    s = ' '.join(str(x) for x in a)
    print(s)
    L.append(s)


def check(name, cond, extra=''):
    if cond:
        ok[0] += 1
        P('PASS', name, extra)
    else:
        fail[0] += 1
        P('FAIL', name, extra)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import marks as MK

    src = None
    for ob in bpy.data.objects:
        if ob.type == 'CURVE' and MK.c2t_modifier(ob) is not None:
            src = ob
            break
    check('找到 C&T 曲线', src is not None, src.name if src else '')
    if src is None:
        return
    mod = MK.c2t_modifier(src)
    prof = MK.profile_object_of(mod)
    n = MK.ring_n_of(mod)
    P(f'曲线 {src.name} | 轮廓 {prof.name} | N={n}')
    P('原始修改器:', [(m.name, m.type) for m in src.modifiers])

    # 加 Mirror(X) —— 用户配置：镜像在 C&T 之后
    mir = src.modifiers.new('Mirror', 'MIRROR')
    mir.use_axis[0] = True
    mir.use_axis[1] = False
    mir.use_axis[2] = False
    P('加镜像后:', [(m.name, m.type) for m in src.modifiers])
    check('镜像排在 C&T 之后', 
          [m.type for m in src.modifiers] == ['NODES', 'MIRROR'],
          str([m.type for m in src.modifiers]))

    # 标记 3 个点全覆盖（避免"漏标"是因为没标）
    MK.set_marks(prof, {0, 1}, {2})
    bpy.context.view_layer.objects.active = src
    src.select_set(True)
    res = bpy.ops.curve_hair.c2t_bake_marked()
    check('算子 FINISHED', res == {'FINISHED'}, str(res))
    tgt = bpy.context.view_layer.objects.active
    me = tgt.data
    P(f'网格 {tgt.name} | 顶点 {len(me.vertices)} 边 {len(me.edges)}')

    vmap = MK._uv_vertex_map(me)
    truth = MK._uv_vertical_edges(me, vmap)
    P(f'UV 纵边真值 {len(truth)} 条，按列 '
      f'{dict(sorted(collections.Counter(round(v*n) % n for _e, v in truth).items()))}')
    check('UV 能识别出纵边', len(truth) > 0, str(len(truth)))

    # 镜像后边数应该是原边数的两倍左右（两半都有）
    allv = collections.Counter()
    for e, v in truth:
        allv[v] += 1
    P(f'各 V 值的边数: {dict(allv)}')
    check('每个 V 值都有成对的边（镜像两半都在）',
          all(c % 2 == 0 for c in allv.values()),
          str(dict(allv)))

    # 所有纵边都应该被标记（标记了全部 3 个点）
    vset = {e.index for e, _v in truth}
    marked = {e.index for e in me.edges if e.use_edge_sharp or e.use_seam}
    missed = vset - marked
    P(f'纵边 {len(vset)} 条，已标 {len(vset & marked)} 条，漏 {len(missed)} 条')
    check('所有纵边都被标记（镜像两半都覆盖）', len(missed) == 0,
          f'漏 {len(missed)} 条')

    # 不应有横向边被标记
    bad = [e for e in me.edges
           if (e.use_edge_sharp or e.use_seam) and e.index not in vset]
    check('没有横向边被误标', len(bad) == 0, f'误标 {len(bad)} 条')

    # 三类标记各自齐全
    n_sharp = sum(1 for e in me.edges if e.use_edge_sharp)
    n_seam = sum(1 for e in me.edges if e.use_seam)
    P(f'锐边 {n_sharp} 条 / 缝合边 {n_seam} 条')
    check('锐边数量 = 一列的全部纵边', n_sharp == allv[1.0], f'{n_sharp} vs {allv[1.0]}')
    check('缝合边 = 两列 (点0+点1)', n_seam == allv[0.4263] + allv[0.6148],
          f'{n_seam} vs {allv[0.4263] + allv[0.6148]}')

    # 面是平滑着色
    check('所有面平滑着色',
          all(p.use_smooth for p in me.polygons),
          f'{sum(1 for p in me.polygons if p.use_smooth)}/{len(me.polygons)}')

    curve_hair.unregister()


try:
    main()
except Exception as e:
    import traceback
    P('EXCEPTION', repr(e))
    P(traceback.format_exc())
finally:
    P('')
    P(f'RESULT {ok[0]} passed, {fail[0]} failed')
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
