"""v0.70.0 批次 3：网格快照外部父级 / 修改器依赖拦截专项测试。

覆盖：
  1) 无父级 + 纯局部修改器（SUBSURF / MIRROR(None) / SOLIDIFY / BEVEL /
     Smooth by Angle）→ 允许拍照、创建与应用均成功
  2) 挂在插件角色根 HC_Root（hc_char_root=True）下 → 允许拍照
  3) 外部父级（普通空物体 / 骨架 / 另一个网格）→ 三层一致拦截
  4) 外部修改器依赖逐一拦截：Armature / Mirror(mirror_object) /
     Shrinkwrap(target) / Boolean(object) / Lattice(object) / SurfaceDeform /
     MeshDeform / DataTransfer(object) / Array(offset_object) /
     GeometryNodes(NodeSocketObject) → 清引用 / 移除后立即恢复
  5) 发型曲线（CURVE + C&T 轮廓）不受网格限制影响
  6) 形态键（Basis + 表情键）原生还原
  7) 选中 ARMATURE 绘制面板不崩且给出友好提示
  8) Panel.draw 严格只读（AST）+ Blender 5.2 图标枚举

blender -b --factory-startup -P tools/test_mesh_snapshot_guard.py
"""
import ast
import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_mesh_snapshot_guard.txt')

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


def close(a, b, tol=1e-5):
    try:
        return all(abs(float(x) - float(y)) <= tol for x, y in zip(a, b))
    except Exception:
        return False


# ---------------------------------------------------------------- 场景助手

def mk_mesh(nm):
    import bpy
    me = bpy.data.meshes.new(nm)
    me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
                   [(0, 1), (1, 2), (2, 3), (3, 0)], [(0, 1, 2, 3)])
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


def mk_empty(nm):
    import bpy
    ob = bpy.data.objects.new(nm, None)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mk_armature(nm):
    import bpy
    arm = bpy.data.armatures.new(nm)
    ob = bpy.data.objects.new(nm, arm)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mk_lattice(nm):
    import bpy
    lat = bpy.data.lattices.new(nm)
    ob = bpy.data.objects.new(nm, lat)
    bpy.context.scene.collection.objects.link(ob)
    return ob


_NG_CACHE = {}


def load_ng(want):
    """从 Blender 自带 Essentials 资产载入节点组（Curve to Tube / Smooth by Angle）。"""
    import bpy
    if want in _NG_CACHE:
        return _NG_CACHE[want]
    ng = bpy.data.node_groups.get(want)
    if ng is None:
        path = os.path.join(bpy.utils.system_resource('DATAFILES'),
                            'assets', 'nodes',
                            'geometry_nodes_essentials.blend')
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            nms = [n for n in src.node_groups if n.lower() == want.lower()]
            dst.node_groups = [nms[0]]
        ng = bpy.data.node_groups.get(nms[0])
    _NG_CACHE[want] = ng
    return ng


def add_c2t(hair, prof):
    ng = load_ng('Curve to Tube')
    m = hair.modifiers.new('Curve to Tube', 'NODES')
    m.node_group = ng
    m.properties.inputs['Socket_4']['value'] = 1
    m.properties.inputs['Socket_26']['value'] = 0
    m.properties.inputs['Socket_3']['value'] = prof
    return m


def add_smooth_by_angle(ob):
    ng = load_ng('Smooth by Angle')
    m = ob.modifiers.new('Smooth by Angle', 'NODES')
    m.node_group = ng
    try:
        m.properties.inputs['Input_1']['value'] = 0.5236
    except Exception:
        try:
            m.properties.inputs['Input_1'].value = 0.5236
        except Exception:
            pass
    return m


def mk_gn_group(nm, socket_name, socket_type):
    import bpy
    ng = bpy.data.node_groups.new(nm, 'GeometryNodeTree')
    ng.interface.new_socket(name=socket_name, in_out='INPUT',
                            socket_type=socket_type)
    ident = ''
    for item in ng.interface.items_tree:
        if getattr(item, 'name', '') == socket_name:
            ident = getattr(item, 'identifier', '')
            break
    return ng, ident


