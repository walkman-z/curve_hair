"""v0.68.0 marks.py 修复回归测试。

覆盖：
  1) 默认「只看网格」模式下批量烘焙隐藏曲线不崩溃
  2) Shift+D 复制曲线后 UID 去重、绝不覆写原曲线网格 / 用户同名网格
  3) CANCELLED 时恢复 hide_viewport；前置修改器报错不偷偷关闭用户修改器
  4) 顶点组应用 solve_by_index 置换；Mirror merge 后顶点组仍完整且映射正确
  5) c2t_modifier 不把 Smooth by Angle 误判成 Curve to Tube
  6) 空网格早退不泄漏孤儿 mesh；_draw_log 默认不写盘

blender -b --factory-startup -P tools/test_marks_fixes.py
"""
import collections
import os
import sys
import tempfile

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_marks_fixes.txt')

L = []
ok = [0]
fail = [0]
_C2T = [None]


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


def load_c2t():
    import bpy
    if _C2T[0] is not None and _C2T[0].name in bpy.data.node_groups:
        return _C2T[0]
    path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                        'assets', 'nodes', 'geometry_nodes_essentials.blend')
    name = None
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        names = [n for n in src.node_groups if 'Curve to Tube' in n]
        if names:
            name = names[0]
            dst.node_groups = [name]
    ng = bpy.data.node_groups.get(name)
    _C2T[0] = ng
    return ng


