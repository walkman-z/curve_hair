"""v0.70.0 批次 2：角色大纲 UI 重构 / 侧边栏更名。

覆盖：
  1) 4 个面板统一 bl_category='角色工具'；CH_PT_sets.bl_label='角色集合'
  2) 默认角色树绘制：顶层 6 组 + hair 下 5 个头发子组、缩进递增、折叠/展开
  3) 每个分组行都有五角星 / 选中指示 / 收纳 / 行尾更多；低频操作不再挤行内
  4) 累加 Solo：head + hair_front 同时点亮、顶部横幅、全部取消后恢复
  5) 折叠状态下活动对象所属分组仍高亮；group_select_objects 一键选中/取消
  6) group_add(parent=...) 建子集合并自动展开父组
  7) 过滤框能搜出折叠深层子组里的对象
  8) ARMATURE 对象行用 ARMATURE_DATA 图标，且可被收纳
  9) Panel.draw() 严格只读（AST + 真实调用）+ 全项目图标枚举合法

blender -b --factory-startup -P tools/test_character_outliner_ui.py
"""
import ast
import glob
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_character_outliner_ui.txt')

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


# ---------------------------------------------------------------- 假布局

class _Op:
    """记录算子属性赋值，模拟 layout.operator() 返回值。"""

    def __init__(self):
        object.__setattr__(self, 'kw', {})

    def __setattr__(self, k, v):
        if k == 'kw':
            object.__setattr__(self, k, v)
        else:
            self.kw[k] = v


class _L:
    def __init__(self, rec=None):
        self.rec = rec if rec is not None else []
        self.active = True
        self.alert = False
        self.alignment = 'LEFT'

    def row(self, align=False):
        return _L(self.rec)

    def column(self, align=False):
        return _L(self.rec)

    def box(self):
        return _L(self.rec)

    def separator(self, *a, **k):
        pass

    def label(self, text='', icon='NONE'):
        self.rec.append(('label', text, icon))

    def operator(self, idname, **kw):
        self.rec.append(('op', idname, kw))
        return _Op()

    def prop(self, data, attr, **kw):
        self.rec.append(('prop', str(attr), kw))


def ops_of(rec, idname):
    return [r[2] for r in rec if r[0] == 'op' and r[1] == idname]


def op_of(rec, idname):
    got = ops_of(rec, idname)
    return got[0] if got else None


def labels_of(rec):
    return [r[1] for r in rec if r[0] == 'label']


def texts_of(rec):
    """label 文本 + 算子 text（对象名画在 select_object 的 text 上）。"""
    out = []
    for r in rec:
        if r[0] == 'label':
            out.append(r[1])
        elif r[0] == 'op':
            out.append(r[2].get('text', ''))
    return out


# ---------------------------------------------------------------- 绘制捕获

_CAP = {'groups': {}, 'objects': {}}


def install_capture(HO):
    """包装 _draw_group_row / _draw_object_row，记录每行深度和内容。

    v0.70.0 的树形缩进由 depth 参数控制；直接记录参数比在共享 rec 里数
    BLANK1 更可靠（组行内部还有子 row/column）。
    """
    orig_group = HO._draw_group_row
    orig_obj = HO._draw_object_row

    def group_hook(layout, context, col, **kw):
        rec = []
        orig_group(_L(rec), context, col, **kw)
        name = col.get(HO.HS.GROUP_TAG) or HO.HS.short_name(col)
        _CAP['groups'][name] = {'depth': kw.get('depth', 0), 'rec': rec}
        return orig_group(layout, context, col, **kw)

    def obj_hook(layout, context, ob, group_name, **kw):
        rec = []
        orig_obj(_L(rec), context, ob, group_name, **kw)
        _CAP['objects'][ob.name] = {
            'depth': kw.get('depth', 1),
            'rec': rec,
            'group': group_name,
        }
        return orig_obj(layout, context, ob, group_name, **kw)

    HO._draw_group_row = group_hook
    HO._draw_object_row = obj_hook
    return orig_group, orig_obj


