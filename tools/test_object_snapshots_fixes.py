"""对象快照第 4 项修复回归测试。

覆盖：
  1) 快照 / 轮廓副本剥离源业务属性 + 跨模块隔离
  2) 面板应用按钮 / 非网格曲线提示 / 算子缺失判空
  3) 轮廓副本丢失拦截、完整应用恢复、Edit Mode、孤儿清理
  4) 修改器通用属性 + NODES 完整性
  5) Bevel 曲线快照 + C&T 精准定位
  6) 显隐与 hair_sets 对齐、按属性查集合（长中文名）、版本号单调
  7) 图标名合法性

blender -b --factory-startup -P tools/test_object_snapshots_fixes.py
"""
import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_object_snapshots_fixes.txt')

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


# ---------------------------------------------------------------- 场景助手

def mk_mesh(nm, verts=None, edges=None, faces=None):
    import bpy
    verts = verts or [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
    edges = edges or [(0, 1), (1, 2), (2, 3), (3, 0)]
    faces = faces or []
    me = bpy.data.meshes.new(nm)
    me.from_pydata(verts, edges, faces)
    me.update()
    ob = bpy.data.objects.new(nm, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mk_curve(nm):
    import bpy
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    s = cc.splines.new('POLY')
    s.points.add(1)
    for i in range(2):
        s.points[i].co = (0.5, 0, i * 0.4, 1)
    ob = bpy.data.objects.new(nm, cc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mk_prof(nm, scale=1.0):
    import bpy
    pc = bpy.data.curves.new(nm, 'CURVE')
    pc.dimensions = '2D'
    sp = pc.splines.new('POLY')
    sp.points.add(2)
    for i, (x, y) in enumerate(((-0.1, 0.1), (0.1, 0.1), (0.0, -0.1))):
        sp.points[i].co = (x * scale, y * scale, 0, 1)
    sp.use_cyclic_u = True
    ob = bpy.data.objects.new(nm, pc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


_C2T_NG = [None]


def c2t_node_group():
    import bpy
    if _C2T_NG[0] is not None:
        return _C2T_NG[0]
    ng = bpy.data.node_groups.get('Curve to Tube')
    if ng is None:
        path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                            'assets', 'nodes',
                            'geometry_nodes_essentials.blend')
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            nms = [n for n in src.node_groups if 'Curve to Tube' in n]
            dst.node_groups = [nms[0]]
        ng = bpy.data.node_groups.get(nms[0])
    _C2T_NG[0] = ng
    return ng


def add_c2t(hair, prof):
    ng = c2t_node_group()
    m = hair.modifiers.new('Curve to Tube', 'NODES')
    m.node_group = ng
    m.properties.inputs['Socket_4']['value'] = 1       # Custom
    m.properties.inputs['Socket_26']['value'] = 0
    m.properties.inputs['Socket_3']['value'] = prof
    return m


def make_other_nodes_group(nm):
    """自定义 NODES 节点组：几何输入 + 一个 Object 输入（identifier=Socket_3）。"""
    import bpy
    ng = bpy.data.node_groups.new(nm, 'GeometryNodeTree')
    ng.interface.new_socket(name='Geometry', in_out='INPUT',
                            socket_type='NodeSocketGeometry')
    ng.interface.new_socket(name='Geometry', in_out='OUTPUT',
                            socket_type='NodeSocketGeometry')
    ng.interface.new_socket(name='Amount', in_out='INPUT',
                            socket_type='NodeSocketFloat')
    obj_sock = ng.interface.new_socket(name='Target', in_out='INPUT',
                                       socket_type='NodeSocketObject')
    return ng, obj_sock.identifier


def make_simple_nodes_group(nm):
    """自定义 NODES 节点组：几何 + 一个 Float 输入（用于测试参数恢复）。"""
    import bpy
    ng = bpy.data.node_groups.new(nm, 'GeometryNodeTree')
    ng.interface.new_socket(name='Geometry', in_out='INPUT',
                            socket_type='NodeSocketGeometry')
    ng.interface.new_socket(name='Geometry', in_out='OUTPUT',
                            socket_type='NodeSocketGeometry')
    sock = ng.interface.new_socket(name='Amount', in_out='INPUT',
                                   socket_type='NodeSocketFloat')
    return ng, sock.identifier


def set_active(ob):
    import bpy
    try:
        bpy.ops.object.select_all(action='DESELECT')
    except Exception:
        pass
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob


def mod_by_type(ob, typ):
    for m in ob.modifiers:
        if m.type == typ:
            return m
    return None


def w_sig(ob):
    """顶点权重签名：(顶点号, ((组名, 权重) ...))。"""
    idx = {vg.index: vg.name for vg in ob.vertex_groups}
    out = []
    for v in ob.data.vertices:
        gs = tuple(sorted((idx.get(g.group, '?'), round(g.weight, 6))
                          for g in v.groups))
        out.append((v.index, gs))
    return out


def data_ptr(ob):
    try:
        return ob.data.as_pointer()
    except Exception:
        return None


def find_layer_collection(col):
    import bpy
    def rec(lc):
        if lc.collection == col:
            return lc
        for ch in lc.children:
            r = rec(ch)
            if r is not None:
                return r
        return None
    try:
        return rec(bpy.context.view_layer.layer_collection)
    except Exception:
        return None


# ---------------------------------------------------------------- 面板假布局

class _FakeOp:
    def __init__(self, rec, idname):
        object.__setattr__(self, 'rec', rec)
        object.__setattr__(self, 'idname', idname)
        object.__setattr__(self, 'enabled', True)
        object.__setattr__(self, 'name', '')

    def __setattr__(self, k, v):
        object.__setattr__(self, k, v)


class _FakeLayout:
    def __init__(self, rec=None, none_mode=False, enabled=True):
        self.rec = rec if rec is not None else []
        self.none_mode = none_mode
        self.enabled = enabled

    def row(self, align=False):
        return _FakeLayout(self.rec, self.none_mode, self.enabled)

    def column(self, align=False):
        return _FakeLayout(self.rec, self.none_mode, self.enabled)

    def box(self):
        return _FakeLayout(self.rec, self.none_mode, self.enabled)

    def separator(self):
        pass

    def label(self, text='', icon='NONE'):
        self.rec.append(('label', text))

    def operator(self, idname, **kw):
        if self.none_mode:
            return None
        op = _FakeOp(self.rec, idname)
        for k, v in kw.items():
            setattr(op, k, v)
        # 记录按钮所在（子）布局容器的 enabled 状态
        object.__setattr__(op, 'container_enabled', self.enabled)
        self.rec.append(('op', idname, op))
        return op


class _FakeSelf:
    def __init__(self, layout):
        self.layout = layout


class _FakeCtx:
    def __init__(self, active):
        self.active_object = active


def ops_of(rec):
    return [x[1] for x in rec if x[0] == 'op']


# ---------------------------------------------------------------- 主测试

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import object_snapshots as OS
    from curve_hair import marks as MK
    from curve_hair import mesh_tools as MT

    sc = bpy.context.scene
    HS.ensure_group('fx_g1')
    HS.ensure_group('fx_g2')

    # ============================================================ 1) 属性剥离
    P('\n=== 1) 快照 / 轮廓副本剥离源业务属性')
    m = mk_mesh('fx.iso.mesh')
    HS.migrate_object(m, 'fx_g1')
    # 人为补几个源业务属性，确认都会被剥掉
    m['hc_hair'] = 1
    m['hc_haircurve'] = 1
    m['hc_just_adopted'] = True
    snap_m = OS.create_snapshot(m, '剥属性')
    check('网格快照创建成功', snap_m is not None)
    strip_keys = [MK.CURVE_UID, MK.BAKED_FROM, MK.BAKED_FROM_NAME,
                  HS.TYPE_TAG, HS.GROUP_OF, HS.OBJ_HIDDEN,
                  HS.JUST_ADOPTED, 'hc_profile', 'hc_hair', 'hc_haircurve']
    bad = [k for k in strip_keys if snap_m.get(k) is not None]
    check('快照不含任何源业务属性', not bad, str(bad))
    check('快照保留自己的 SNAP_OF', snap_m.get(OS.SNAP_OF) == MK.curve_uid(m))

    # 对快照执行收纳 / 按命名兜底都不能把它挪走
    col_before = [c.name for c in snap_m.users_collection]
    r = HS.migrate_object(snap_m, 'fx_g2')
    col_after = [c.name for c in snap_m.users_collection]
    check('快照拒绝被收纳', r is None, str(r))
    check('快照集合归属没变', col_before == col_after, f'{col_before} -> {col_after}')

    # 源曲线 + 烘焙网格：重新收纳 / 重新烘焙不能碰快照网格
    prof1 = mk_prof('fx.iso.prof')
    hair1 = mk_curve('fx.iso.hair')
    add_c2t(hair1, prof1)
    HS.migrate_object(hair1, 'fx_g1')
    baked = mk_mesh('fx.iso.baked')
    MK.set_baked_source(baked, hair1)
    HS.migrate_object(baked, 'fx_g1')
    snap_baked = OS.create_snapshot(baked, '烘焙网格')
    check('快照网格已剥离 hc_baked_from',
          not snap_baked.get(MK.BAKED_FROM), str(snap_baked.get(MK.BAKED_FROM)))
    check('快照网格不被 baked_by 认作可覆盖目标',
          MK.baked_by(snap_baked, hair1) is False)
    prev = MK.CH_OT_c2t_bake_marked._find_prev(hair1)
    check('重新烘焙的复用目标不是快照网格', prev is not snap_baked,
          getattr(prev, 'name', None))
    snap_cols = [c.name for c in snap_baked.users_collection]
    HS.migrate_object(hair1, 'fx_g2')       # 源曲线换组
    check('源曲线重新收纳后快照网格没被挪走',
          [c.name for c in snap_baked.users_collection] == snap_cols,
          str([c.name for c in snap_baked.users_collection]))
    check('快照网格仍在快照集合',
          snap_baked.name in [o.name for o in
                              OS.snap_collection(snap_baked.get(OS.SNAP_OF),
                                                 False).objects])

    # ---- 轮廓副本剥离属性但保留 hc_marks
    MK.set_marks(prof1, {1}, {2})
    snap_hair = OS.create_snapshot(hair1, '轮廓副本')
    p_copy = OS.snapshot_profile_ob(snap_hair)
    check('轮廓副本存在', p_copy is not None, getattr(p_copy, 'name', None))
    bad_p = [k for k in (MK.CURVE_UID, HS.TYPE_TAG, 'hc_profile', 'hc_hair')
             if p_copy.get(k) is not None]
    check('轮廓副本剥离源业务属性', not bad_p, str(bad_p))
    seam, sharp = MK.get_marks(p_copy)
    check('轮廓副本保留 hc_marks', seam == {1} and sharp == {2},
          f'{seam} {sharp}')
    check('轮廓副本不在轮廓集合',
          p_copy.name not in [o.name for o in HS.profiles_collection(False).objects])

    # ============================================================ 2) 面板
    P('\n=== 2) 面板：统一单选列表 / 操作栏联动 / 判空')
    # ---- 正常网格（有快照）：看「当前（最新）」时只画列表 + 拍快照
    snap_m2 = OS.create_snapshot(m, '面板')
    rec = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(rec), _FakeCtx(m))
    ids = ops_of(rec.rec)
    check('列表第 1 行是「当前（最新）」',
          'curve_hair.snap_show_original' in ids, str(ids))
    check('看「当前」时不画应用/备注/删除',
          not ({'curve_hair.snap_apply', 'curve_hair.snap_set_note',
                'curve_hair.snap_delete'} & set(ids)), str(ids))
    check('看「当前」仍可拍快照', 'curve_hair.snap_create' in ids, str(ids))
    # 新交互：没有预览态横幅，也不画冗余的「退出预览」按钮
    check('不画横幅 / 退出预览按钮',
          'curve_hair.snap_hide_all' not in ids, str(ids))

    # 查看某个快照 → 应用 / 备注 / 删除出现（仍不画退出预览）
    OS.show_snapshot(snap_m2)
    rec = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(rec), _FakeCtx(m))
    ids_preview = ops_of(rec.rec)
    check('查看快照时画出应用按钮',
          'curve_hair.snap_apply' in ids_preview, str(ids_preview))
    check('查看快照时仍不画退出预览按钮',
          'curve_hair.snap_hide_all' not in ids_preview, str(ids_preview))
    apply_ops = [x[2] for x in rec.rec if x[0] == 'op'
                 and x[1] == 'curve_hair.snap_apply']
    check('正常快照的应用按钮可用', apply_ops and apply_ops[0].enabled is True,
          str([o.enabled for o in apply_ops]))
    OS.show_original(m)
    rec = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(rec), _FakeCtx(m))
    check('切回「当前」后应用按钮消失',
          'curve_hair.snap_apply' not in ops_of(rec.rec),
          str(ops_of(rec.rec)))

    # ---- 损坏快照：应用按钮禁用
    OS.delete_snapshot(snap_hair)        # 先清掉旧的，避免干扰
    snap_hair_bad = OS.create_snapshot(hair1, '坏快照')
    p_bad = OS.snapshot_profile_ob(snap_hair_bad)
    bpy.data.objects.remove(p_bad, do_unlink=True)
    check('轮廓副本删除后判定损坏', OS.snap_is_broken(snap_hair_bad) is True)
    OS.show_snapshot(snap_hair_bad)
    rec = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(rec), _FakeCtx(hair1))
    b_ops = [x[2] for x in rec.rec if x[0] == 'op'
             and x[1] == 'curve_hair.snap_apply']
    check('损坏快照仍画应用按钮', bool(b_ops), str(ops_of(rec.rec)))
    check('损坏快照应用按钮位于 enabled=False 的子布局',
          b_ops and getattr(b_ops[0], 'container_enabled', True) is False,
          str([(o.enabled, getattr(o, 'container_enabled', None))
               for o in b_ops]))
    OS.show_original(hair1)

    # ---- 摄像机 / 空物体：不画创建 / 应用 / 显示原对象
    cam_data = bpy.data.cameras.new('fx.cam')
    cam = bpy.data.objects.new('fx.cam', cam_data)
    sc.collection.objects.link(cam)
    rec = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(rec), _FakeCtx(cam))
    cam_ids = ops_of(rec.rec)
    check('摄像机不画创建/应用/显示原对象',
          not ({'curve_hair.snap_create', 'curve_hair.snap_apply',
                'curve_hair.snap_show_original'} & set(cam_ids)), str(cam_ids))

    empty = bpy.data.objects.new('fx.empty', None)
    sc.collection.objects.link(empty)
    rec = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(rec), _FakeCtx(empty))
    empty_ids = ops_of(rec.rec)
    check('空物体不画创建/应用/显示原对象',
          not ({'curve_hair.snap_create', 'curve_hair.snap_apply',
                'curve_hair.snap_show_original'} & set(empty_ids)),
          str(empty_ids))

    # ---- operator() 返回 None 时不崩
    rec_none = _FakeLayout(none_mode=True)
    try:
        OS.CH_PT_object_snaps.draw(_FakeSelf(rec_none), _FakeCtx(hair1))
        ok_none = True
        err_none = ''
    except Exception as e:
        ok_none = False
        err_none = f'{type(e).__name__}: {e}'
    check('算子返回 None 时面板不抛异常', ok_none, err_none)

    # ============================================================ 3) 损坏拦截
    P('\n=== 3) 轮廓副本丢失时 apply 必须拒绝')
    before_kind, before_prof = MK.curve_profile(hair1)
    ok_bad, msg_bad = OS.apply_snapshot(snap_hair_bad, hair1)
    after_kind, after_prof = MK.curve_profile(hair1)
    check('损坏快照应用返回 False', ok_bad is False, str(ok_bad))
    check('返回明确提示', '轮廓副本已丢失' in msg_bad, msg_bad)
    check('原曲线 C&T 没被写坏', after_prof is not None and after_prof == before_prof,
          f'{getattr(after_prof, "name", None)}')

    # 类型不匹配要拒绝
    curve_for_type = mk_curve('fx.type.hair')
    ok_type, msg_type = OS.apply_snapshot(snap_m, curve_for_type)
    check('类型不匹配返回 False', ok_type is False, msg_type)

    # ============================================================ 4) 完整恢复
    P('\n=== 4) apply_snapshot 完整恢复')
    a = mk_mesh('fx.apply.mesh')
    a.vertex_groups.new(name='fx_vgA').add([0, 1], 1.0, 'REPLACE')
    a.vertex_groups.new(name='fx_vgB').add([2], 0.5, 'REPLACE')
    a.vertex_groups.new(name='fx_vgC').add([3], 0.25, 'REPLACE')
    src_w = w_sig(a)
    src_co = [tuple(v.co) for v in a.data.vertices]

    a.location = (1.0, 2.0, 3.0)
    a.rotation_mode = 'XYZ'
    a.rotation_euler = (0.1, 0.2, 0.3)
    a.scale = (1.5, 2.5, 3.5)

    mat = bpy.data.materials.new('fx.mat')
    mat.diffuse_color = (0.1, 0.2, 0.3, 1.0)
    a.data.materials.append(mat)
    a.material_slots[0].link = 'OBJECT'
    a.material_slots[0].material = mat

    arr = a.modifiers.new('Array', 'ARRAY')
    arr.count = 4
    arr.use_relative_offset = False
    arr.show_viewport = False
    arr.show_render = False
    bev = a.modifiers.new('Bevel', 'BEVEL')
    bev.width = 0.07
    bev.segments = 3
    sol = a.modifiers.new('Solidify', 'SOLIDIFY')
    sol.thickness = 0.04
    sol.offset = -0.5
    sol.use_rim = False
    ng_simple, ident_simple = make_simple_nodes_group('fx.ng.simple')
    nodes = a.modifiers.new('CustomNodes', 'NODES')
    nodes.node_group = ng_simple
    nodes.properties.inputs[ident_simple]['value'] = 7.5
    nodes.properties.inputs[ident_simple]['use_attribute'] = True
    nodes.properties.inputs[ident_simple]['attribute_name'] = 'fx_attr'
    nodes.show_viewport = False
    nodes.show_in_editmode = False
    nodes.show_on_cage = False

    snap_a = OS.create_snapshot(a, '完整恢复')
    check('完整恢复快照创建成功', snap_a is not None)

    # 破坏目标对象：数据 / 顶点组 / 变换 / 材质 / 修改器参数
    a.data.vertices[0].co.x = 9.0
    a.vertex_groups.clear()
    a.vertex_groups.new(name='fx_extra').add([0, 1, 2], 1.0, 'REPLACE')
    a.location = (-1.0, -2.0, -3.0)
    a.rotation_euler = (0.9, 0.8, 0.7)
    a.scale = (0.5, 0.5, 0.5)
    other_mat = bpy.data.materials.new('fx.other.mat')
    a.material_slots[0].material = other_mat
    a.material_slots[0].link = 'DATA'
    mod_by_type(a, 'ARRAY').count = 1
    mod_by_type(a, 'ARRAY').use_relative_offset = True
    mod_by_type(a, 'ARRAY').show_viewport = True
    mod_by_type(a, 'BEVEL').width = 0.5
    mod_by_type(a, 'BEVEL').segments = 1
    mod_by_type(a, 'SOLIDIFY').thickness = 0.5
    mod_by_type(a, 'SOLIDIFY').offset = 1.0
    mod_by_type(a, 'SOLIDIFY').use_rim = True
    mod_by_type(a, 'NODES').properties.inputs[ident_simple]['value'] = 1.0
    mod_by_type(a, 'NODES').properties.inputs[ident_simple]['use_attribute'] = False
    mod_by_type(a, 'NODES').properties.inputs[ident_simple]['attribute_name'] = 'bad'
    mod_by_type(a, 'NODES').show_viewport = True
    mod_by_type(a, 'NODES').show_in_editmode = True
    mod_by_type(a, 'NODES').show_on_cage = True

    old_ptr = data_ptr(a)
    ok_a, msg_a = OS.apply_snapshot(snap_a, a)
    check('完整恢复应用成功', ok_a is True, msg_a)
    check('网格顶点组名与顺序精确还原',
          [g.name for g in a.vertex_groups] == ['fx_vgA', 'fx_vgB', 'fx_vgC'],
          str([g.name for g in a.vertex_groups]))
    check('顶点权重精确还原', w_sig(a) == src_w,
          f'{src_w} vs {w_sig(a)}')
    check('网格顶点数据还原', [tuple(v.co) for v in a.data.vertices] == src_co)
    check('对象位置还原', tuple(a.location) == (1.0, 2.0, 3.0),
          str(tuple(a.location)))
    check('对象旋转模式还原', a.rotation_mode == 'XYZ', a.rotation_mode)
    check('对象欧拉旋转还原',
          all(abs(a.rotation_euler[i] - (0.1, 0.2, 0.3)[i]) < 1e-6
              for i in range(3)), str(tuple(a.rotation_euler)))
    check('对象缩放还原', tuple(a.scale) == (1.5, 2.5, 3.5),
          str(tuple(a.scale)))

    n_arr = mod_by_type(a, 'ARRAY')
    n_bev = mod_by_type(a, 'BEVEL')
    n_sol = mod_by_type(a, 'SOLIDIFY')
    n_nodes = mod_by_type(a, 'NODES')
    check('ARRAY 参数还原',
          n_arr is not None and n_arr.count == 4
          and n_arr.use_relative_offset is False
          and n_arr.show_viewport is False and n_arr.show_render is False,
          f'{getattr(n_arr, "count", None)}')
    check('BEVEL 参数还原',
          n_bev is not None and abs(n_bev.width - 0.07) < 1e-6
          and n_bev.segments == 3, f'{getattr(n_bev, "width", None)}')
    check('SOLIDIFY 参数还原',
          n_sol is not None and abs(n_sol.thickness - 0.04) < 1e-6
          and abs(n_sol.offset - (-0.5)) < 1e-6 and n_sol.use_rim is False,
          f'{getattr(n_sol, "thickness", None)}')
    check('NODES 输入还原',
          n_nodes is not None
          and abs(n_nodes.properties.inputs[ident_simple]['value'] - 7.5) < 1e-6,
          str(n_nodes.properties.inputs[ident_simple]['value'])
          if n_nodes is not None else 'None')
    check('NODES use_attribute / attribute_name 还原',
          n_nodes is not None
          and n_nodes.properties.inputs[ident_simple]['use_attribute'] is True
          and n_nodes.properties.inputs[ident_simple]['attribute_name'] == 'fx_attr',
          f'{n_nodes.properties.inputs[ident_simple].get("use_attribute")} '
          f'{n_nodes.properties.inputs[ident_simple].get("attribute_name")}'
          if n_nodes is not None else 'None')
    check('NODES show_viewport / editmode / cage 还原',
          n_nodes is not None and n_nodes.show_viewport is False
          and n_nodes.show_in_editmode is False and n_nodes.show_on_cage is False,
          f'{getattr(n_nodes, "show_viewport", None)}')
    check('OBJECT 级材质槽还原',
          a.material_slots[0].link == 'OBJECT'
          and a.material_slots[0].material == mat,
          f'{a.material_slots[0].link} {getattr(a.material_slots[0].material, "name", None)}')
    check('旧数据块没有泄漏成孤儿',
          not any(x.as_pointer() == old_ptr for x in bpy.data.meshes),
          str(old_ptr))

    # ============================================================ 5) 曲线标记
    P('\n=== 5) 曲线轮廓标记 / Bevel / C&T 精准定位')
    prof_m = mk_prof('fx.mark.prof')
    hair_m = mk_curve('fx.mark.hair')
    add_c2t(hair_m, prof_m)
    HS.migrate_object(hair_m, 'fx_g1')
    MK.set_marks(prof_m, {1}, {2})
    snap_mark = OS.create_snapshot(hair_m, '标记')
    p_mark = OS.snapshot_profile_ob(snap_mark)
    src_marks = MK.get_marks(p_mark)
    src_prof_co = [tuple(pt.co) for pt in p_mark.data.splines[0].points]
    # 改原轮廓的点和标记
    for pt in prof_m.data.splines[0].points:
        pt.co.x += 0.4
    MK.set_marks(prof_m, set(), set())
    ok_mk, msg_mk = OS.apply_snapshot(snap_mark, hair_m)
    check('标记快照应用成功', ok_mk is True, msg_mk)
    check('轮廓标记 hc_marks 还原', MK.get_marks(prof_m) == src_marks,
          f'{MK.get_marks(prof_m)} vs {src_marks}')
    check('轮廓点数据还原',
          [tuple(pt.co) for pt in prof_m.data.splines[0].points] == src_prof_co)
    check('应用后 C&T 指回原轮廓',
          MK.curve_profile(hair_m)[0] == prof_m,
          getattr(MK.curve_profile(hair_m)[0], 'name', None))

    # ---- Bevel 曲线：bevel_object 指向副本，应用后指回原轮廓
    prof_b = mk_prof('fx.bevel.prof')
    hair_b = mk_curve('fx.bevel.hair')
    hair_b.data.bevel_mode = 'OBJECT'
    hair_b.data.bevel_object = prof_b
    HS.migrate_object(hair_b, 'fx_g1')
    kind_b, _ = MK.curve_profile(hair_b)[1], None
    check('Bevel 曲线识别正确', MK.curve_profile(hair_b)[1] == 'BEVEL',
          str(MK.curve_profile(hair_b)[1]))
    snap_b = OS.create_snapshot(hair_b, 'bevel')
    p_b = OS.snapshot_profile_ob(snap_b)
    check('Bevel 快照的 bevel_object 指向轮廓副本',
          snap_b is not None and p_b is not None
          and snap_b.data.bevel_object == p_b,
          getattr(getattr(snap_b, 'data', None), 'bevel_object', None))
    ok_b, msg_b = OS.apply_snapshot(snap_b, hair_b)
    check('Bevel 快照应用成功', ok_b is True, msg_b)
    check('应用后 bevel_object 指回原轮廓',
          hair_b.data.bevel_object == prof_b,
          getattr(hair_b.data.bevel_object, 'name', None))

    # ---- 同曲线的第二个非 C&T NODES 修改器不能被误改
    prof_o = mk_prof('fx.other.prof')
    hair_o = mk_curve('fx.other.hair')
    add_c2t(hair_o, prof_o)
    ng_other, ident_obj = make_other_nodes_group('fx.ng.other')
    marker = bpy.data.objects.new('fx.marker', None)
    sc.collection.objects.link(marker)
    mo = hair_o.modifiers.new('OtherNodes', 'NODES')
    mo.node_group = ng_other
    mo.properties.inputs[ident_obj]['value'] = marker
    HS.migrate_object(hair_o, 'fx_g1')
    snap_o = OS.create_snapshot(hair_o, 'other nodes')
    p_o = OS.snapshot_profile_ob(snap_o)
    # 找到快照上的第二个 NODES（自定义节点组）
    m_other = next((x for x in snap_o.modifiers
                    if x.type == 'NODES' and x.node_group == ng_other), None)
    check('快照保留了第二个 NODES 修改器', m_other is not None)
    check('第二个 NODES 的对象输入没被 C&T 定位改坏',
          m_other is not None
          and m_other.properties.inputs[ident_obj]['value'] == marker,
          getattr(m_other.properties.inputs[ident_obj]['value'], 'name', None)
          if m_other is not None else 'None')
    m_c2t = next((x for x in snap_o.modifiers
                  if x.type == 'NODES' and x.node_group == c2t_node_group()), None)
    check('只有 C&T 的轮廓输入指向副本',
          m_c2t is not None
          and m_c2t.properties.inputs['Socket_3']['value'] == p_o,
          getattr(m_c2t.properties.inputs['Socket_3']['value'], 'name', None)
          if m_c2t is not None else 'None')

    # ============================================================ 6) 长名/版本/显隐
    P('\n=== 6) 长中文名集合 / 版本号 / 显隐')
    long_uid = ('超长中文名称测试用于集合名截断' * 2) + '#1'
    check('测试 uid 超过 63 字节', len(long_uid.encode('utf-8')) > 63,
          str(len(long_uid.encode('utf-8'))))
    ml = mk_mesh('fx.long.mesh')
    ml[MK.CURVE_UID] = long_uid
    s_l1 = OS.create_snapshot(ml, '长名1')
    s_l2 = OS.create_snapshot(ml, '长名2')
    same = [c for c in bpy.data.collections if c.get(OS.SNAP_OF) == long_uid]
    check('连续建 2 个快照只产生 1 个快照集合', len(same) == 1,
          str([c.name for c in same]))
    check('按 uid 能查回集合',
          OS.snap_collection(long_uid, create=False) is not None)
    check('长名快照版本连续', s_l2 is not None
          and int(s_l2.get(OS.SNAP_VERSION)) == 2,
          str(getattr(s_l2, 'get', lambda *a: None)(OS.SNAP_VERSION)))

    # 轮廓副本改名后仍能找回 / 删除
    prof_r = mk_prof('fx.rename.prof')
    hair_r = mk_curve('fx.rename.hair')
    add_c2t(hair_r, prof_r)
    HS.migrate_object(hair_r, 'fx_g1')
    snap_r = OS.create_snapshot(hair_r, '改名')
    p_r = OS.snapshot_profile_ob(snap_r)
    p_r.name = 'fx.renamed.profile.copy'
    found_r = OS.snapshot_profile_ob(snap_r)
    check('轮廓副本改名后仍能找回', found_r is p_r,
          getattr(found_r, 'name', None))
    check('改名后不判损坏', OS.snap_is_broken(snap_r) is False)
    OS.delete_snapshot(snap_r)
    check('删除快照按属性兜底删掉改名的轮廓副本',
          bpy.data.objects.get('fx.renamed.profile.copy') is None)

    # 版本号：删掉最新版本后下一个不复用
    mv = mk_mesh('fx.version.mesh')
    HS.migrate_object(mv, 'fx_g1')
    v1 = OS.create_snapshot(mv, 'v1')
    v2 = OS.create_snapshot(mv, 'v2')
    check('初始版本是 v001/v002',
          int(v1.get(OS.SNAP_VERSION)) == 1
          and int(v2.get(OS.SNAP_VERSION)) == 2)
    OS.delete_snapshot(v2)
    v3 = OS.create_snapshot(mv, 'v3')
    check('删 v002 后下一个是 v003（不复用）',
          v3 is not None and int(v3.get(OS.SNAP_VERSION)) == 3,
          str(getattr(v3, 'get', lambda *a: None)(OS.SNAP_VERSION)))

    # show_original 对受管对象遵循 desired_visible（隐藏组里不强行点亮）
    HS.ensure_group('fx_hidden')
    mh = mk_mesh('fx.hidden.mesh')
    HS.migrate_object(mh, 'fx_hidden')
    snap_h = OS.create_snapshot(mh, '隐藏组')
    HS.set_group_visible('fx_hidden', False)
    check('隐藏组内对象 hide_viewport=True', mh.hide_viewport is True)
    OS.show_snapshot(snap_h)
    mh[HS.OBJ_HIDDEN] = True
    OS.show_original(mh)
    check('show_original 尊重隐藏组（不强行点亮）',
          mh.hide_viewport is True, str(mh.hide_viewport))
    check('show_original 不抹掉用户的 hc_obj_hidden',
          mh.get(HS.OBJ_HIDDEN) is True, str(mh.get(HS.OBJ_HIDDEN)))
    HS.set_group_visible('fx_hidden', True)

    # apply_view_mode 会隐藏正在预览的快照
    mn = mk_mesh('fx.preview.mesh')
    HS.migrate_object(mn, 'fx_g1')
    snap_n = OS.create_snapshot(mn, '预览')
    OS.show_snapshot(snap_n)
    check('预览快照可见', snap_n.hide_viewport is False)
    # 快照集合被隐藏 / 排除后，show_snapshot 也要能把它们重新打开
    root_n = OS.snap_root(create=False)
    col_n = OS.snap_collection(MK.curve_uid(mn), create=False)
    root_n.hide_viewport = True
    col_n.hide_viewport = True
    lc_n = find_layer_collection(col_n)
    if lc_n is not None:
        lc_n.exclude = True
    OS.show_snapshot(snap_n)
    check('show_snapshot 重新打开快照父集合',
          root_n.hide_viewport is False, str(root_n.hide_viewport))
    check('show_snapshot 重新打开快照子集合',
          col_n.hide_viewport is False, str(col_n.hide_viewport))
    check('show_snapshot 取消大纲排除',
          lc_n is None or lc_n.exclude is False,
          str(getattr(lc_n, 'exclude', None)))
    HS.apply_view_mode('MESH')
    check('切换视图模式后预览快照自动隐藏',
          snap_n.hide_viewport is True, str(snap_n.hide_viewport))

    # mesh_tools 不扫描快照
    check('managed_meshes 不含快照',
          snap_n.name not in [o.name for o in MT.managed_meshes()])
    check('managed_curves 不含曲线快照',
          snap_o.name not in [o.name for o in MT.managed_curves()])

    # ============================================================ 7) Edit Mode
    P('\n=== 7) Edit Mode 拍快照要包含最新编辑几何')
    import bmesh
    em = mk_mesh('fx.edit.mesh')
    set_active(em)
    ok_edit = False
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(em.data)
        bm.verts.ensure_lookup_table()
        bm.verts[0].co.x = 8.25
        bmesh.update_edit_mesh(em.data)
        snap_e = OS.create_snapshot(em, '编辑模式')
        bpy.ops.object.mode_set(mode='OBJECT')
        ok_edit = True
    except Exception as e:
        P('  edit mode 异常:', repr(e))
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            pass
        snap_e = None
    check('Edit Mode 下能创建快照', ok_edit and snap_e is not None)
    check('快照拍到编辑后的最新几何',
          snap_e is not None
          and abs(snap_e.data.vertices[0].co.x - 8.25) < 1e-5,
          str(snap_e.data.vertices[0].co.x) if snap_e is not None else 'None')

    # ============================================================ 8) 图标合法性
    P('\n=== 8) 图标名合法性')
    src_path = os.path.join(ROOT, 'src', 'curve_hair', 'object_snapshots.py')
    with open(src_path, 'r', encoding='utf-8') as f:
        src = f.read()
    icons = set(re.findall(r"icon='([A-Z0-9_]+)'", src))
    fn = bpy.types.UILayout.bl_rna.functions.get('operator')
    valid = {i.identifier for i in fn.parameters['icon'].enum_items}
    missing = sorted(icons - valid)
    check('object_snapshots.py 所有图标都合法', not missing,
          f'非法: {missing} | 检查了 {len(icons)} 个')
    check('面板确实用到应用按钮图标 CHECKMARK', 'CHECKMARK' in icons,
          str(sorted(icons)))

    # 收尾
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass
    HS.apply_view_mode('MESH')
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