def make_prof(tag, pts=None):
    import bpy
    sc = bpy.context.scene
    pts = pts or [(-0.1, 0.1), (0.1, 0.1), (0.0, -0.1)]
    pc = bpy.data.curves.new(f'prof_{tag}', 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(len(pts) - 1)
    for i, (x, y) in enumerate(pts):
        sp.points[i].co = (x, y, 0, 1)
    sp.use_cyclic_u = True
    prof = bpy.data.objects.new(f'prof_{tag}', pc)
    sc.collection.objects.link(prof)
    return prof


def make_hair(tag, pts, prof, caps=False, mirror=False,
              merge=True, threshold=0.5):
    import bpy
    sc = bpy.context.scene
    hc = bpy.data.curves.new(f'hair_{tag}', 'CURVE')
    hc.dimensions = '3D'
    hs = hc.splines.new('POLY')
    hs.points.add(len(pts) - 1)
    for i, (x, z) in enumerate(pts):
        hs.points[i].co = (x, 0, z, 1)
    hair = bpy.data.objects.new(f'hair_{tag}', hc)
    sc.collection.objects.link(hair)

    ng = load_c2t()
    m = hair.modifiers.new('Curve to Tube', 'NODES')
    m.node_group = ng
    m.properties.inputs.Socket_4.value = 'Custom'
    m.properties.inputs.Socket_26.value = 'Object'
    m.properties.inputs.Socket_3.value = prof
    m.properties.inputs.Socket_39.value = caps
    if mirror:
        mm = hair.modifiers.new('Mirror', 'MIRROR')
        mm.use_axis[0] = True
        mm.use_axis[1] = False
        mm.use_axis[2] = False
        mm.use_mirror_merge = merge
        mm.merge_threshold = threshold
    return hair


def bake(obj):
    import bpy
    bpy.ops.object.select_all(action='DESELECT')
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    try:
        return bpy.ops.curve_hair.c2t_bake_marked('EXEC_DEFAULT')
    except Exception as e:
        return f'ERR {type(e).__name__}: {e}'


def active_mesh():
    import bpy
    ob = bpy.context.view_layer.objects.active
    return ob if (ob is not None and ob.type == 'MESH') else None


def vg_by_name(obj, name):
    for g in obj.vertex_groups:
        if g.name == name:
            return g
    return None


def group_verts(obj, name):
    g = vg_by_name(obj, name)
    if g is None:
        return set()
    gi = g.index
    return {v.index for v in obj.data.vertices
            if any(ge.group == gi and ge.weight > 0 for ge in v.groups)}


def clear_scene():
    import bpy
    for ob in list(bpy.data.objects):
        try:
            bpy.data.objects.remove(ob, do_unlink=True)
        except Exception:
            pass


# ---------------------------------------------------------------- 1) 批量烘焙
def _find_layer_collection(lc, col):
    if lc.collection == col:
        return lc
    for ch in lc.children:
        found = _find_layer_collection(ch, col)
        if found is not None:
            return found
    return None


def test_batch_hidden(HS):
    import bpy
    P('\n=== 1) 默认「只看网格」下批量烘焙隐藏曲线')
    clear_scene()
    HS.ensure_group('批量组')
    prof1 = make_prof('bulk1')
    hair1 = make_hair('bulk1', [(0.3, 0.0), (0.28, 0.5),
                                (0.22, 1.0), (0.15, 1.5)], prof1)
    prof2 = make_prof('bulk2')
    hair2 = make_hair('bulk2', [(0.5, 0.0), (0.48, 0.5),
                                (0.42, 1.0), (0.35, 1.5)], prof2)
    HS.migrate_object(hair1, '批量组')
    HS.migrate_object(hair2, '批量组')

    # 再放一条曲线到「被排除出视图层」的集合：批量烘焙必须跳过它而不是崩
    HS.ensure_group('排除组')
    prof3 = make_prof('excl')
    hair3 = make_hair('z_excl', [(0.7, 0.0), (0.68, 0.5),
                                 (0.62, 1.0), (0.55, 1.5)], prof3)
    HS.migrate_object(hair3, '排除组')
    exc_col = HS.get_group('排除组')
    lc = _find_layer_collection(bpy.context.view_layer.layer_collection, exc_col)
    if lc is not None:
        lc.exclude = True
        bpy.context.view_layer.update()

    HS.apply_view_mode('MESH')
    check('MESH 模式下曲线 hide_viewport=True',
          hair1.hide_viewport is True and hair2.hide_viewport is True,
          f'{hair1.hide_viewport}/{hair2.hide_viewport}')
    check('排除集合的曲线不在 view_layer.objects',
          hair3.name not in bpy.context.view_layer.objects,
          str(hair3.name in bpy.context.view_layer.objects))

    try:
        res = bpy.ops.curve_hair.bake_all_curves('EXEC_DEFAULT')
    except Exception as e:
        res = f'ERR {type(e).__name__}: {e}'
    check('批量烘焙不因隐藏/排除曲线崩溃且 FINISHED', res == {'FINISHED'}, str(res))
    m1 = bpy.data.objects.get(f'{hair1.name}_mesh')
    m2 = bpy.data.objects.get(f'{hair2.name}_mesh')
    check('两条可见曲线都生成了网格',
          m1 is not None and m2 is not None,
          f'{getattr(m1, "name", None)} / {getattr(m2, "name", None)}')
    check('网格都是实体（有面）',
          bool(m1 and m1.data.polygons) and bool(m2 and m2.data.polygons),
          f'{len(m1.data.polygons) if m1 else -1}/'
          f'{len(m2.data.polygons) if m2 else -1}')
    check('视图层外的曲线被跳过（未生成网格）',
          bpy.data.objects.get(f'{hair3.name}_mesh') is None,
          getattr(bpy.data.objects.get(f'{hair3.name}_mesh'), 'name', None))
    if lc is not None:
        lc.exclude = False
        bpy.context.view_layer.update()


# ---------------------------------------------------------------- 2) UID 复制
def test_shift_d_uid(MK):
    import bpy
    P('\n=== 2) Shift+D 复制曲线：UID 去重 / 不覆写原网格和用户网格')
    clear_scene()
    prof = make_prof('dup')
    src = make_hair('dup', [(0.3, 0.0), (0.28, 0.5),
                            (0.22, 1.0), (0.15, 1.5)], prof)
    res = bake(src)
    check('原曲线首次烘焙 FINISHED', res == {'FINISHED'}, str(res))
    orig_mesh = bpy.data.objects.get(f'{src.name}_mesh')
    check('原曲线网格已生成', orig_mesh is not None,
          getattr(orig_mesh, 'name', None))
    if orig_mesh is None:
        return
    orig_uid = MK.curve_uid(src)
    orig_data = orig_mesh.data
    orig_ptr = orig_data.as_pointer()

    # Shift+D：复制对象 + 数据（自定义属性 hc_uid 会一起复制过来）
    dup = src.copy()
    dup.data = src.data.copy()
    bpy.context.scene.collection.objects.link(dup)
    check('复制后 hc_uid 撞车（复现前提）',
          MK.curve_uid(dup) == orig_uid,
          f'{MK.curve_uid(dup)} vs {orig_uid}')

    # 用户自建一个同名普通网格：没有 hc_baked_from，绝不能被覆盖
    user_name = f'{dup.name}_mesh'
    ume = bpy.data.meshes.new(user_name)
    ume.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                    [(0, 1), (1, 2), (2, 0)], [])
    ume.update()
    user_mesh = bpy.data.objects.new(user_name, ume)
    bpy.context.scene.collection.objects.link(user_mesh)
    user_ptr = user_mesh.data.as_pointer()

    res2 = bake(dup)
    check('复制曲线烘焙 FINISHED', res2 == {'FINISHED'}, str(res2))
    dup_uid = MK.curve_uid(dup)
    check('副本获得新的唯一 UID', bool(dup_uid) and dup_uid != orig_uid,
          f'{dup_uid} vs {orig_uid}')
    check('原曲线 UID 未被改动', MK.curve_uid(src) == orig_uid,
          MK.curve_uid(src))

    check('原曲线网格对象仍在且数据未被替换',
          orig_mesh.name in bpy.data.objects
          and orig_mesh.data is orig_data
          and orig_mesh.data.as_pointer() == orig_ptr,
          f'obj={orig_mesh.name} ptr={orig_mesh.data.as_pointer()} '
          f'期望 {orig_ptr}')
    check('原网格仍只认原曲线',
          MK.baked_by(orig_mesh, src) is True
          and MK.baked_by(orig_mesh, dup) is False,
          f'uid={orig_mesh.get(MK.BAKED_FROM)}')

    check('用户同名网格未被覆写',
          user_mesh.name in bpy.data.objects
          and user_mesh.data.as_pointer() == user_ptr
          and len(user_mesh.data.vertices) == 3,
          f'ptr={user_mesh.data.as_pointer()} verts={len(user_mesh.data.vertices)}')

    tgt = active_mesh()
    check('副本生成了独立的新网格',
          tgt is not None and tgt not in {orig_mesh, user_mesh},
          getattr(tgt, 'name', None))
    if tgt is not None:
        check('新网格记录副本自己的 UID',
              tgt.get(MK.BAKED_FROM) == dup_uid,
              f'{tgt.get(MK.BAKED_FROM)} vs {dup_uid}')
        check('新网格是实体', len(tgt.data.polygons) > 0,
              str(len(tgt.data.polygons)))

    # 再烘一次副本：必须复用副本自己的网格，不新增对象
    if tgt is not None:
        n_before = len(bpy.data.objects)
        res3 = bake(dup)
        check('副本二次烘焙 FINISHED', res3 == {'FINISHED'}, str(res3))
        check('副本二次烘焙复用网格、不新增对象',
              len(bpy.data.objects) == n_before,
              f'{n_before} -> {len(bpy.data.objects)}')

    # 快照网格不能被当成可覆盖目标
    clear_scene()
    prof_s = make_prof('snap')
    src_s = make_hair('snap', [(0.3, 0.0), (0.28, 0.5),
                               (0.22, 1.0), (0.15, 1.5)], prof_s)
    uid_s = MK.ensure_uid(src_s)
    sme = bpy.data.meshes.new('snap_mesh')
    sme.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                    [(0, 1), (1, 2), (2, 0)], [])
    sme.update()
    snap = bpy.data.objects.new('snap_mesh', sme)
    bpy.context.scene.collection.objects.link(snap)
    snap['hc_snap_of'] = uid_s
    snap[MK.BAKED_FROM] = uid_s
    snap[MK.BAKED_FROM_NAME] = src_s.name
    check('baked_by 不认快照网格', MK.baked_by(snap, src_s) is False)
    check('_find_prev 跳过快照网格',
          MK.CH_OT_c2t_bake_marked._find_prev(src_s) is None)


