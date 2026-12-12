"""核心 handler 的 persistent 标记 + 热重载残留清理验证。

背景：Blender 在 File > New / File > Open（read_homefile / open_mainfile）
时会清空 bpy.app.handlers 里【没有】@bpy.app.handlers.persistent 的回调。
本插件的自动纳管（depsgraph）、切文件重建名单、菜单补挂、两段管型实时
预览都依赖这些 handler，一旦被清掉就永久失效。

验证：
  1) curve_hair.register() 后 4 个核心 handler 都在
  2) bpy.ops.wm.read_homefile(use_empty=True) 后 4 个 handler 仍在
     （旧代码没有 persistent，这一步必失败）
  3) reload._sweep_stale_handlers() 只清本包残留，不碰第三方 handler
  4) curve_hair.unregister() 能干净移除全部 4 个 handler

blender -b --factory-startup -P tools/test_persistent_handlers.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_persistent_handlers.txt')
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


def contains(coll, fn):
    """按函数对象身份判断，不能用 == / in 之外的名字匹配。"""
    return any(h is fn for h in coll)


def main():
    import bpy
    import curve_hair
    from curve_hair import hair_sets as HS
    from curve_hair import marks as MK
    from curve_hair import tube2 as T2
    from curve_hair import reload as HR

    check('persistent 装饰器存在', hasattr(bpy.app.handlers, 'persistent'))

    # (列表名, 函数, 可读名)
    targets = (
        ('depsgraph_update_post', HS.on_depsgraph_update, 'hair_sets.on_depsgraph_update'),
        ('load_post', HS.on_load_post, 'hair_sets.on_load_post'),
        ('load_post', MK._on_load_post, 'marks._on_load_post'),
        ('depsgraph_update_post', T2._depsgraph_update, 'tube2._depsgraph_update'),
    )

    def report_presence(prefix):
        for attr, fn, label in targets:
            check(f'{prefix}{label} 已注册', contains(getattr(bpy.app.handlers, attr), fn))

    curve_hair.register()
    report_presence('注册后 ')

    # 关键回归：切文件后非 persistent handler 会被 Blender 清掉
    try:
        bpy.ops.wm.read_homefile(use_empty=True)
        loaded = True
        P('read_homefile(use_empty=True) 执行成功')
    except Exception as e:
        loaded = False
        P('read_homefile 失败:', repr(e))
    check('read_homefile 可执行', loaded)

    report_presence('切文件后 ')

    # unregister 必须清干净（含重复挂载的情况）
    curve_hair.unregister()
    for attr, fn, label in targets:
        check(f'注销后 {label} 已移除',
              not contains(getattr(bpy.app.handlers, attr), fn))

    # ---- 残留 handler 兜底清理（unregister 之后做，避免误判合法 handler）
    def ghost_pkg(*_a):
        pass
    ghost_pkg.__module__ = 'curve_hair._ghost_module'
    ghost_pkg.__name__ = 'ghost_pkg'

    def ghost_ext(*_a):
        pass
    ghost_ext.__module__ = 'some_third_party.addon'
    ghost_ext.__name__ = 'ghost_ext'

    for attr in ('depsgraph_update_post', 'load_post'):
        coll = getattr(bpy.app.handlers, attr)
        coll.append(ghost_pkg)
        coll.append(ghost_ext)

    removed = HR._sweep_stale_handlers()
    P('sweep 返回:', removed)
    for attr in ('depsgraph_update_post', 'load_post'):
        coll = getattr(bpy.app.handlers, attr)
        check(f'{attr} 的本包残留被清理', not contains(coll, ghost_pkg))
        check(f'{attr} 的第三方 handler 保持完好', contains(coll, ghost_ext))
        while ghost_ext in coll:
            coll.remove(ghost_ext)

    # 清理后列表应完全恢复原样
    for attr, fn, label in targets:
        check(f'sweep 后 {label} 仍不在列表里',
              not contains(getattr(bpy.app.handlers, attr), fn))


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
    if fail[0]:
        sys.exit(1)
