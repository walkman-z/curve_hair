"""v0.50.0 初始化默认分组验证。

验证：
  1) 初次初始化创建角色默认树：顶层 body/head/cloth/item/骨骼/hair
     + hair 下 hair_front/hair_side/hair_back/hair_detail/hair_inside
  2) 全都不存在时 poll 通过
  3) 部分存在时只创建缺的
  4) 都存在时 poll 失败（不可执行）
  5) 分组带 HC_ 前缀，在正确的父集合下（顶层在角色根、头发子组在 hair 下）
  6) 不覆盖已有分组的内容

blender -b --factory-startup -P tools/test_init_groups.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_init.txt')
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
    from curve_hair import hair_sets as HS

    sc = bpy.context.scene
    # 清场：删掉插件根集合
    root = bpy.data.collections.get(HS.ROOT_NAME)
    if root is not None:
        bpy.data.collections.remove(root)
    for o in list(bpy.data.objects):
        if o.name.startswith('gc_'):
            bpy.data.objects.remove(o, do_unlink=True)

    # ============ 1) 全都不存在 → 全部创建
    check('初始状态一个分组都没有', HS.group_names() == [], str(HS.group_names()))
    missing = HS.missing_default_groups()
    P(f'缺失的分组: {missing}')
    check('全部缺失', len(missing) == len(HS.DEFAULT_GROUPS), str(missing))

    cls = bpy.types.CURVE_HAIR_OT_groups_init
    check('poll 通过（可执行）', cls.poll(bpy.context) is True)

    made, existed = HS.init_default_groups()
    P(f'\n初始化: 新建 {made} | 已存在 {existed}')
    check('创建了全部', len(made) == len(HS.DEFAULT_GROUPS), str(made))
    check('没有已存在的', existed == [], str(existed))

    names = HS.group_names()
    P(f'当前分组: {names}')
    expected = list(HS.DEFAULT_GROUPS)
    check('分组名完全正确', names == sorted(expected), f'{names} vs {sorted(expected)}')

    # ============ 2) 集合真名带前缀、在根集合下
    root = HS.root_collection(create=False)
    check('根集合存在', root is not None)
    top_names = {name for name, _role, _kids in HS.DEFAULT_TREE}
    hair_col = HS.get_group('hair')
    for g in HS.DEFAULT_GROUPS:
        col = HS.get_group(g)
        check(f'「{g}」集合存在', col is not None, g)
        if col is not None:
            check(f'「{g}」真名带 HC_ 前缀',
                  col.name == f'HC_{g}', col.name)
            parent = root if g in top_names else hair_col
            check(f'「{g}」在正确父集合下',
                  parent is not None and col.name in parent.children, col.name)

    # ============ 3) 全部存在 → poll 失败
    check('全部齐后 poll 失败', cls.poll(bpy.context) is False)
    check('missing 为空', HS.missing_default_groups() == [])

    try:
        res = bpy.ops.curve_hair.groups_init('EXEC_DEFAULT')
        blocked = (res == {'CANCELLED'})
    except RuntimeError:
        blocked = True
    check('算子不可执行', blocked)

    # ============ 4) 部分存在 → 只创建缺的
    HS.remove_group('hair_side')
    HS.remove_group('hair_detail')
    names2 = HS.group_names()
    P(f'\n删掉两个后: {names2}')
    check('剩 3 个', len(names2) == len(HS.DEFAULT_GROUPS) - 2, str(names2))
    check('missing 是那两个',
          set(HS.missing_default_groups()) == {'hair_side', 'hair_detail'},
          str(HS.missing_default_groups()))
    check('包含 hair_inside', 'hair_inside' in HS.DEFAULT_GROUPS,
          str(HS.DEFAULT_GROUPS))
    check('poll 重新通过', cls.poll(bpy.context) is True)

    made2, existed2 = HS.init_default_groups()
    P(f'补建: 新建 {made2} | 跳过 {existed2}')
    check('只补建 2 个', len(made2) == 2, str(made2))
    check('跳过已有的', len(existed2) == len(HS.DEFAULT_GROUPS) - 2,
          str(existed2))
    check('又齐了', len(HS.group_names()) == len(HS.DEFAULT_GROUPS),
          str(HS.group_names()))

    # ============ 5) 不覆盖已有分组的内容
    c = bpy.data.curves.new('gc_test', 'CURVE')
    c.dimensions = '3D'
    sp = c.splines.new('POLY')
    sp.points.add(2)
    for i in range(3):
        sp.points[i].co = (0.3, 0, i * 0.5, 1)
    ob = bpy.data.objects.new('gc_test', c)
    sc.collection.objects.link(ob)
    HS.move_object_to_group(ob, 'hair_front')
    HS.tag_object(ob, HS.T_CURVE, 'hair_front')

    HS.remove_group('hair_back')
    HS.init_default_groups()
    front = HS.get_group('hair_front')
    P(f'\nhair_front 里的对象: {[o.name for o in front.objects]}')
    check('重建别的组不影响已有组的成员',
          'gc_test' in [o.name for o in front.objects],
          str([o.name for o in front.objects]))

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