def restore_capture(HO, orig):
    HO._draw_group_row, HO._draw_object_row = orig


def draw_and_capture(HO, context):
    _CAP['groups'].clear()
    _CAP['objects'].clear()
    lay = _L()
    HO.draw_outliner(lay, context)
    return lay


# ---------------------------------------------------------------- AST 只读扫描

def _root_name(node):
    """返回表达式的根标识符（context.scene -> context）。"""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ''


def _attr_text(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return '.'.join(reversed(parts))


def scan_readonly_panel(path):
    """扫描 draw* 函数：禁止 context.scene[...] / sc[...] 这类 ID 写入。"""
    with open(path, 'r', encoding='utf-8') as f:
        tree = ast.parse(f.read(), path)
    bad = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        if not (fn.name == 'draw' or fn.name.startswith('_draw')
                or fn.name.startswith('draw_')):
            continue
        for node in ast.walk(fn):
            targets = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            for t in targets:
                if not isinstance(t, ast.Subscript):
                    continue
                base = t.value
                root = _root_name(base)
                text = _attr_text(base)
                if root in {'sc', 'scene', 'bpy'} or text.endswith('.scene'):
                    bad.append(f'{fn.name}:{node.lineno} {text}[...] = ...')
    return bad


def collect_icon_literals():
    files = glob.glob(os.path.join(ROOT, 'src', 'curve_hair', '*.py'))
    icons = set()
    for p in files:
        with open(p, 'r', encoding='utf-8') as f:
            tree = ast.parse(f.read(), p)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for kw in node.keywords:
                if kw.arg != 'icon':
                    continue
                for sub in ast.walk(kw.value):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        icons.add(sub.value)
    return icons


# ---------------------------------------------------------------- 测试主体

def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import hair_sets as HS
    from curve_hair import hair_outliner as HO
    from curve_hair import panel as PN
    from curve_hair import reference as RF
    from curve_hair import object_snapshots as OS

    sc = bpy.context.scene
    vl = bpy.context.view_layer

    # ============ 0) 全项目图标枚举
    P('\n=== 0) 图标枚举')
    try:
        enum = bpy.types.UILayout.bl_rna.functions['label'] \
            .parameters['icon'].enum_items
        valid_icons = {i.identifier for i in enum}
    except Exception as e:
        valid_icons = set()
        P('  读取图标枚举失败:', e)
    check('读到 UILayout.label 图标枚举', bool(valid_icons), str(len(valid_icons)))

    used = collect_icon_literals()
    bad_icons = sorted(used - valid_icons)
    check('全项目 icon= 字面量全部合法', not bad_icons, f'BAD_ICONS: {bad_icons}')

    required = {
        'SOLO_ON', 'SOLO_OFF', 'RESTRICT_SELECT_OFF', 'RESTRICT_SELECT_ON',
        'INDIRECT_ONLY_ON', 'COLLECTION_COLOR_04', 'OUTLINER_COLLECTION',
        'ARMATURE_DATA', 'MESH_DATA', 'CURVE_DATA', 'DOWNARROW_HLT',
        'BLANK1', 'HIDE_OFF', 'HIDE_ON', 'IMPORT',
    }
    check('本批新增图标全部合法', not (required - valid_icons),
          str(sorted(required - valid_icons)))

    # ============ 1) 面板分类 / 标题
    P('\n=== 1) 侧边栏分类与标题')
    for panel, name in ((PN.CH_PT_profile_tools, '轮廓 Shape'),
                        (HO.CH_PT_sets, '角色集合'),
                        (OS.CH_PT_object_snaps, '对象快照'),
                        (RF.CH_PT_reference, '参考图')):
        check(f'{name} 分类为角色工具', panel.bl_category == '角色工具',
              panel.bl_category)
    check('CH_PT_sets.bl_label == 角色集合',
          HO.CH_PT_sets.bl_label == '角色集合', HO.CH_PT_sets.bl_label)
    check('初始化算子标签为角色集合',
          HO.CH_OT_groups_init.bl_label == '初始化角色集合',
          HO.CH_OT_groups_init.bl_label)
    desc = HO.CH_OT_groups_init.bl_description
    check('初始化描述提到 HC_Root 与角色组',
          'HC_Root' in desc and all(k in desc for k in
                                    ('body', 'head', 'cloth', 'item', '骨骼',
                                     'hair', '前发')),
          desc)

    # ============ 2) 默认角色树
    P('\n=== 2) 默认角色树绘制')
    HS.init_default_groups()
    orig = install_capture(HO)
    try:
        lay = draw_and_capture(HO, bpy.context)
        g = _CAP['groups']
        for name in ('body', 'head', 'cloth', 'item', '骨骼', 'hair'):
            check(f'顶层组「{name}」画出', name in g, str(sorted(g)))
            if name in g:
                check(f'顶层组「{name}」缩进为 0', g[name]['depth'] == 0,
                      str(g[name]['depth']))
        for name in ('hair_front', 'hair_side', 'hair_back',
                     'hair_detail', 'hair_inside'):
            check(f'头发子组「{name}」画出', name in g, str(sorted(g)))
            if name in g:
                check(f'头发子组「{name}」缩进为 1', g[name]['depth'] == 1,
                      str(g[name]['depth']))
        check('hair 缩进小于 hair_front',
              g['hair']['depth'] < g['hair_front']['depth'],
              f"{g['hair']['depth']} < {g['hair_front']['depth']}")

        # 每个分组行都必须有四个核心按钮，且不再行内塞改色/删除
        for name, ent in g.items():
            rec = ent['rec']
            check(f'「{name}」有五角星 Solo',
                  bool(ops_of(rec, 'curve_hair.group_toggle_solo')), str(rec))
            check(f'「{name}」有选中指示',
                  bool(ops_of(rec, 'curve_hair.group_select_objects')), str(rec))
            check(f'「{name}」有收纳按钮',
                  bool(ops_of(rec, 'curve_hair.move_to_group')), str(rec))
            check(f'「{name}」有行尾更多菜单',
                  bool(ops_of(rec, 'curve_hair.group_actions_menu')), str(rec))
            check(f'「{name}」行内不再有改色按钮',
                  not ops_of(rec, 'curve_hair.group_color'), str(rec))
            check(f'「{name}」行内不再有删除按钮',
                  not ops_of(rec, 'curve_hair.group_remove'), str(rec))

        # 折叠 / 展开 hair
        HO.toggle_expanded('hair')
        draw_and_capture(HO, bpy.context)
        check('折叠 hair 后不画 hair_front',
              'hair_front' not in _CAP['groups'], str(sorted(_CAP['groups'])))
        check('折叠 hair 后仍画 hair',
              'hair' in _CAP['groups'], str(sorted(_CAP['groups'])))
        HO.toggle_expanded('hair')
        draw_and_capture(HO, bpy.context)
        check('展开 hair 后重新画出 hair_front',
              'hair_front' in _CAP['groups'], str(sorted(_CAP['groups'])))

        # ============ 3) 活动对象高亮（body 折叠也不丢定位）
        P('\n=== 3) 折叠时选中高亮')
        body_ob = mkbox('ui.body_mesh')
        HS.move_object_to_group(body_ob, 'body')
        HS.tag_object(body_ob, HS.T_MESH, 'body')
        bpy.ops.object.select_all(action='DESELECT')
        body_ob.select_set(True)
        vl.objects.active = body_ob
        HO.set_expanded('body', False)
        draw_and_capture(HO, bpy.context)
        body_row = _CAP['groups']['body']['rec']
        ind = op_of(body_row, 'curve_hair.group_select_objects')
        check('折叠时 body 组选中指示高亮',
              ind is not None and ind.get('depress') is True,
              str(ind))
        check('折叠时 body 组指示图标切换',
              ind is not None
              and ind.get('icon') == 'RESTRICT_SELECT_OFF',
              str(ind.get('icon') if ind else None))
        name_icons = [r[2] for r in body_row if r[0] == 'label' and r[1] == 'body']
        check('活动对象所在组名使用醒目标识',
              'COLLECTION_COLOR_04' in name_icons, str(name_icons))
        check('折叠 body 时不画组内对象',
              'ui.body_mesh' not in _CAP['objects'],
              str(sorted(_CAP['objects'])))
        HO.set_expanded('body', True)

        # ============ 4) 一键选中 / 取消选中整组
        P('\n=== 4) group_select_objects')
        cloth_a = mkbox('ui.cloth_a')
        cloth_b = mkbox('ui.cloth_b')
        for ob in (cloth_a, cloth_b):
            HS.move_object_to_group(ob, 'cloth')
            HS.tag_object(ob, HS.T_MESH, 'cloth')
        bpy.ops.object.select_all(action='DESELECT')
        res = bpy.ops.curve_hair.group_select_objects(
            'EXEC_DEFAULT', group='cloth')
        sel = {o.name for o in bpy.context.selected_objects}
        check('选组算子执行成功', res == {'FINISHED'}, str(res))
        check('一键选中 cloth 内对象',
              {'ui.cloth_a', 'ui.cloth_b'} <= sel, str(sel))
        check('选组后设置了活动对象',
              vl.objects.active is not None,
              getattr(vl.objects.active, 'name', None))
        res2 = bpy.ops.curve_hair.group_select_objects(
            'EXEC_DEFAULT', group='cloth')
        sel2 = {o.name for o in bpy.context.selected_objects}
        check('再点一次取消选中', res2 == {'FINISHED'}
              and 'ui.cloth_a' not in sel2 and 'ui.cloth_b' not in sel2,
              f'{res2} {sel2}')

        # ============ 5) 累加 Solo
        P('\n=== 5) 累加 Solo')
        HS.set_group_visible('hair_back', False)
        bpy.ops.curve_hair.group_toggle_solo('EXEC_DEFAULT', group='head')
        bpy.ops.curve_hair.group_toggle_solo('EXEC_DEFAULT', group='hair_front')
        check('head 与 hair_front 同时点亮',
              HS.group_solo('head') and HS.group_solo('hair_front'),
              str([c.name for c in HS.solo_groups()]))
        lay_solo = draw_and_capture(HO, bpy.context)
        texts = labels_of(lay_solo.rec)
        check('顶部出现独显提示',
              any('独显中：2 个集合' in t for t in texts), str(texts))
        check('顶部有全部取消按钮',
              bool(ops_of(lay_solo.rec, 'curve_hair.group_clear_solo')),
              str([r for r in lay_solo.rec if r[0] == 'op'][:5]))
        head_star = op_of(_CAP['groups']['head']['rec'],
                          'curve_hair.group_toggle_solo')
        check('head 五角星为点亮态',
              head_star is not None
              and head_star.get('icon') == 'SOLO_ON'
              and head_star.get('depress') is True,
              str(head_star))
        bpy.ops.curve_hair.group_clear_solo('EXEC_DEFAULT')
        check('全部取消后无 Solo',
              not HS.any_solo_active(),
              str([c.name for c in HS.solo_groups()]))
        check('取消后 hair_back 眼睛保持原状态（闭眼）',
              HS.group_visible('hair_back') is False)
        lay_clear = draw_and_capture(HO, bpy.context)
        check('取消后顶部横幅消失',
              not any('独显中' in t for t in labels_of(lay_clear.rec)),
              str(labels_of(lay_clear.rec)))

        # ============ 6) 新建子集合自动展开父组
        P('\n=== 6) group_add(parent=...)')
        HO.set_expanded('cloth', False)
        res = bpy.ops.curve_hair.group_add(
            'EXEC_DEFAULT', name='jacket', parent='cloth')
        check('新建子集合成功', res == {'FINISHED'}, str(res))
        jacket = HS.get_group('jacket')
        cloth = HS.get_group('cloth')
        check('jacket 挂在 cloth 下',
              jacket is not None and jacket.name in cloth.children,
              str([c.name for c in cloth.children]))
        check('父组 cloth 自动展开', HO.is_expanded('cloth') is True,
              str(HO.is_expanded('cloth')))
        draw_and_capture(HO, bpy.context)
        check('子集合行缩进为 1',
              _CAP['groups'].get('jacket', {}).get('depth') == 1,
              str(_CAP['groups'].get('jacket', {})))

        # ============ 7) 深层过滤
        P('\n=== 7) 深层树过滤')
        pocket = HS.ensure_group('pocket', parent='jacket')
        check('三层子集合创建成功', pocket is not None)
        deep = mkbox('ui.deep_button')
        HS.move_object_to_group(deep, 'pocket')
        HS.tag_object(deep, HS.T_MESH, 'pocket')
        for nm in ('cloth', 'jacket', 'pocket'):
            HO.set_expanded(nm, False)
        sc[HO.FILTER_KEY] = 'deep_button'
        lay_flt = draw_and_capture(HO, bpy.context)
        names = set(_CAP['groups'])
        texts = texts_of(lay_flt.rec)
        check('深层对象被搜出',
              'ui.deep_button' in _CAP['objects']
              and 'ui.deep_button' in texts, str(texts[-20:]))
        check('深层路径 cloth→jacket→pocket 全部显示',
              {'cloth', 'jacket', 'pocket'} <= names, str(names))
        check('过滤时忽略折叠（pocket 深度 2）',
              _CAP['groups']['pocket']['depth'] == 2,
              str(_CAP['groups']['pocket']['depth']))
        check('深层对象行缩进为 3',
              _CAP['objects']['ui.deep_button']['depth'] == 3,
              str(_CAP['objects']['ui.deep_button']['depth']))
        sc[HO.FILTER_KEY] = ''

        # ============ 8) ARMATURE 收纳与图标
        P('\n=== 8) ARMATURE 对象')
        arm_data = bpy.data.armatures.new('ui.rig_data')
        arm = bpy.data.objects.new('ui.rig', arm_data)
        sc.collection.objects.link(arm)
        bpy.ops.object.select_all(action='DESELECT')
        arm.select_set(True)
        vl.objects.active = arm
        res = bpy.ops.curve_hair.move_to_group('EXEC_DEFAULT', group='骨骼')
        check('ARMATURE 可被收纳', res == {'FINISHED'}
              and HS.group_of_object(arm) == '骨骼',
              f"{res} {HS.group_of_object(arm)}")
        check('ARMATURE 收纳后可见',
              arm.hide_viewport is False and arm.hide_get() is False,
              f'vp={arm.hide_viewport} hide={arm.hide_get()}')
        HO.set_expanded('骨骼', True)
        draw_and_capture(HO, bpy.context)
        arm_rec = _CAP['objects'].get('ui.rig', {}).get('rec', [])
        sel_ops = ops_of(arm_rec, 'curve_hair.select_object')
        check('ARMATURE 对象行使用 ARMATURE_DATA 图标',
              bool(sel_ops) and sel_ops[0].get('icon') == 'ARMATURE_DATA',
              str(sel_ops[0] if sel_ops else None))
    finally:
        restore_capture(HO, orig)

    # ============ 9) Panel.draw 严格只读
    P('\n=== 9) Panel.draw 只读')
    bad_ast = []
    for fn in ('hair_outliner.py', 'panel.py', 'reference.py',
               'object_snapshots.py'):
        path = os.path.join(ROOT, 'src', 'curve_hair', fn)
        bad_ast.extend(f'{fn}: {b}' for b in scan_readonly_panel(path))
    check('AST 未发现 draw 函数写 ID 数据块', not bad_ast, str(bad_ast))

    for panel, name in ((PN.CH_PT_profile_tools, '轮廓 Shape'),
                        (HO.CH_PT_sets, '角色集合'),
                        (OS.CH_PT_object_snaps, '对象快照'),
                        (RF.CH_PT_reference, '参考图')):
        lay = _L()
        fake_self = type('S', (), {'layout': lay})()
        try:
            panel.draw(fake_self, bpy.context)
            drew = True
            err = ''
        except Exception as e:
            drew = False
            err = f'{type(e).__name__}: {e}'
        check(f'{name}.draw() 真实调用不抛异常', drew, err)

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