# ---------------------------------------------------------------- 3) 失败还原
def test_cancelled_restore(MK):
    import bpy
    P('\n=== 3) 烘焙失败：恢复 hide_viewport / 不关用户修改器')
    clear_scene()
    prof = make_prof('bad')
    hair = make_hair('bad', [(0.3, 0.0), (0.28, 0.5),
                             (0.22, 1.0), (0.15, 1.5)], prof)
    # 把 Mirror 移到 Curve to Tube 之前 → modifier_before_tube 拦停
    mir = hair.modifiers.new('Mirror', 'MIRROR')
    mir.use_axis[0] = True
    mir.show_viewport = True
    hair.modifiers.move(hair.modifiers.find('Mirror'), 0)
    check('前置修改器顺序已复现',
          [m.type for m in hair.modifiers] == ['MIRROR', 'NODES'],
          str([m.type for m in hair.modifiers]))

    bpy.context.view_layer.objects.active = hair
    hair.hide_viewport = True
    # Blender 5.2 不允许直接 __new__ 算子类，用一个只实现 report 的假 self
    # 调真正的 execute()，这样能拿到字面返回值 {'CANCELLED'}。
    class _FakeOp:
        def report(self, *_a, **_kw):
            pass
        _bake_marked = MK.CH_OT_c2t_bake_marked._bake_marked
        _find_prev = staticmethod(MK.CH_OT_c2t_bake_marked._find_prev)
        _reusable_by_name = staticmethod(getattr(
            MK.CH_OT_c2t_bake_marked, '_reusable_by_name',
            lambda ob, src: True))

    try:
        res = MK.CH_OT_c2t_bake_marked.execute(_FakeOp(), bpy.context)
    except Exception as e:
        res = f'ERR {type(e).__name__}: {e}'
    check('前置修改器场景返回 CANCELLED', res == {'CANCELLED'}, str(res))
    check('失败后恢复源曲线 hide_viewport=True',
          hair.hide_viewport is True, str(hair.hide_viewport))
    check('失败后不偷偷关闭用户的前置修改器',
          mir.show_viewport is True, str(mir.show_viewport))


