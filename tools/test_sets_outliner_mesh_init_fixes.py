"""v0.69.0 第 5 项 Bug 修复回归测试。

覆盖：
  A. hair_outliner：exclude 集合选中不崩、视图模式属性读写、过滤框、
     分组重命名判重/保留稳定 id、颜色读取与角度显示、图标合法性
  B. mesh_tools：隐藏对象/EDIT 模式着色、选区不污染、根集合对象纳管、
     多修改器全清、shade_state 短路
  C. hair_sets：闭眼闭环、JUST_ADOPTED、根集合 resync、严格标记、
     remove_group 显隐、失效指针清理、轮廓不自动纳管
  D. hair_init：连续创建 / Cube EDIT 调用、同名非几何节点组、异常清理、
     着色同步

blender -b --factory-startup -P tools/test_sets_outliner_mesh_init_fixes.py
"""
import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))

OUT = os.path.join(ROOT, '_test_sets_outliner_mesh_init_fixes.txt')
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


# ---------------------------------------------------------------- 小工具

def mkcurve(nm):
    import bpy
    cc = bpy.data.curves.new(nm, 'CURVE')
    cc.dimensions = '3D'
    ss = cc.splines.new('POLY')
    ss.points.add(1)
    for i in range(2):
        ss.points[i].co = (0.5, 0, i * 0.4, 1)
    ob = bpy.data.objects.new(nm, cc)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def mkbox(nm):
    import bpy
    me = bpy.data.meshes.new(nm)
    me.from_pydata(
        [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
         (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)],
        [], [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    me.update()
    ob = bpy.data.objects.new(nm, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def find_lc(lc, target):
    if lc.collection == target:
        return lc
    for ch in lc.children:
        r = find_lc(ch, target)
        if r is not None:
            return r
    return None


def list_mode(objs):
    """对象当前是否处于编辑模式（非活动对象正常返回 OBJECT）。"""
    return {o.name: o.mode for o in objs}


# ---------------------------------------------------------------- 假布局

class _FakeOp:
    def __init__(self, rec, idname, kw):
        self.rec = rec
        self.idname = idname
        self.kw = kw

    def __setattr__(self, k, v):
        if k in ('rec', 'idname', 'kw'):
            object.__setattr__(self, k, v)
        else:
            self.kw[k] = v


class _FakeLayout:
    def __init__(self, rec=None):
        self.rec = rec if rec is not None else []

    def _child(self):
        return _FakeLayout(self.rec)

    def row(self, align=False):
        return self._child()

    def column(self, align=False):
        return self._child()

    def box(self):
        return self._child()

    def separator(self):
        pass

    def label(self, text='', icon='NONE'):
        self.rec.append(('label', text, icon))

    def operator(self, idname, **kw):
        self.rec.append(('op', idname, kw.get('text', ''), kw.get('icon', '')))
        return _FakeOp(self.rec, idname, kw)

    def prop(self, *a, **k):
        pass


class _FakeCtx:
    def __init__(self, scene):
        self.scene = scene


def drawn_texts(rec):
    return [r[1] if r[0] == 'label' else r[2]
            for r in rec if r[0] in ('label', 'op')]


def drawn_ops(rec):
    return [r[1] for r in rec if r[0] == 'op']


# ---------------------------------------------------------------- 测试主体

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import hair_outliner as HO
    from curve_hair import mesh_tools as MT
    from curve_hair import hair_init as HI

    sc = bpy.context.scene
    vl = bpy.context.view_layer

    # ============ 0) 图标名合法性（Blender 5.2）
    P('\n=== 0) 图标合法性')
    icons = {
        'ADD', 'BLANK1', 'CHECKBOX_HLT', 'CHECKBOX_DEHLT', 'COLOR',
        'CURVE_DATA', 'DISCLOSURE_TRI_DOWN', 'DISCLOSURE_TRI_RIGHT',
        'HIDE_OFF', 'HIDE_ON', 'IMPORT', 'INFO', 'MOD_CURVE',
        'MOD_MESHDEFORM', 'MOD_SUBSURF', 'MOD_SMOOTH', 'MOD_LATTICE',
        'MESH_DATA', 'OBJECT_DATA', 'OUTLINER_COLLECTION', 'PRESET',
        'RESTRICT_VIEW_OFF', 'SHADING_SOLID', 'VIEWZOOM', 'X',
    }
    try:
        enum = bpy.types.UILayout.bl_rna.functions['operator'] \
            .parameters['icon'].enum_items
        valid_icons = {i.identifier for i in enum}
    except Exception as e:
        valid_icons = set()
        P('  读取图标枚举失败:', e)
    check('读到 Blender 图标枚举', bool(valid_icons), str(len(valid_icons)))
    bad_icons = sorted(icons - valid_icons)
    check('相关模块图标名全部合法', not bad_icons, str(bad_icons))

    # ============ 1) 已存在的无标记 HC 集合绝不复用
    P('\n=== 1) 严格标记：不复用用户的 HC 集合')
    user_root = bpy.data.collections.new(HS.ROOT_NAME)
    sc.collection.children.link(user_root)
    user_prof = bpy.data.collections.new(HS.PROFILES_COLL_NAME)
    sc.collection.children.link(user_prof)
    check('用户集合初始无标记',
          not user_root.get('hc_root') and not user_prof.get('hc_profiles'))

    root = HS.root_collection()
    check('插件根集合不是用户的同名集合', root is not user_root,
          f'{root.name} vs {user_root.name}')
    check('插件根集合带 hc_root 标记', bool(root.get('hc_root')))
    check('插件根集合名避让了用户集合', root.name != HS.ROOT_NAME, root.name)

    pc = HS.profiles_collection()
    check('轮廓集合不是用户的同名集合', pc is not user_prof,
          f'{pc.name} vs {user_prof.name}')
    check('轮廓集合带 hc_profiles 标记', bool(pc.get('hc_profiles')))
    check('轮廓集合名避让了用户集合', pc.name != HS.PROFILES_COLL_NAME, pc.name)
    check('轮廓集合挂在插件根集合下', pc.name in root.children)
    check('用户根集合没被标记/改名',
          not user_root.get('hc_root') and user_root.name == HS.ROOT_NAME)
    check('用户轮廓集合没被标记/改名',
          not user_prof.get('hc_profiles')
          and user_prof.name == HS.PROFILES_COLL_NAME)

    # find_group_coll 必须校验标记【等于】短名，不能只判 truthy
    fake_group = bpy.data.collections.new('HC_amb')
    sc.collection.children.link(fake_group)
    fake_group[HS.GROUP_TAG] = '别的组'
    check('find_group_coll 不接受标记不匹配的集合',
          HS.find_group_coll('amb') is None,
          str(HS.find_group_coll('amb')))
    bpy.data.collections.remove(fake_group)

    # ============ 2) 视图模式 Scene 属性读写
    P('\n=== 2) scene.hc_view_mode 读写')
    try:
        cur = sc.hc_view_mode
        read_ok = isinstance(cur, str) and cur in HS.VIEW_MODES_KEYS
        read_err = ''
    except Exception as e:
        cur = None
        read_ok = False
        read_err = f'{type(e).__name__}: {e}'
    check('读取 hc_view_mode 返回合法字符串 key（不抛 TypeError）',
          read_ok, f'{cur!r} {read_err}')

    try:
        sc.hc_view_mode = 'CURVE'
        write_ok = True
        write_err = ''
    except Exception as e:
        write_ok = False
        write_err = f'{type(e).__name__}: {e}'
    check('写入 hc_view_mode 不抛异常', write_ok, write_err)
    check('写入后 IDProp 存字符串 CURVE',
          sc.get(HS.VIEW_MODE_KEY) == 'CURVE', str(sc.get(HS.VIEW_MODE_KEY)))
    check('写入后视图模式生效', HS.current_view_mode() == 'CURVE',
          HS.current_view_mode())
    sc.hc_view_mode = 'MESH'
    check('切回 MESH 仍正常', HS.current_view_mode() == 'MESH',
          HS.current_view_mode())

    # ============ 3) exclude 集合里的对象选中不崩
    P('\n=== 3) select_object 对 exclude 集合')
    HS.ensure_group('排除组')
    exc_ob = mkcurve('excl.curve')
    HS.move_object_to_group(exc_ob, '排除组')
    HS.tag_object(exc_ob, HS.T_CURVE, '排除组')
    lc = find_lc(vl.layer_collection, HS.get_group('排除组'))
    lc.exclude = True
    vl.update()
    check('对象被排除出视图层', exc_ob.name not in vl.objects)
    try:
        res = bpy.ops.curve_hair.select_object('EXEC_DEFAULT', name=exc_ob.name)
        crashed = False
    except Exception as e:
        res = None
        crashed = True
        P('  崩溃:', e)
    check('排除集合里的对象选中返回 CANCELLED', res == {'CANCELLED'}, str(res))
    check('排除集合里的对象选中不崩溃', not crashed)
    lc.exclude = False
    vl.update()

    # ============ 4) 过滤框：对象名 / 分组名
    P('\n=== 4) 大纲过滤')
    HS.ensure_group('过滤组')
    HS.ensure_group('别的组')
    fa = mkcurve('filter.alpha')
    fb = mkcurve('filter.beta')
    fg = mkcurve('other.gamma')
    HS.move_object_to_group(fa, '过滤组')
    HS.move_object_to_group(fb, '过滤组')
    HS.move_object_to_group(fg, '别的组')
    HS.tag_object(fa, HS.T_CURVE, '过滤组')
    HS.tag_object(fb, HS.T_CURVE, '过滤组')
    HS.tag_object(fg, HS.T_CURVE, '别的组')
    ctx = _FakeCtx(sc)

    sc[HO.FILTER_KEY] = 'alpha'
    rec = _FakeLayout()
    HO.draw_outliner(rec, ctx)
    texts = drawn_texts(rec.rec)
    check('按对象名过滤：命中对象被画出',
          any('filter.alpha' in t for t in texts), str(texts))
    check('按对象名过滤：同组未命中对象不画',
          not any('filter.beta' in t for t in texts), str(texts))
    check('按对象名过滤：仍显示所属分组行',
          any('过滤组' in t for t in texts), str(texts))
    check('按对象名过滤：无关分组不画',
          not any('别的组' in t or 'other.gamma' in t for t in texts),
          str(texts))

    sc[HO.FILTER_KEY] = '过滤组'
    rec = _FakeLayout()
    HO.draw_outliner(rec, ctx)
    texts = drawn_texts(rec.rec)
    check('按分组名过滤：组内对象全部显示（alpha）',
          any('filter.alpha' in t for t in texts), str(texts))
    check('按分组名过滤：组内对象全部显示（beta）',
          any('filter.beta' in t for t in texts), str(texts))
    check('按分组名过滤：不显示别的组',
          not any('other.gamma' in t for t in texts), str(texts))

    try:
        del sc[HO.FILTER_KEY]
    except Exception:
        pass

    # ============ 5) 分组重命名：判重 + 稳定 id
    P('\n=== 5) 分组重命名')
    HS.ensure_group('renA')
    HS.ensure_group('renB')
    ren_ob = mkcurve('ren.obj')
    HS.move_object_to_group(ren_ob, 'renA')
    HS.tag_object(ren_ob, HS.T_CURVE, 'renA')
    col_a = HS.get_group('renA')
    col_a[HS.GROUP_ID] = 'stable-id-A'

    res = bpy.ops.curve_hair.group_rename(
        'EXEC_DEFAULT', group='renA', name='renB')
    check('撞重名返回 CANCELLED', res == {'CANCELLED'}, str(res))
    check('撞重名不产生双同名组',
          len([c for c in HS.group_collections()
               if c.get(HS.GROUP_TAG) == 'renB']) == 1,
          str(HS.group_names()))
    check('撞重名后原分组保持不变',
          HS.get_group('renA') is col_a and col_a.name == 'HC_renA',
          f'{col_a.name} / {HS.group_names()}')

    res = bpy.ops.curve_hair.group_rename(
        'EXEC_DEFAULT', group='renA', name='renA2')
    check('正常改名 FINISHED', res == {'FINISHED'}, str(res))
    check('改名后集合真名正确', col_a.name == 'HC_renA2', col_a.name)
    check('改名后短名标记正确', col_a.get(HS.GROUP_TAG) == 'renA2',
          str(col_a.get(HS.GROUP_TAG)))
    check('改名后对象归属标记跟着改',
          ren_ob.get(HS.GROUP_OF) == 'renA2', str(ren_ob.get(HS.GROUP_OF)))
    check('改名绝不覆盖稳定 hc_group_id',
          col_a.get(HS.GROUP_ID) == 'stable-id-A', str(col_a.get(HS.GROUP_ID)))

    # ============ 6) mesh_tools：根集合纳管 / 隐藏对象 / 选区 / EDIT
    P('\n=== 6) mesh_tools 修复')
    root_mesh = mkbox('root.managed_mesh')
    root_mesh[HS.TYPE_TAG] = HS.T_MESH
    root.objects.link(root_mesh)
    root_curve = mkcurve('root.managed_curve')
    root_curve[HS.TYPE_TAG] = HS.T_CURVE
    for c in list(root_curve.users_collection):
        c.objects.unlink(root_curve)
    root.objects.link(root_curve)

    check('根集合未分组网格被 managed_meshes 纳管',
          root_mesh in MT.managed_meshes(),
          str([o.name for o in MT.managed_meshes()]))
    check('根集合未分组曲线被 managed_curves 纳管',
          root_curve in MT.managed_curves(),
          str([o.name for o in MT.managed_curves()]))

    HS.ensure_group('网格修复组')
    mta = mkbox('fix.a')
    mtb = mkbox('fix.b')
    for ob in (mta, mtb):
        HS.move_object_to_group(ob, '网格修复组')
        HS.tag_object(ob, HS.T_MESH, '网格修复组')

    HS.apply_view_mode('MESH')
    HS.set_group_visible('网格修复组', False)
    check('网格组已隐藏', mta.hide_viewport is True)

    outsider = mkbox('fix.outside')
    bpy.ops.object.select_all(action='DESELECT')
    outsider.select_set(True)
    vl.objects.active = outsider
    before_sel = {o.name for o in bpy.context.selected_objects}

    r = MT.set_shade('AUTO', angle=0.5)
    check('隐藏分组下 AUTO 生效',
          r['changed'] >= 2 and MT.find_smooth_by_angle(mta) is not None,
          str(r))
    check('AUTO 后隐藏网格面仍为平滑',
          all(p.use_smooth for p in mta.data.polygons))
    check('AUTO 后隐藏状态未被破坏', mta.hide_viewport is True,
          str(mta.hide_viewport))
    after_sel = {o.name for o in bpy.context.selected_objects}
    check('AUTO 不污染选区', after_sel == before_sel,
          f'{before_sel} -> {after_sel}')
    check('AUTO 不污染活动对象', vl.objects.active is outsider,
          getattr(vl.objects.active, 'name', None))

    # 已有节点组时走直接挂载，不应重复叠加
    MT.set_shade('AUTO', angle=0.5)
    n_sba = len([m for m in mta.modifiers
                 if m.type == 'NODES' and m.node_group is not None
                 and MT.SMOOTH_BY_ANGLE in m.node_group.name])
    check('重复 AUTO 不叠加 Smooth by Angle', n_sba == 1, str(n_sba))

    r = MT.set_shade('SMOOTH')
    check('隐藏分组下 SMOOTH 生效',
          all(p.use_smooth for p in mta.data.polygons), str(r))
    check('SMOOTH 后隐藏状态仍保持', mta.hide_viewport is True)
    check('SMOOTH 不污染选区',
          {o.name for o in bpy.context.selected_objects} == before_sel)

    # EDIT 模式：SMOOTH / FLAT / AUTO 都要生效并恢复编辑模式
    HS.set_group_visible('网格修复组', True)
    bpy.ops.object.select_all(action='DESELECT')
    for o in (mta, mtb):
        o.hide_viewport = False
    mta.select_set(True)
    vl.objects.active = mta
    entered = False
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        entered = bpy.context.mode == 'EDIT_MESH'
    except Exception as e:
        P('  进入编辑模式失败:', e)
    check('已进入网格编辑模式', entered, str(bpy.context.mode))

    if entered:
        MT.set_shade('FLAT')
        back_edit = bpy.context.mode == 'EDIT_MESH'
        check('EDIT 模式下 FLAT 后仍处于编辑模式', back_edit,
              str(bpy.context.mode))
        check('EDIT 模式下 FLAT 真正生效',
              not any(p.use_smooth for p in mta.data.polygons))
        MT.set_shade('AUTO', angle=0.5)
        check('EDIT 模式下 AUTO 后仍处于编辑模式',
              bpy.context.mode == 'EDIT_MESH', str(bpy.context.mode))
        check('EDIT 模式下 AUTO 真正生效',
              MT.find_smooth_by_angle(mta) is not None)
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            pass

    # 多个同类修改器一次清干净
    p = MT._find_smooth_by_angle_group()
    if p is not None:
        for _ in range(2):
            mm = mta.modifiers.new(MT.SMOOTH_BY_ANGLE, 'NODES')
            mm.node_group = p
    mta.modifiers.new('Subdivision', 'SUBSURF')
    mta.modifiers.new('Subdivision', 'SUBSURF')
    check('对象上已有 2 个细分',
          len([m for m in mta.modifiers if m.type == 'SUBSURF']) == 2,
          str([m.type for m in mta.modifiers]))
    MT.set_subdiv_uniform(0, mode='MESH')
    check('0 档一次清掉所有细分',
          len([m for m in mta.modifiers if m.type == 'SUBSURF']) == 0,
          str([m.type for m in mta.modifiers]))
    MT.set_shade('SMOOTH')
    check('平滑一次清掉所有 Smooth by Angle',
          not [m for m in mta.modifiers
               if m.type == 'NODES' and m.node_group is not None
               and MT.SMOOTH_BY_ANGLE in m.node_group.name],
          str([m.type for m in mta.modifiers]))

    # shade_state 短路（混合状态）
    mta.data.polygons[0].use_smooth = True
    for pp in mta.data.polygons[1:]:
        pp.use_smooth = False
    mta.data.update()
    check('shade_state 识别 MIXED', MT.shade_state(mta) == 'MIXED',
          MT.shade_state(mta))

    # ============ 7) hair_sets：闭眼闭环 / JUST_ADOPTED
    P('\n=== 7) hair_sets 显隐闭环')
    HS.ensure_group('显隐修复组')
    vc = mkcurve('vis.curve')
    HS.move_object_to_group(vc, '显隐修复组')
    HS.tag_object(vc, HS.T_CURVE, '显隐修复组')
    HS.apply_view_mode('MESH')
    check('MESH 模式下曲线被插件隐藏', vc.hide_viewport is True)

    HS.set_object_hidden(vc, False)       # 用户点「显示」，但模式仍不允许
    check('取消隐藏不反向写 hide_set(True)', vc.hide_get() is False,
          str(vc.hide_get()))
    check('取消隐藏后仍按视图模式隐藏（hide_viewport）',
          vc.hide_viewport is True, str(vc.hide_viewport))
    HS.capture_user_hide()
    check('重新捕获不会把隐藏固化进 hc_obj_hidden',
          vc.get(HS.OBJ_HIDDEN) is None, str(vc.get(HS.OBJ_HIDDEN)))

    # JUST_ADOPTED：眼睛应显示睁开，点一下才按用户意图隐藏
    HS.apply_view_mode('MESH')
    vc[HS.JUST_ADOPTED] = True
    check('JUST_ADOPTED 对象 desired_visible 视为可见',
          HS.desired_visible(vc) is True, str(HS.desired_visible(vc)))
    check('JUST_ADOPTED 对象眼睛为睁开',
          HS.eye_visible(vc) is True, str(HS.eye_visible(vc)))
    HS.set_object_hidden(vc, HS.eye_visible(vc))
    check('点 JUST_ADOPTED 眼睛会清理临时标记',
          vc.get(HS.JUST_ADOPTED) is None,
          str(vc.get(HS.JUST_ADOPTED)))
    check('点 JUST_ADOPTED 眼睛后按用户意图隐藏',
          vc.get(HS.OBJ_HIDDEN) is not None and vc.hide_viewport is True,
          f'flag={vc.get(HS.OBJ_HIDDEN)} hide={vc.hide_viewport}')
    HS.set_object_hidden(vc, False)

    # ============ 8) remove_group 后显隐恢复
    P('\n=== 8) remove_group 显隐恢复')
    HS.ensure_group('删除修复组')
    rc = mkcurve('rm.curve')
    HS.move_object_to_group(rc, '删除修复组')
    HS.tag_object(rc, HS.T_CURVE, '删除修复组')
    HS.apply_view_mode('CURVE')
    HS.set_group_visible('删除修复组', False)
    check('删除前组内曲线隐藏', rc.hide_viewport is True)
    ok_rm = HS.remove_group('删除修复组')
    check('remove_group 成功', ok_rm)
    check('删除后对象回到根集合', rc.name in root.objects)
    check('删除后归属标记清理', rc.get(HS.GROUP_OF) is None,
          str(rc.get(HS.GROUP_OF)))
    check('删除后按当前视图模式重新显隐（可见）',
          rc.hide_viewport is False, str(rc.hide_viewport))

    # ============ 9) resync_all 同步根集合对象
    P('\n=== 9) resync_all 同步根集合')
    HS.apply_view_mode('MESH')
    check('根集合曲线在 MESH 模式下隐藏', root_curve.hide_viewport is True)
    root_curve.hide_viewport = False       # 人为破坏（插件开关层的两项）
    root_curve.hide_render = False
    bad = [b for b in HS.check_consistency() if b['name'] == root_curve.name]
    check('人为破坏后自检能发现根集合对象', bool(bad), str(bad))
    HS.resync_all()
    check('resync_all 修正根集合对象',
          root_curve.hide_viewport is True and root_curve.hide_render is True,
          f'vp={root_curve.hide_viewport} render={root_curve.hide_render}')
    check('resync 后一致性自检为空', not HS.check_consistency(),
          str(HS.check_consistency()))

    # ============ 10) 失效指针清理 + 轮廓不被自动纳管
    P('\n=== 10) 指针清理 / 轮廓跳过')
    HS.ensure_group('指针组')
    stale = mkcurve('stale.curve')
    HS.move_object_to_group(stale, '指针组')
    HS.tag_object(stale, HS.T_CURVE, '指针组')
    HS.prime_known_objects()
    HS.prime_user_hide()
    stale_pid = HS._oid(stale)
    bpy.data.objects.remove(stale, do_unlink=True)
    HS.adopt_new_objects()
    check('删除对象后 _known_object_ids 清理失效指针',
          stale_pid not in HS._known_object_ids)
    check('删除对象后 _last_hide_get 清理失效指针',
          stale_pid not in HS._last_hide_get)

    prof_like = mkcurve('root.profile_like')
    prof_like[HS.TYPE_TAG] = HS.T_PROFILE
    for c in list(prof_like.users_collection):
        c.objects.unlink(prof_like)
    root.objects.link(prof_like)
    prof_like.hide_viewport = True
    HS.prime_known_objects()
    adopted = HS.adopt_new_objects()
    check('轮廓对象不会被自动纳管点亮',
          prof_like.name not in adopted and prof_like.hide_viewport is True,
          f'adopted={adopted} hide={prof_like.hide_viewport}')
    bpy.data.objects.remove(prof_like, do_unlink=True)

    # ============ 11) hair_init：同名非几何节点组
    P('\n=== 11) hair_init 节点组过滤')
    shader_ng = bpy.data.node_groups.new(HI.C2T_GROUP_NAME, 'ShaderNodeTree')
    ng, err = HI.ensure_c2t_group()
    check('同名 Shader 节点组存在时仍能找到几何节点组',
          ng is not None and ng.type == 'GEOMETRY', f'{ng} {err}')
    check('返回的节点组不是那个 Shader 组', ng is not shader_ng)

    # ============ 12) hair_init：连续创建 / 从 Cube EDIT 调用
    P('\n=== 12) hair_init 编辑模式冲突')
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass
    r1 = bpy.ops.curve_hair.create_initial_hair('EXEC_DEFAULT')
    hair1 = bpy.context.view_layer.objects.active
    check('第一次创建 FINISHED', r1 == {'FINISHED'}, str(r1))
    check('第一次创建后进入曲线编辑模式',
          bpy.context.mode == 'EDIT_CURVE', str(bpy.context.mode))
    check('第一次创建的曲线是活动对象',
          hair1 is not None and hair1.type == 'CURVE',
          getattr(hair1, 'name', None))

    r2 = bpy.ops.curve_hair.create_initial_hair('EXEC_DEFAULT')
    hair2 = bpy.context.view_layer.objects.active
    check('连续第二次创建 FINISHED', r2 == {'FINISHED'}, str(r2))
    check('第二次创建后仍处于曲线编辑模式',
          bpy.context.mode == 'EDIT_CURVE', str(bpy.context.mode))
    check('活动对象换成了第二条曲线',
          hair2 is not None and hair2 is not hair1,
          getattr(hair2, 'name', None))
    if hair1 is not None:
        check('旧曲线已回到 OBJECT 模式', hair1.mode == 'OBJECT',
              f'{hair1.name}={hair1.mode}')

    try:
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass

    # 从 Cube 的 EDIT_MESH 模式调用
    cube_me = bpy.data.meshes.new('edit.cube')
    cube_me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)],
                        [(0, 1), (1, 2), (2, 0)], [])
    cube_me.update()
    cube = bpy.data.objects.new('edit.cube', cube_me)
    sc.collection.objects.link(cube)
    bpy.ops.object.select_all(action='DESELECT')
    cube.select_set(True)
    vl.objects.active = cube
    try:
        bpy.ops.object.mode_set(mode='EDIT')
        in_cube_edit = bpy.context.mode == 'EDIT_MESH'
    except Exception as e:
        in_cube_edit = False
        P('  Cube 进入编辑失败:', e)
    check('已进入 Cube 编辑模式', in_cube_edit, str(bpy.context.mode))

    if in_cube_edit:
        r3 = bpy.ops.curve_hair.create_initial_hair('EXEC_DEFAULT')
        check('从 Cube EDIT 调用 FINISHED', r3 == {'FINISHED'}, str(r3))
        check('调用后进入新曲线的编辑模式',
              bpy.context.mode == 'EDIT_CURVE', str(bpy.context.mode))
        check('Cube 已退出编辑模式', cube.mode == 'OBJECT', cube.mode)
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except Exception:
            pass

    # ============ 13) hair_init：中途异常不留孤儿
    P('\n=== 13) hair_init 异常清理')
    before_objs = {o.name for o in bpy.data.objects}
    before_curves = {c.name for c in bpy.data.curves}
    orig_attach = HI._attach_c2t

    def boom(*_a, **_k):
        raise RuntimeError('simulated c2t failure')

    HI._attach_c2t = boom
    raised = False
    try:
        HI.create_initial_hair()
    except RuntimeError:
        raised = True
    except Exception:
        raised = True
    finally:
        HI._attach_c2t = orig_attach
    check('中途失败会抛出异常', raised)
    after_objs = {o.name for o in bpy.data.objects}
    after_curves = {c.name for c in bpy.data.curves}
    check('中途失败不留下对象孤儿', after_objs == before_objs,
          str(sorted(after_objs - before_objs)))
    check('中途失败不留下数据块孤儿', after_curves == before_curves,
          str(sorted(after_curves - before_curves)))

    # ============ 14) hair_init：着色开关打开时同步颜色
    P('\n=== 14) hair_init 颜色同步')
    try:
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass
    HS.set_color_tint(True)
    try:
        rcol = HI.create_initial_hair()
        hair_c = rcol['hair']
        got = tuple(round(c, 3) for c in hair_c.color[:3])
        want = tuple(round(c, 3) for c in HS.DEFAULT_GROUP_COLOR)
        check('着色开启时新曲线同步默认分组颜色', got == want,
              f'{got} vs {want}')
    finally:
        HS.set_color_tint(False)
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
