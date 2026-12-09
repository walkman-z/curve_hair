"""v0.66.0 参考图导入：结构与参数要跟 SoraiSakiUnderWater.blend 一致。

blender -b --factory-startup -P tools/test_reference.py
"""
import os
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_reference.txt')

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


def make_images(folder):
    """造三张 16x16 的小图，文件名固定。"""
    import bpy
    if not os.path.isdir(folder):
        os.makedirs(folder)
    made = []
    for base in ('front', 'side', 'back'):
        img = bpy.data.images.new(base, 16, 16)
        p = os.path.join(folder, base + '.png')
        img.filepath_raw = p
        img.file_format = 'PNG'
        img.save()
        bpy.data.images.remove(img)
        made.append(p)
    return made


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import reference as RF

    sc = bpy.context.scene
    tmp = os.path.join(ROOT, '_test_ref_images')
    make_images(tmp)

    # ============ 1) 找图
    P('\n=== 1) 找三张图')
    found, missing = RF.find_three_images(tmp)
    check('三张全部找到', not missing, f'missing={missing}')
    check('front 路径正确', found.get('front', '').endswith('front.png'),
          found.get('front'))
    check('side 路径正确', found.get('side', '').endswith('side.png'),
          found.get('side'))
    check('back 路径正确', found.get('back', '').endswith('back.png'),
          found.get('back'))

    # 缺图的情况
    empty_dir = os.path.join(ROOT, '_test_ref_empty')
    os.makedirs(empty_dir, exist_ok=True)
    f2, m2 = RF.find_three_images(empty_dir)
    check('空目录报告缺三张', sorted(m2) == ['back', 'front', 'side'], str(m2))

    # ============ 2) 创建整套
    P('\n=== 2) 创建参考图设置')
    r = RF.create_reference_setup(tmp, 1.64)
    check('返回了 collection', r['collection'] is not None)
    check('返回了 center', r['center'] is not None)

    col = r['collection']
    check('集合名是「三视图」', col.name == '三视图', col.name)
    check('挂在 REF 集合下',
          col.name in [c.name for c in r['root'].children],
          str([c.name for c in r['root'].children]))

    # ============ 3) 集合内的 5 个对象
    P('\n=== 3) 集合内容')
    names = sorted(o.name for o in col.objects)
    P(f'  实际: {names}')
    check('集合里有 5 个对象', len(col.objects) == 5, str(len(col.objects)))
    for nm in ('refcenter', 'frontref', 'sideref', 'backref', '1.64m'):
        check(f'包含 {nm}', nm in names, str(names))

    # ============ 4) refcenter
    P('\n=== 4) refcenter')
    c = r['center']
    check('类型是 EMPTY', c.type == 'EMPTY', c.type)
    check('display 是 PLAIN_AXES', c.empty_display_type == 'PLAIN_AXES',
          c.empty_display_type)
    check('位置在原点', tuple(round(v, 6) for v in c.location) == (0.0, 0.0, 0.0),
          str(tuple(c.location)))
    check('旋转为 0', all(abs(v) < 1e-9 for v in c.rotation_euler),
          str(tuple(c.rotation_euler)))
    check('缩放为 1', all(abs(v - 1.0) < 1e-9 for v in c.scale),
          str(tuple(c.scale)))
    check('没有父级', c.parent is None)

    # ============ 5) 三张参考图：位置 / 旋转 / 显示
    P('\n=== 5) 三张参考图')
    expect = {
        'frontref': ((0.0, 2.0, 0.0), 0.0),
        'backref': ((0.0, -2.0, 0.0), 3.14159265),
        'sideref': ((-2.0, 0.0, 0.0), 1.5707963),
    }
    for nm, (loc, rz) in expect.items():
        ob = bpy.data.objects.get(nm)
        if ob is None:
            check(f'{nm} 存在', False)
            continue
        check(f'{nm} 类型 EMPTY', ob.type == 'EMPTY', ob.type)
        check(f'{nm} display 是 IMAGE',
              ob.empty_display_type == 'IMAGE', ob.empty_display_type)
        got_loc = tuple(round(v, 6) for v in ob.location)
        check(f'{nm} 位置 {loc}', got_loc == loc, str(got_loc))
        check(f'{nm} 父级是 refcenter', ob.parent == c,
              ob.parent.name if ob.parent else None)
        check(f'{nm} rotX = 90°',
              abs(ob.rotation_euler.x - 1.5707963) < 1e-5,
              f'{ob.rotation_euler.x:.6f}')
        got_rz = ob.rotation_euler.z
        # 处理 2π 环绕
        d = abs(got_rz - rz)
        if d > 3.14159:
            d = abs(d - 6.2831853)
        check(f'{nm} rotZ = {rz:.4f}', d < 1e-5, f'{got_rz:.6f}')
        # v0.66.5：按「图片全高 = 身高」自动缩放
        want_s = 1.64 / RF.IMAGE_DISPLAY_SIZE
        check(f'{nm} scale 按身高算（{want_s:.4f}）',
              all(abs(v - want_s) < 1e-6 for v in ob.scale),
              f'{tuple(round(v,4) for v in ob.scale)} 期望 {want_s:.4f}')
        vis_h = ob.empty_display_size * ob.scale.y
        check(f'{nm} 显示高度 = 身高 1.64',
              abs(vis_h - 1.64) < 1e-4, f'{vis_h:.4f}')
        check(f'{nm} 挂了图片', ob.data is not None,
              getattr(ob.data, 'name', None))
        check(f'{nm} 图片中心对齐',
              tuple(round(v, 3) for v in ob.empty_image_offset)
              == (-0.5, -0.5), str(tuple(ob.empty_image_offset)))
        check(f'{nm} 不进渲染', ob.hide_render is True)

    # 世界坐标校验：三张图到原点距离都是 2m
    bpy.context.view_layer.update()   # 刷新 matrix_world 缓存
    P('\n=== 6) 世界坐标距离')
    for nm in ('frontref', 'backref', 'sideref'):
        ob = bpy.data.objects.get(nm)
        if ob is None:
            continue
        wl = ob.matrix_world.translation
        dist = (wl.x ** 2 + wl.y ** 2 + wl.z ** 2) ** 0.5
        check(f'{nm} 距原点 2m', abs(dist - 2.0) < 1e-5, f'{dist:.6f}')
        P(f'   {nm} world = {tuple(round(v, 3) for v in wl)}')

    # ============ 7) 身高参考平面
    P('\n=== 7) 身高参考平面')
    pl = r['plane']
    check('命名带身高（1.64m）', pl.name == '1.64m', pl.name)
    check('是网格', pl.type == 'MESH', pl.type)
    me = pl.data
    check('恰好 4 个顶点', len(me.vertices) == 4, str(len(me.vertices)))
    check('只有 1 个面', len(me.polygons) == 1, str(len(me.polygons)))
    co = [tuple(round(v, 4) for v in vert.co) for vert in me.vertices]
    w = RF.PLANE_HALF_WIDTH
    h = 1.64
    band = RF.HEIGHT_BAND
    z0 = round(h - band, 4)
    want = {(-round(w, 4), 0.0, z0), (round(w, 4), 0.0, z0),
            (-round(w, 4), 0.0, h), (round(w, 4), 0.0, h)}
    check('条带总宽 4m', abs(2 * RF.PLANE_HALF_WIDTH - 4.0) < 1e-9,
          str(2 * RF.PLANE_HALF_WIDTH))
    check('顶点坐标正确（1cm 条带，顶部 1.64）', set(co) == want,
          f'{set(co)} vs {want}')
    check('两个顶点在条带底部 z=1.63',
          sum(1 for v in me.vertices if abs(v.co.z - (h - band)) < 1e-5) == 2,
          str([round(v.co.z, 4) for v in me.vertices]))
    check('两个顶点在顶部 z=1.64',
          sum(1 for v in me.vertices if abs(v.co.z - h) < 1e-5) == 2)
    check('条带高度正好 1cm',
          abs(max(v.co.z for v in me.vertices)
              - min(v.co.z for v in me.vertices) - band) < 1e-6,
          str(max(v.co.z for v in me.vertices)
              - min(v.co.z for v in me.vertices)))
    check('都在 xz 平面（y=0）',
          all(abs(v.co.y) < 1e-9 for v in me.vertices))
    check('显示方式 TEXTURED', pl.display_type == 'TEXTURED', pl.display_type)
    check('不进渲染', pl.hide_render is True)
    check('位置在原点', tuple(round(v, 6) for v in pl.location) == (0.0, 0.0, 0.0))
    check('缩放 1', all(abs(v - 1.0) < 1e-9 for v in pl.scale))

    # ============ 8) 再导入一套（用户要求：直接新建，互不干扰）
    P('\n=== 8) 重复导入')
    r2 = RF.create_reference_setup(tmp, 1.50)
    check('第二套有独立集合名', r2['collection'].name != col.name,
          f'{r2["collection"].name} vs {col.name}')
    check('第二套集合名带后缀', r2['collection'].name.startswith('三视图.'),
          r2['collection'].name)
    check('第二套平面名 1.5m', r2['plane'].name == '1.5m', r2['plane'].name)
    check('第一套仍完好', col.name in bpy.data.collections, col.name)
    check('第一套对象还在', bpy.data.objects.get('1.64m') is not None)

    # ============ 9) 只有 front：side/back 缺失应正常创建
    P('--- 9) 只有 front.png')
    import shutil
    only_front = os.path.join(ROOT, '_test_ref_onlyfront')
    os.makedirs(only_front, exist_ok=True)
    shutil.copy(os.path.join(tmp, 'front.png'),
                os.path.join(only_front, 'front.png'))
    r3 = RF.create_reference_setup(only_front, 1.7)
    check('只有 front 也能创建', r3['collection'] is not None)
    check('报告缺失 side/back',
          sorted(r3.get('missing') or []) == ['back', 'side'],
          str(r3.get('missing')))
    check('front 挂了图片', r3['front'].data is not None,
          getattr(r3['front'].data, 'name', None))
    check('side 空物体已建但无图片', r3['side'].data is None,
          getattr(r3['side'].data, 'name', None))
    check('back 空物体已建但无图片', r3['back'].data is None,
          getattr(r3['back'].data, 'name', None))
    check('身高平面命名 1.7m', r3['plane'].name == '1.7m', r3['plane'].name)
    want_s17 = 1.7 / RF.IMAGE_DISPLAY_SIZE
    check('只有 front 时也按身高缩放',
          abs(r3['front'].scale.x - want_s17) < 1e-6,
          f'{r3["front"].scale.x:.4f} vs {want_s17:.4f}')
    bpy.context.view_layer.update()
    for nm, want in (('frontref', (0.0, 2.0, 0.0)),
                     ('sideref', (-2.0, 0.0, 0.0)),
                     ('backref', (0.0, -2.0, 0.0))):
        obs = [o for o in r3['collection'].objects if o.name.startswith(nm)]
        if obs:
            got = tuple(round(v, 3) for v in obs[0].matrix_world.translation)
            check(f'{nm} 位置正确（无图也建骨架）', got == want,
                  f'{got} vs {want}')

    # ============ 9b) front 缺失必须报错
    P('--- 9b) 缺 front.png')
    no_front = os.path.join(ROOT, '_test_ref_nofront')
    os.makedirs(no_front, exist_ok=True)
    shutil.copy(os.path.join(tmp, 'side.png'),
                os.path.join(no_front, 'side.png'))
    try:
        RF.create_reference_setup(no_front, 1.6)
        raised = False
        err = ''
    except RuntimeError as e:
        raised = True
        err = str(e)
    check('缺 front 抛 RuntimeError', raised, err[:60])
    check('错误信息提到 front.png', 'front.png' in err, err[:120])

    # ============ 10) 面板信息
    P('\n=== 10) 面板信息')
    info = RF.reference_setup_info()
    check('能读到设置概况', info is not None, str(info))
    if info:
        check('概况含集合名', info['collection'] in ('三视图', '三视图.002'),
              info['collection'])
        check('概况含身高平面', info['plane'] in ('1.64m', '1.5m'),
              str(info['plane']))

    # ============ 11) v0.66.2：显示设置 + Scene 输入属性
    P('--- 11) 正面可见 / 只正交 / 面板输入')
    for nm in ('frontref', 'backref', 'sideref'):
        obs = [o for o in r['collection'].objects if o.name.startswith(nm)]
        if not obs:
            continue
        ob = obs[0]
        check(f'{nm} 只显示正面', ob.empty_image_side == 'FRONT',
              ob.empty_image_side)
        check(f'{nm} 勾选正交显示', ob.show_empty_image_orthographic is True)
        check(f'{nm} 不勾透视显示', ob.show_empty_image_perspective is False)

    check('Scene 有参考图目录属性',
          hasattr(bpy.types.Scene, RF.REF_DIR_KEY), RF.REF_DIR_KEY)
    check('Scene 有身高属性',
          hasattr(bpy.types.Scene, RF.REF_HEIGHT_KEY), RF.REF_HEIGHT_KEY)

    # 走 Scene 属性 + 算子（模拟面板点击流程）
    sc[RF.REF_DIR_KEY] = tmp
    sc[RF.REF_HEIGHT_KEY] = 1.72
    res = bpy.ops.curve_hair.ref_import('EXEC_DEFAULT')
    check('通过 Scene 属性调用算子成功', res == {'FINISHED'}, str(res))
    pl2 = bpy.data.objects.get('1.72m')
    check('按输入身高生成平面', pl2 is not None,
          pl2.name if pl2 else None)
    if pl2:
        zs = [v.co.z for v in pl2.data.vertices]
        check('平面顶部 = 输入的 1.72',
              abs(max(zs) - 1.72) < 1e-5, f'{max(zs):.4f}')
        check('平面高 1cm',
              abs((max(zs) - min(zs)) - RF.HEIGHT_BAND) < 1e-6,
              f'{max(zs) - min(zs):.4f}')

    # 没选文件夹时算子应拒绝
    sc[RF.REF_DIR_KEY] = ''
    res2 = bpy.ops.curve_hair.ref_import('EXEC_DEFAULT')
    check('没选文件夹时拒绝执行', res2 == {'CANCELLED'}, str(res2))

    # ============ 12) v0.67.3：draw() 里不能写 ID 数据块
    P('--- 12) draw 只读约束')
    check('hc_ref_dir 通过 RNA 可读',
          isinstance(sc.hc_ref_dir, str), repr(sc.hc_ref_dir))
    # 前面用例可能改过身高，这里只验证「能读到数值」而不是死值
    check('hc_ref_height 通过 RNA 读到数值',
          isinstance(sc.hc_ref_height, float) and sc.hc_ref_height > 0,
          repr(sc.hc_ref_height))
    # 未写入过时 getter 应兜底返回 1.60
    if sc.get(RF.REF_HEIGHT_KEY) is None:
        check('未设值时 getter 兜底 1.60',
              abs(sc.hc_ref_height - 1.60) < 1e-5, repr(sc.hc_ref_height))

    # 真实调 draw，确认不抛异常（重点是「不写 ID」）
    class _DL:
        def __init__(self):
            self.rec = []

        def box(self):
            return self

        def row(self, align=False):
            return self

        def column(self, align=False):
            return self

        def separator(self):
            pass

        def label(self, text='', icon='NONE'):
            self.rec.append(('label', text))

        def prop(self, *a, **k):
            self.rec.append(('prop', str(a[1]) if len(a) > 1 else '?'))

        def operator(self, idn, **k):
            self.rec.append(('op', idn))
            return type('O', (), {})()

    class _DC:
        def __init__(self, scene):
            self.scene = scene

    lay = _DL()
    panel = bpy.types.CH_PT_reference
    fake_self = type('S', (), {'layout': lay})()
    try:
        panel.draw(fake_self, _DC(sc))
        drew = True
        err = ''
    except Exception as e:
        drew = False
        err = f'{type(e).__name__}: {e}'
    check('draw 不抛「Writing to ID classes」异常', drew, err)
    if drew:
        kinds = [r[0] for r in lay.rec]
        check('draw 画出了身高输入框',
              any(r[0] == 'prop' and 'hc_ref_height' in r[1]
                  for r in lay.rec),
              str(lay.rec))
        check('draw 画出了目录输入框',
              any(r[0] == 'prop' and 'hc_ref_dir' in r[1]
                  for r in lay.rec),
              str(lay.rec))
        check('draw 画出了导入按钮',
              'curve_hair.ref_import' in kinds or
              any(r[0] == 'op' and 'ref_import' in r[1] for r in lay.rec),
              str(lay.rec))

    # 连续 draw 多次（模拟面板被其它操作触发重绘）不能崩
    ok_many = True
    err_many = ''
    for _ in range(5):
        try:
            lay2 = _DL()
            panel.draw(type('S', (), {'layout': lay2})(), _DC(sc))
        except Exception as e:
            ok_many = False
            err_many = f'{type(e).__name__}: {e}'
            break
    check('连续 5 次 draw 不崩（模拟任何面板重绘）', ok_many, err_many)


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