# ---------------------------------------------------------------- 4) 顶点组
def _check_group_mapping(tag, tgt, prof, MK):
    """用 solve_by_index 的 perm 校验 splineN_i 组和轮廓点号一一对应。"""
    me = tgt.data
    spline_pts = MK.profile_spline_points(prof)
    idx_map = MK.solve_by_index(me, spline_pts)
    check(f'{tag} · solve_by_index 可用', idx_map is not None, str(idx_map))
    if idx_map is None:
        return
    n = len(spline_pts[0][0])
    expected = {f'spline1_{j + 1}': set() for j in range(n)}
    for vi in range(len(me.vertices)):
        pj = idx_map.get((0, vi % n))
        if pj is not None:
            expected[f'spline1_{pj + 1}'].add(vi)
    actual = {name: group_verts(tgt, name) for name in expected}
    ok_map = all(actual[name] == expected[name] for name in expected)
    check(f'{tag} · spline1_* 组与轮廓点号对应', ok_map,
          f'actual={ {k: len(v) for k, v in actual.items()} } '
          f'expected={ {k: len(v) for k, v in expected.items()} }')
    check(f'{tag} · 每组都有非零权重',
          all(len(v) > 0 for v in actual.values()),
          str({k: len(v) for k, v in actual.items()}))
    check(f'{tag} · 每个顶点恰好属于 1 个组',
          all(sum(1 for ge in v.groups if ge.weight > 0) == 1
              for v in me.vertices),
          str(dict(collections.Counter(
              sum(1 for ge in v.groups if ge.weight > 0)
              for v in me.vertices))))


def test_vertex_groups(MK):
    import bpy
    P('\n=== 4) 顶点组：solve_by_index 置换 + Mirror merge')
    clear_scene()
    prof = make_prof('perm')
    hair = make_hair('perm', [(0.3, 0.0), (0.28, 0.5),
                              (0.22, 1.0), (0.15, 1.5)], prof)
    res = bake(hair)
    check('置换场景烘焙 FINISHED', res == {'FINISHED'}, str(res))
    tgt = active_mesh()
    if tgt is not None:
        check('置换场景生成顶点组',
              [g.name for g in tgt.vertex_groups]
              == ['spline1_1', 'spline1_2', 'spline1_3'],
              str([g.name for g in tgt.vertex_groups]))
        _check_group_mapping('顶点组置换', tgt, prof, MK)

    # Mirror + Caps + merge：最终顶点数不是半网格整数倍，仍必须保留权重
    clear_scene()
    prof2 = make_prof('merge')
    hair2 = make_hair('merge', [(-0.3, 0.0), (-0.1, 0.5),
                                (0.1, 1.0), (0.3, 1.5)], prof2,
                      caps=True, mirror=True, merge=True, threshold=0.5)
    res2 = bake(hair2)
    check('Mirror merge 场景烘焙 FINISHED', res2 == {'FINISHED'}, str(res2))
    tgt2 = active_mesh()
    if tgt2 is not None:
        P(f'  merge 结果: 顶点 {len(tgt2.data.vertices)} '
          f'组 {[g.name for g in tgt2.vertex_groups]}')
        check('Mirror merge 后顶点组完整',
              [g.name for g in tgt2.vertex_groups]
              == ['spline1_1', 'spline1_2', 'spline1_3'],
              str([g.name for g in tgt2.vertex_groups]))
        _check_group_mapping('Mirror merge', tgt2, prof2, MK)


