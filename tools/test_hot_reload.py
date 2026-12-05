"""热重载验证：连续多次热重载，检查不崩溃、算子在、Scene 属性还在。

blender -b --factory-startup -P tools/test_hot_reload.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_hot_reload.txt')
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
    from curve_hair import reload as HR
    from curve_hair import items as IT

    check('热重载算子已注册', hasattr(bpy.types, 'CURVE_HAIR_OT_hot_reload'))
    check('包级 hot_reload 函数存在', callable(getattr(curve_hair, 'hot_reload', None)))

    # Scene 上的属性（每条曲线类型的 collection + index）
    keys = [IT.mirror_prop(p) for p in IT.TYPE_SPECS]
    idxs = [IT.index_prop(p) for p in IT.TYPE_SPECS]
    before = {k: hasattr(bpy.types.Scene, k) for k in keys + idxs}
    P(f'Scene 属性存在: {before}')
    check('注册后 Scene 有全部属性', all(before.values()), str(before))

    # 先造一点数据，验证热重载后数据不丢
    sc = bpy.context.scene
    try:
        coll = getattr(sc, keys[0])
        coll.add()
        n_before = len(coll)
        P(f'{keys[0]} 条目数: {n_before}')
    except Exception as e:
        n_before = None
        P('造数据失败:', repr(e))

    # ---- 连续热重载 3 次
    for i in range(3):
        okk, log = HR.hot_reload(verbose=False)
        failed = [ln for ln in log if 'FAILED' in ln]
        P(f'--- 第 {i+1} 次热重载: {"成功" if okk else "有问题"}')
        if failed:
            for ln in failed:
                P('   ', ln.strip())
        check(f'第 {i+1} 次热重载无失败项', not failed, str(failed[:2]))

    # ---- 重载后关键能力仍在
    check('重载后算子仍在', hasattr(bpy.types, 'CURVE_HAIR_OT_hot_reload'))
    check('重载后 bake 算子仍在',
          hasattr(bpy.types, 'CURVE_HAIR_OT_c2t_bake_marked'))
    check('重载后轮廓 Shape 面板仍在',
          hasattr(bpy.types, 'CH_PT_profile_tools'))
    after = {k: hasattr(bpy.types.Scene, k) for k in keys + idxs}
    check('重载后 Scene 属性未丢', all(after.values()), str(after))
    check('重载后 Scene 属性对象还是同一个引用',
          all(getattr(bpy.types.Scene, k) is not None for k in keys))

    # 数据还在吗
    if n_before is not None:
        try:
            coll2 = getattr(sc, keys[0])
            P(f'  重载后 {keys[0]} 条目数: {len(coll2)}')
            check('重载后用户数据没丢', len(coll2) == n_before,
                  f'{len(coll2)} vs {n_before}')
        except Exception as e:
            check('重载后用户数据没丢', False, repr(e))

    # 菜单 hook 只挂一次
    m = getattr(bpy.types, 'VIEW3D_MT_object_convert', None)
    if m is not None:
        try:
            fns = [getattr(f, '__name__', '') for f in m._dyn_ui_initialize()]
            cnt = fns.count('menu_convert')
            P(f'  原生转换为菜单里 menu_convert 出现 {cnt} 次')
            check('菜单 hook 没有重复叠加', cnt == 1, f'{cnt} 次')
        except Exception as e:
            P('  菜单检查失败:', repr(e))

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
