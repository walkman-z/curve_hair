"""v0.38.0 标记重映射验证：帧编辑器加点/删点后标记必须跟着走。

问题：标记按点索引存在轮廓对象上，加点后其后索引 +1、删点后前移，
但 remap_after_insert / remap_after_delete 之前从未被调用 →
标记会落到错误的点上（转网格时锐边/缝合边跑到别的边）。

blender -b --factory-startup -P tools/test_mark_remap.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_mark_remap.txt')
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
    from curve_hair import profile_frame as PF

    # 5 点轮廓（里面有个"记号点"能追踪）
    c = bpy.data.curves.new('p', 'CURVE')
    c.dimensions = '2D'
    sp = c.splines.new('POLY')
    sp.points.add(4)
    for i, (x, y) in enumerate(((0.10, 0.00), (0.05, 0.12),
                                (-0.10, 0.06), (-0.10, -0.08), (0.06, -0.11))):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new('p', c)
    bpy.context.scene.collection.objects.link(prof)

    def pts():
        return [(round(p.co.x, 4), round(p.co.y, 4)) for p in sp.points]

    # 标 p1(seam) 和 p3(sharp)
    MK.set_marks(prof, {1}, {3})
    P(f'初始: {len(pts())} 点 {pts()}')
    P(f'初始标记: seam={sorted(MK.get_marks(prof)[0])} sharp={sorted(MK.get_marks(prof)[1])}')
    track_seam = pts()[1]
    track_sharp = pts()[3]
    P(f'追踪点: seam在{track_seam} sharp在{track_sharp}')

    # ---- 插入一个点（在第 1 点之后 → 索引 2）
    world = list(pts())
    world.insert(2, (0.02, 0.05))
    PF.write_spline(sp, world, cyclic=True)
    MK.remap_after_insert(prof, 1)      # 复现帧编辑器里的调用
    seam, sharp = MK.get_marks(prof)
    P(f'\n插入点后: {len(pts())} 点')
    P(f'标记: seam={sorted(seam)} sharp={sorted(sharp)}')
    check('插入后 seam 仍是原来那个点（索引1不变）', seam == {1}, str(sorted(seam)))
    check('插入后 sharp 索引后移为 4', sharp == {4}, str(sorted(sharp)))
    now = pts()
    check('seam 指向的坐标没变', now[1] == track_seam, f'{now[1]} vs {track_seam}')
    check('sharp 指向的坐标没变', now[4] == track_sharp, f'{now[4]} vs {track_sharp}')

    # ---- 删除一个点（索引 2 那个新加的）
    world = list(pts())
    del world[2]
    PF.write_spline(sp, world, cyclic=True)
    MK.remap_after_delete(prof, [2])
    seam, sharp = MK.get_marks(prof)
    P(f'\n删点后: {len(pts())} 点')
    P(f'标记: seam={sorted(seam)} sharp={sorted(sharp)}')
    check('删点后 seam 仍是索引1', seam == {1}, str(sorted(seam)))
    check('删点后 sharp 回到索引3', sharp == {3}, str(sorted(sharp)))
    now = pts()
    check('删点后 seam 坐标没变', now[1] == track_seam)
    check('删点后 sharp 坐标没变', now[3] == track_sharp)

    # ---- 删除被标记的点本身 → 标记应消失
    world = list(pts())
    del world[3]           # 删掉 sharp 那个点
    PF.write_spline(sp, world, cyclic=True)
    MK.remap_after_delete(prof, [3])
    seam, sharp = MK.get_marks(prof)
    P(f'\n删掉被标记点后: seam={sorted(seam)} sharp={sorted(sharp)}')
    check('删掉被标记的点 → 该标记消失', 3 not in sharp, str(sorted(sharp)))

    # ---- 一次删多个点
    MK.set_marks(prof, {1, 2}, {3})
    MK.remap_after_delete(prof, [0, 1])
    seam, sharp = MK.get_marks(prof)
    P(f'\n多删 [0,1] 后: seam={sorted(seam)} sharp={sorted(sharp)}')
    check('被删点的标记消失', 1 not in seam and 2 not in seam and 3 not in sharp,
          f'seam={sorted(seam)} sharp={sorted(sharp)}')
    check('未删点索引正确前移（原2->0）', seam == {0}, str(sorted(seam)))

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