# ---------------------------------------------------------------- 假布局

class _FakeOp:
    def __init__(self, idname):
        self.idname = idname
        self.name = ''
        self.text = ''
        self.icon = ''
        self.enabled = True
        self.container_enabled = True
        self.depress = False
        self.toggle = False
        self.layout = None


class _FakeLayout:
    def __init__(self, rec=None, parent=None):
        self.rec = rec if rec is not None else []
        self.parent = parent
        self.children = []
        self.items = []
        self.enabled = parent.enabled if parent is not None else True
        self.alert = False

    def _child(self):
        c = _FakeLayout(self.rec, self)
        self.children.append(c)
        return c

    def row(self, align=False):
        return self._child()

    def column(self, align=False):
        return self._child()

    def box(self):
        return self._child()

    def separator(self):
        self.items.append(('sep',))

    def label(self, text='', icon='NONE'):
        self.items.append(('label', text, icon))
        self.rec.append(('label', text, icon))

    def operator(self, idname, **kw):
        op = _FakeOp(idname)
        for k, v in kw.items():
            setattr(op, k, v)
        op.container_enabled = self.enabled
        op.layout = self
        self.items.append(('op', op))
        self.rec.append(('op', op))
        return op


class _FakeSelf:
    def __init__(self, layout):
        self.layout = layout


class _FakeCtx:
    def __init__(self, active=None, scene=None):
        self.active_object = active
        self.scene = scene


class _FakeOpSelf:
    """给 CH_OT_snap_create.execute 用的假算子实例（捕获 report）。"""

    def __init__(self, name='', note=''):
        self.name = name
        self.note = note
        self.msgs = []

    def report(self, level, msg):
        self.msgs.append((set(level), msg))


def draw_panel(active, scene):
    import curve_hair.object_snapshots as OS
    root = _FakeLayout()
    OS.CH_PT_object_snaps.draw(_FakeSelf(root), _FakeCtx(active, scene))
    return root, root.rec


def ops_of(rec, idname=None):
    out = [x[1] for x in rec if x[0] == 'op']
    if idname is None:
        return out
    return [o for o in out if o.idname == idname]


def labels_of(rec):
    return [x[1] for x in rec if x[0] == 'label']