# ---------------------------------------------------------------- 5) C&T 判定
def test_c2t_modifier(MK):
    import bpy
    P('\n=== 5) c2t_modifier 不误判 Smooth by Angle')
    clear_scene()
    cc = bpy.data.curves.new('only_bevel', 'CURVE')
    cc.dimensions = '3D'
    sp = cc.splines.new('POLY')
    sp.points.add(1)
    sp.points[0].co = (0, 0, 0, 1)
    sp.points[1].co = (0, 0, 1, 1)
    cc.bevel_depth = 0.05
    ob = bpy.data.objects.new('only_bevel', cc)
    bpy.context.scene.collection.objects.link(ob)
    ng = bpy.data.node_groups.new('Smooth by Angle', 'GeometryNodeTree')
    m = ob.modifiers.new('Smooth by Angle', 'NODES')
    m.node_group = ng
    check('只挂 Smooth by Angle 的倒角曲线不被识别为 C&T',
          MK.c2t_modifier(ob) is None,
          getattr(MK.c2t_modifier(ob), 'name', None))
    check('倒角曲线仍可烘焙', MK._can_bake(ob) is True)

    prof = make_prof('real_c2t')
    hair = make_hair('real_c2t', [(0.3, 0.0), (0.28, 0.5),
                                  (0.22, 1.0), (0.15, 1.5)], prof)
    mod = MK.c2t_modifier(hair)
    check('真正的 C&T 修改器仍能识别',
          mod is not None and mod.node_group is not None
          and 'Curve to Tube' in mod.node_group.name,
          getattr(getattr(mod, 'node_group', None), 'name', None))


# ---------------------------------------------------------------- 6) 清理
def test_cleanups(MK):
    import bpy
    P('\n=== 6) 空网格不泄漏 / 菜单日志默认不写盘')
    clear_scene()
    prof = make_prof('empty')
    hc = bpy.data.curves.new('empty_hair', 'CURVE')
    hc.dimensions = '3D'
    hair = bpy.data.objects.new('empty_hair', hc)
    bpy.context.scene.collection.objects.link(hair)
    ng = load_c2t()
    mod = hair.modifiers.new('Curve to Tube', 'NODES')
    mod.node_group = ng
    mod.properties.inputs.Socket_4.value = 'Custom'
    mod.properties.inputs.Socket_26.value = 'Object'
    mod.properties.inputs.Socket_3.value = prof
    mod.properties.inputs.Socket_39.value = False

    n0 = len(bpy.data.meshes)
    bpy.context.view_layer.objects.active = hair
    hair.select_set(True)
    try:
        res = bpy.ops.curve_hair.c2t_bake_marked('EXEC_DEFAULT')
    except Exception as e:
        res = f'ERR {type(e).__name__}: {e}'
    n1 = len(bpy.data.meshes)
    check('空求值结果返回 CANCELLED', res == {'CANCELLED'}, str(res))
    check('空网格早退不泄漏孤儿 mesh', n1 == n0, f'{n0} -> {n1}')

    # _draw_log 默认关闭
    p = os.path.join(tempfile.gettempdir(), 'hc_convert_menu.log')
    try:
        if os.path.exists(p):
            os.remove(p)
    except Exception:
        pass
    check('_DEBUG_MENU_LOG 默认关闭', MK._DEBUG_MENU_LOG is False,
          str(getattr(MK, '_DEBUG_MENU_LOG', None)))
    MK._draw_log('test', None)
    check('菜单绘制默认不写日志文件', not os.path.exists(p), p)


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import marks as MK

    try:
        test_batch_hidden(HS)
        test_shift_d_uid(MK)
        test_cancelled_restore(MK)
        test_vertex_groups(MK)
        test_c2t_modifier(MK)
        test_cleanups(MK)
    finally:
        try:
            HS.apply_view_mode('MESH')
        except Exception:
            pass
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