# ---------------------------------------------------------------- 主测试

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import object_snapshots as OS

    sc = bpy.context.scene
    P('Blender', bpy.app.version_string)

    # ============================================================ 1) 允许：局部修改器
    P('\n=== 1) 无父级 + 纯局部修改器 → 允许拍照 / 创建 / 应用')
    local = mk_mesh('guard.local')
    ms = local.modifiers.new('Subdiv', 'SUBSURF')
    ms.levels = 1
    mm = local.modifiers.new('Mirror', 'MIRROR')
    mm.mirror_object = None
    mm.use_axis[0] = True
    sol = local.modifiers.new('Solidify', 'SOLIDIFY')
    sol.thickness = 0.05
    bev = local.modifiers.new('Bevel', 'BEVEL')
    bev.width = 0.02
    add_smooth_by_angle(local)
    check('局部修改器：block_reason 为空',
          OS.mesh_snapshot_block_reason(local) == '',
          repr(OS.mesh_snapshot_block_reason(local)))
    check('局部修改器：poll True',
          OS.CH_OT_snap_create.poll(_FakeCtx(local)) is True)
    snap_local = OS.create_snapshot(local, '局部修改器')
    check('局部修改器：create_snapshot 成功',
          snap_local is not None, str(snap_local))
    src_co = tuple(local.data.vertices[0].co)
    local.data.vertices[0].co = (9.0, 9.0, 9.0)
    before_mods = [m.type for m in local.modifiers]
    ok_apply, msg_apply = OS.apply_snapshot(snap_local, local)
    check('局部修改器：apply_snapshot 成功',
          ok_apply is True, msg_apply)
    check('局部修改器：应用后顶点坐标还原',
          tuple(local.data.vertices[0].co) == src_co,
          f'{tuple(local.data.vertices[0].co)} vs {src_co}')
    check('局部修改器：应用后修改器栈还原',
          [m.type for m in local.modifiers] == before_mods,
          f'{[m.type for m in local.modifiers]} vs {before_mods}')
    check('局部修改器：应用后仍允许拍照',
          OS.mesh_snapshot_block_reason(local) == '')

    # ============================================================ 2) 允许：HC_Root
    P('\n=== 2) 挂在插件角色根 HC_Root 下 → 允许拍照')
    root = HS.char_root_empty(create=True)
    check('角色根空物体已创建且带 hc_char_root',
          root is not None and HS.is_char_root(root) is True, str(root))
    rooted = mk_mesh('guard.rooted')
    rooted.parent = root
    rooted.parent_type = 'OBJECT'
    check('HC_Root 子级：block_reason 为空',
          OS.mesh_snapshot_block_reason(rooted) == '',
          repr(OS.mesh_snapshot_block_reason(rooted)))
    check('HC_Root 子级：poll True',
          OS.CH_OT_snap_create.poll(_FakeCtx(rooted)) is True)
    snap_rooted = OS.create_snapshot(rooted, '角色根')
    check('HC_Root 子级：create_snapshot 成功',
          snap_rooted is not None, str(snap_rooted))
    bpy.ops.curve_hair.snap_show(name=snap_rooted.name, toggle=False)
    res_apply = bpy.ops.curve_hair.snap_apply(name=snap_rooted.name)
    check('HC_Root 子级：应用算子成功', res_apply == {'FINISHED'}, str(res_apply))
    OS.show_original(rooted)

    # ============================================================ 3) 外部父级
    P('\n=== 3) 外部父级（空物体 / 骨架 / 另一个网格）→ 三层一致拦截')
    ext_empty = mk_empty('guard.extEmpty')
    arm_parent = mk_armature('guard.parentArm')
    other_mesh = mk_mesh('guard.parentMesh')
    parent_cases = [
        ('普通空物体', ext_empty),
        ('骨架', arm_parent),
        ('另一个网格', other_mesh),
    ]
    panel_parent_mesh = None
    for label, par in parent_cases:
        ob = mk_mesh(f'guard.par.{label}')
        ob.parent = par
        ob.parent_type = 'OBJECT'
        reason = OS.mesh_snapshot_block_reason(ob)
        check(f'{label}父级：返回非空拦截原因', bool(reason), reason)
        check(f'{label}父级：原因包含父级名', par.name in reason, reason)
        check(f'{label}父级：create_snapshot 返回 None',
              OS.create_snapshot(ob) is None)
        check(f'{label}父级：poll False',
              OS.CH_OT_snap_create.poll(_FakeCtx(ob)) is False)
        op_self = _FakeOpSelf(name=ob.name)
        res = OS.CH_OT_snap_create.execute(op_self, _FakeCtx(ob))
        check(f'{label}父级：execute CANCELLED + WARNING',
              res == {'CANCELLED'}
              and any(m[0] == {'WARNING'} and par.name in m[1]
                      for m in op_self.msgs),
              f'{res} {op_self.msgs}')
        if label == '普通空物体':
            panel_parent_mesh = ob

    # ---- 面板：错误提示 + 拍快照按钮真正禁用 + 已有快照保留
    pre = mk_mesh('guard.parent.panel')
    pre_snap = OS.create_snapshot(pre, '父级前')
    pre.parent = ext_empty
    check('面板用例外层快照已存在', pre_snap is not None, str(pre_snap))
    root_lay, rec = draw_panel(pre, sc)
    all_labels = labels_of(rec)
    create_ops = ops_of(rec, 'curve_hair.snap_create')
    warn_rows = [n for n in walk(root_lay) if n.alert]
    check('外部父级面板：画出含父级名的错误提示',
          any('父级' in t and ext_empty.name in t for t in all_labels),
          str(all_labels))
    check('外部父级面板：提示行 alert=True',
          bool(warn_rows), str([n.alert for n in walk(root_lay)]))
    check('外部父级面板：存在「拍快照」按钮',
          len(create_ops) == 1, str([o.idname for o in ops_of(rec)]))
    check('外部父级面板：拍快照按钮位于 enabled=False 的子容器',
          create_ops and create_ops[0].layout.enabled is False
          and create_ops[0].container_enabled is False,
          str([(o.container_enabled, o.layout.enabled)
               for o in create_ops]))
    show_ops = ops_of(rec, 'curve_hair.snap_show')
    check('外部父级面板：已有快照列表照常显示',
          any(o.name == pre_snap.name for o in show_ops),
          str([(o.name, o.text) for o in show_ops]))

    # ============================================================ 4) 修改器外部依赖
    P('\n=== 4) 外部修改器依赖逐一拦截 + 清引用 / 移除后恢复')
    ext = mk_mesh('guard.extTarget')
    lat = mk_lattice('guard.extLattice')
    gn_obj, gn_obj_ident = mk_gn_group('GuardGN_Obj', 'TargetObj',
                                       'NodeSocketObject')
    gn_col, gn_col_ident = mk_gn_group('GuardGN_Col', 'TargetCol',
                                       'NodeSocketCollection')
    ext_col = bpy.data.collections.new('guard.extCollection')

    def _armature(ob):
        m = ob.modifiers.new('Armature', 'ARMATURE')
        m.object = arm_parent      # Armature 修改器只接受 ARMATURE 对象
        return m, 'object'

    def _mirror(ob):
        m = ob.modifiers.new('Mirror', 'MIRROR')
        m.mirror_object = ext
        return m, 'mirror_object'

    def _shrinkwrap(ob):
        m = ob.modifiers.new('Shrinkwrap', 'SHRINKWRAP')
        m.target = ext
        return m, 'target'

    def _boolean(ob):
        m = ob.modifiers.new('Boolean', 'BOOLEAN')
        m.object = ext
        return m, 'object'

    def _lattice(ob):
        m = ob.modifiers.new('Lattice', 'LATTICE')
        m.object = lat
        return m, 'object'

    def _surface_deform(ob):
        m = ob.modifiers.new('SurfaceDeform', 'SURFACE_DEFORM')
        m.target = ext
        return m, 'target'

    def _mesh_deform(ob):
        m = ob.modifiers.new('MeshDeform', 'MESH_DEFORM')
        m.object = ext
        return m, 'object'

    def _data_transfer(ob):
        m = ob.modifiers.new('DataTransfer', 'DATA_TRANSFER')
        m.object = ext
        return m, 'object'

    def _array(ob):
        m = ob.modifiers.new('Array', 'ARRAY')
        m.offset_object = ext
        return m, 'offset_object'

    def _gn_obj(ob):
        m = ob.modifiers.new('GNobj', 'NODES')
        m.node_group = gn_obj
        m.properties.inputs[gn_obj_ident]['value'] = ext
        return m, None

    def _gn_col(ob):
        m = ob.modifiers.new('GNcol', 'NODES')
        m.node_group = gn_col
        try:
            m.properties.inputs[gn_col_ident]['value'] = ext_col
        except Exception:
            m.properties.inputs[gn_col_ident].value = ext_col
        return m, None

    # (展示名, builder, 可清空引用恢复?, 期望提示中的外部名)
    dep_cases = [
        ('Armature', _armature, True, arm_parent.name),
        ('Mirror(mirror_object)', _mirror, True, ext.name),
        ('Shrinkwrap(target)', _shrinkwrap, True, ext.name),
        ('Boolean(object)', _boolean, True, ext.name),
        ('Lattice(object)', _lattice, True, lat.name),
        ('SurfaceDeform', _surface_deform, False, ext.name),
        ('MeshDeform', _mesh_deform, False, ext.name),
        ('DataTransfer(object)', _data_transfer, True, ext.name),
        ('Array(offset_object)', _array, True, ext.name),
        ('GeometryNodes(NodeSocketObject)', _gn_obj, True, ext.name),
        ('GeometryNodes(NodeSocketCollection)', _gn_col, True,
         ext_col.name),
    ]

    for label, build, can_clear, expect_name in dep_cases:
        ob = mk_mesh(f'guard.mod.{label}')
        m, clear_attr = build(ob)
        reason = OS.mesh_snapshot_block_reason(ob)
        check(f'{label}：返回非空拦截原因', bool(reason), reason)
        check(f'{label}：提示含修改器名与外部对象名',
              m.name in reason and expect_name in reason, reason)
        check(f'{label}：create_snapshot 返回 None',
              OS.create_snapshot(ob) is None)
        check(f'{label}：poll False',
              OS.CH_OT_snap_create.poll(_FakeCtx(ob)) is False)

        if can_clear:
            if clear_attr:
                setattr(m, clear_attr, None)
            else:
                ident = gn_obj_ident if m.node_group == gn_obj else gn_col_ident
                try:
                    m.properties.inputs[ident]['value'] = None
                except Exception:
                    try:
                        m.properties.inputs[ident].value = None
                    except Exception:
                        pass
            check(f'{label}：清空引用后立即恢复允许拍照',
                  OS.mesh_snapshot_block_reason(ob) == '',
                  repr(OS.mesh_snapshot_block_reason(ob)))
        # 移除修改器 → 一定恢复
        try:
            ob.modifiers.remove(m)
        except Exception:
            pass
        check(f'{label}：移除修改器后恢复允许拍照',
              OS.mesh_snapshot_block_reason(ob) == '',
              repr(OS.mesh_snapshot_block_reason(ob)))
        check(f'{label}：恢复后 poll True',
              OS.CH_OT_snap_create.poll(_FakeCtx(ob)) is True)
        check(f'{label}：恢复后 create_snapshot 成功',
              OS.create_snapshot(ob) is not None)

    # 绑定型修改器：清空 target 仍拦截
    bind = mk_mesh('guard.mod.bind.still')
    bm = bind.modifiers.new('SurfaceDeform', 'SURFACE_DEFORM')
    bm.target = ext
    check('绑定型前置：已拦截',
          OS.mesh_snapshot_block_reason(bind) != '')
    bm.target = None
    check('绑定型：清空 target 仍拦截（黑名单语义）',
          OS.mesh_snapshot_block_reason(bind) != '',
          OS.mesh_snapshot_block_reason(bind))

    # 汇总去重 + 多个依赖同时提示
    multi = mk_mesh('guard.mod.multi')
    multi.modifiers.new('Armature', 'ARMATURE').object = arm_parent
    multi.modifiers.new('Array', 'ARRAY').offset_object = ext
    multi.modifiers.new('Lattice', 'LATTICE').object = lat
    reason_multi = OS.mesh_snapshot_block_reason(multi)
    check('多依赖：提示同时包含全部修改器',
          'Armature' in reason_multi and 'Array' in reason_multi
          and 'Lattice' in reason_multi, reason_multi)
    check('多依赖：各自带上外部对象名',
          arm_parent.name in reason_multi and ext.name in reason_multi
          and lat.name in reason_multi, reason_multi)

    # 同一修改器的两个指针指向同一对象：汇总必须去重
    dup = mk_mesh('guard.mod.dedupe')
    warp = dup.modifiers.new('Warp', 'WARP')
    warp.object_from = ext
    warp.object_to = ext
    reason_dup = OS.mesh_snapshot_block_reason(dup)
    check('同修改器双指针 → 同一依赖只提示一次',
          reason_dup.count(ext.name) == 1, reason_dup)

    # ============================================================ 5) 曲线不受影响
    P('\n=== 5) 发型曲线（CURVE + C&T 轮廓）不受网格限制影响')
    hair = mk_curve('guard.hair')
    prof = mk_prof('guard.prof')
    add_c2t(hair, prof)
    check('发型曲线：block_reason 为空',
          OS.mesh_snapshot_block_reason(hair) == '')
    check('发型曲线：poll True',
          OS.CH_OT_snap_create.poll(_FakeCtx(hair)) is True)
    hair_snap = OS.create_snapshot(hair, '曲线')
    check('发型曲线：create_snapshot 成功', hair_snap is not None, str(hair_snap))
    check('发型曲线：快照含轮廓副本',
          bool(hair_snap.get(OS.SNAP_PROFILE)), str(hair_snap.get(OS.SNAP_PROFILE)))
    old_co = tuple(hair.data.splines[0].points[1].co)
    hair.data.splines[0].points[1].co = (0.5, 0.7, 0.9, 1)
    ok_curve, msg_curve = OS.apply_snapshot(hair_snap, hair)
    check('发型曲线：apply_snapshot 成功', ok_curve is True, msg_curve)
    check('发型曲线：应用后曲线点还原',
          tuple(hair.data.splines[0].points[1].co) == old_co,
          f'{tuple(hair.data.splines[0].points[1].co)} vs {old_co}')

    # ============================================================ 6) 形态键
    P('\n=== 6) 形态键（Basis + 表情键）原生快照还原')
    sk = mk_mesh('guard.shapekeys')
    sk.shape_key_add(name='Basis')
    smile = sk.shape_key_add(name='Smile')
    smile.data[0].co = (0.2, 0.1, 0.3)
    smile.value = 0.8
    check('形态键：前置（Basis + Smile）',
          [k.name for k in sk.data.shape_keys.key_blocks] == ['Basis', 'Smile']
          and abs(smile.value - 0.8) < 1e-6,
          str([k.name for k in sk.data.shape_keys.key_blocks]))
    sk_snap = OS.create_snapshot(sk, '形态键')
    check('形态键：快照保留 Shape Keys',
          sk_snap is not None and sk_snap.data.shape_keys is not None, str(sk_snap))
    # 改动：基础顶点 + 形态键顶点 + 权重 + 再删/加一个键
    sk.data.vertices[0].co = (9.0, 9.0, 9.0)
    sk.data.shape_keys.key_blocks['Smile'].data[0].co = (7.0, 7.0, 7.0)
    sk.data.shape_keys.key_blocks['Smile'].value = 0.1
    sk.shape_key_add(name='TempKey')
    ok_sk, msg_sk = OS.apply_snapshot(sk_snap, sk)
    check('形态键：apply_snapshot 成功', ok_sk is True, msg_sk)
    names_after = [k.name for k in sk.data.shape_keys.key_blocks]
    check('形态键：应用后键列表完整还原',
          names_after == ['Basis', 'Smile'], str(names_after))
    check('形态键：应用后基础顶点还原',
          close(tuple(sk.data.vertices[0].co), (0.0, 0.0, 0.0)),
          str(tuple(sk.data.vertices[0].co)))
    check('形态键：应用后形态键顶点还原',
          close(tuple(sk.data.shape_keys.key_blocks['Smile'].data[0].co),
                (0.2, 0.1, 0.3)),
          str(tuple(sk.data.shape_keys.key_blocks['Smile'].data[0].co)))
    check('形态键：应用后权重还原',
          abs(sk.data.shape_keys.key_blocks['Smile'].value - 0.8) < 1e-6,
          str(sk.data.shape_keys.key_blocks['Smile'].value))

    # ============================================================ 7) ARMATURE 面板
    P('\n=== 7) 选中 ARMATURE 绘制面板不崩 + 友好提示 + 底部总览')
    try:
        arm_lay, arm_rec = draw_panel(arm_parent, sc)
        arm_ok = True
        arm_err = ''
    except Exception as e:
        arm_ok = False
        arm_err = f'{type(e).__name__}: {e}'
        arm_rec = []
    arm_labels = labels_of(arm_rec)
    check('ARMATURE：Panel.draw 不抛异常', arm_ok, arm_err)
    check('ARMATURE：显示「骨骼对象暂不支持快照」',
          any('骨骼对象暂不支持快照' in t for t in arm_labels),
          str(arm_labels))
    check('ARMATURE：不画拍快照按钮',
          not ops_of(arm_rec, 'curve_hair.snap_create'),
          str([o.idname for o in ops_of(arm_rec)]))
    check('ARMATURE：仍绘制底部总览（有快照时）',
          any(o.idname == 'curve_hair.snap_toggle_overview'
              for o in ops_of(arm_rec)),
          str([o.idname for o in ops_of(arm_rec)]))

    # ============================================================ 8) 只读 / 图标
    P('\n=== 8) 拦截函数只读 / Panel.draw 只读（AST）/ 图标枚举')
    ro = mk_mesh('guard.readonly')
    ro.modifiers.new('Mirror', 'MIRROR').mirror_object = ext
    ro.parent = ext_empty
    before_ob_keys = set(ro.keys())
    before_sc = set(sc.keys())
    before_parent = ro.parent
    before_mods = [(m.name, m.type) for m in ro.modifiers]
    before_loc = tuple(ro.location)
    for _ in range(3):
        OS.mesh_snapshot_block_reason(ro)
    check('拦截函数：不改对象自定义属性', set(ro.keys()) == before_ob_keys,
          f'{before_ob_keys} -> {set(ro.keys())}')
    check('拦截函数：不改 scene 自定义属性', set(sc.keys()) == before_sc)
    check('拦截函数：不改父级', ro.parent is before_parent)
    check('拦截函数：不改修改器',
          [(m.name, m.type) for m in ro.modifiers] == before_mods)
    check('拦截函数：不改变换', tuple(ro.location) == before_loc)

    src_path = os.path.join(ROOT, 'src', 'curve_hair', 'object_snapshots.py')
    with open(src_path, 'r', encoding='utf-8') as f:
        src = f.read()
    src_tree = ast.parse(src)

    panel_cls = next((n for n in src_tree.body
                      if isinstance(n, ast.ClassDef)
                      and n.name == 'CH_PT_object_snaps'), None)
    draw_fn = next((n for n in (panel_cls.body if panel_cls else [])
                    if isinstance(n, ast.FunctionDef) and n.name == 'draw'), None)
    writes = []
    if draw_fn is not None:
        for node in ast.walk(draw_fn):
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            else:
                targets = []
            for t in targets:
                if isinstance(t, ast.Subscript):
                    writes.append(f'line {node.lineno}')
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in {'setattr', 'delattr'}:
                writes.append(f'line {node.lineno}:{node.func.id}')
    check('AST：Panel.draw 不写 ob[...] / scene[...]', not writes, str(writes))

    before_sc2 = set(sc.keys())
    before_ob2 = set(ro.keys())
    try:
        draw_panel(ro, sc)
        real_ok = True
        real_err = ''
    except Exception as e:
        real_ok = False
        real_err = f'{type(e).__name__}: {e}'
    check('真实调用 Panel.draw（父级 + 外部修改器）不抛异常', real_ok, real_err)
    check('Panel.draw 前后 scene 自定义属性未变', set(sc.keys()) == before_sc2)
    check('Panel.draw 前后对象自定义属性未变', set(ro.keys()) == before_ob2)

    icons = set(re.findall(r"icon='([A-Z0-9_]+)'", src), )
    valid = set()
    for fn_name in ('operator', 'label'):
        fn = bpy.types.UILayout.bl_rna.functions.get(fn_name)
        if fn is None:
            continue
        valid |= {i.identifier for i in fn.parameters['icon'].enum_items}
    BAD_ICONS = sorted(icons - valid)
    check('Blender 5.2 图标枚举：BAD_ICONS: []', BAD_ICONS == [],
          f'BAD_ICONS: {BAD_ICONS}')
    for must in ('ERROR', 'INFO', 'ADD', 'CHECKMARK', 'TRASH'):
        check(f'使用到合法图标 {must}', must in icons and must in valid)

    # 收尾
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass
    try:
        HS.apply_view_mode('MESH')
    except Exception:
        pass
    curve_hair.unregister()


def walk(node):
    yield node
    for c in node.children:
        for n in walk(c):
            yield n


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
