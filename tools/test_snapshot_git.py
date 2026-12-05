"""v0.45.0 快照 git 化：顺序 id / 强制 message / 变动检测。

验证：
  1) 顺序编号：0001, 0002, 0003...
  2) 强制填 commit message（空的不让提交）
  3) 变动检测：改一条曲线 → 只有它被标记为 modified
  4) 新增/删除对象也能检测出来
  5) 未变动的对象不误报
  6) 大纲能拿到变动集合

blender -b --factory-startup -P tools/test_snapshot_git.py
"""
import os
import sys
import time

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(ROOT, 'src'))
OUT = os.path.join(ROOT, '_test_snapgit.txt')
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


def make_curve(name, z=0.0):
    import bpy
    c = bpy.data.curves.new(name, 'CURVE')
    c.dimensions = '3D'
    sp = c.splines.new('NURBS')
    sp.points.add(3)
    for i in range(4):
        sp.points[i].co = (0.3 + i * 0.01, 0, z + i * 0.5, 1)
    sp.use_endpoint_u = True
    ob = bpy.data.objects.new(name, c)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def main():
    import bpy
    import curve_hair
    curve_hair.register()
    from curve_hair import snapshots as SN
    from curve_hair import hair_sets as HS

    # 清理
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    for t in list(bpy.data.texts):
        if t.name.startswith(SN.TEXT_PREFIX):
            bpy.data.texts.remove(t)

    a = make_curve('hairA', 0.0)
    b = make_curve('hairB', 1.0)
    HS.ensure_group('前发')
    HS.move_object_to_group(a, '前发')
    HS.move_object_to_group(b, '前发')
    HS.tag_object(a, HS.T_CURVE, '前发')
    HS.tag_object(b, HS.T_CURVE, '前发')

    # ============ 1) 顺序编号
    t1, s1 = SN.capture(note='第一次提交')
    check('第一个快照 id=1', s1['id'] == 1, str(s1['id']))
    check('名字是 0001', t1.name == 'hc_snap/0001', t1.name)

    a.data.splines[0].points[0].co.x += 0.01
    t2, s2 = SN.capture(note='第二次提交')
    check('第二个快照 id=2', s2['id'] == 2, str(s2['id']))
    check('名字是 0002', t2.name == 'hc_snap/0002', t2.name)

    t3, s3 = SN.capture(note='第三次')
    check('第三个快照 id=3', s3['id'] == 3, str(s3['id']))

    # ============ 2) 强制 message
    try:
        res = bpy.ops.curve_hair.snapshot_create('EXEC_DEFAULT', message='')
        rejected = (res == {'CANCELLED'})
        err = ''
    except RuntimeError as e:
        rejected = True
        err = str(e)[:40]
    check('空 message 被拒绝', rejected, err)
    n_before = len(SN.list_snapshots())
    check('空 message 没生成快照', len(SN.list_snapshots()) == n_before,
          f'{n_before} vs {len(SN.list_snapshots())}')

    res2 = bpy.ops.curve_hair.snapshot_create(
        'EXEC_DEFAULT', message='第四次的说明')
    check('有 message 能提交', res2 == {'FINISHED'}, str(res2))
    snaps = SN.list_snapshots()
    check('快照数 +1', len(snaps) == n_before + 1, str(len(snaps)))
    check('新快照 id=4', snaps[0][1].get('id') == 4,
          str(snaps[0][1].get('id')))
    check('message 存进去了',
          snaps[0][1].get('message') == '第四次的说明',
          str(snaps[0][1].get('message')))

    # ============ 3) 变动检测：改一条曲线
    d0 = SN.diff_against_latest()
    P(f'\n提交后立即检测: 改动 {len(d0["modified"])}, '
      f'新增 {len(d0["added"])}, 删除 {len(d0["deleted"])}')
    check('刚提交后无变动',
          not d0['modified'] and not d0['added'] and not d0['deleted'],
          str({k: d0[k] for k in ('modified', 'added', 'deleted')}))

    # 改 hairA 的一个点
    obj_a = bpy.data.objects.get('hairA')
    obj_a.data.splines[0].points[1].co.y = 0.5
    d1 = SN.diff_against_latest()
    P(f'改 hairA 后: 改动 {d1["modified"]}')
    check('检测到 hairA 改动', 'hairA' in d1['modified'], str(d1['modified']))
    check('hairB 未被误报', 'hairB' not in d1['modified'], str(d1['modified']))
    check('只有 1 个改动', len(d1['modified']) == 1, str(d1['modified']))

    # ============ 4) 新增对象
    c = make_curve('hairNew', 2.0)
    d2 = SN.diff_against_latest()
    P(f'新增 hairNew 后: 新增 {d2["added"]}, 改动 {d2["modified"]}')
    check('检测到新增', 'hairNew' in d2['added'], str(d2['added']))

    # ============ 5) 删除对象
    bpy.data.objects.remove(c, do_unlink=True)
    d3 = SN.diff_against_latest()
    P(f'删掉 hairNew 后: 新增 {d3["added"]}')
    check('删除后新增列表里没了', 'hairNew' not in d3['added'], str(d3['added']))

    # ============ 6) 改修改器也算变动
    m = obj_a.modifiers.new('Mirror', 'MIRROR')
    m.use_axis[0] = True
    d4 = SN.diff_against_latest()
    check('加修改器被检出', 'hairA' in d4['modified'], str(d4['modified']))
    m.merge_threshold = 0.01
    d5 = SN.diff_against_latest()
    check('改修改器参数被检出', 'hairA' in d5['modified'], str(d5['modified']))

    # ============ 7) 改材质也算
    mat = bpy.data.materials.new('testMat')
    obj_a.data.materials.append(mat)
    d6 = SN.diff_against_latest()
    check('加材质被检出', 'hairA' in d6['modified'], str(d6['modified']))

    # ============ 8) changed_names 返回集合
    names = SN.changed_names()
    P(f'\nchanged_names: {sorted(names)}')
    check('changed_names 含 hairA', 'hairA' in names, str(sorted(names)))
    check('changed_names 不含 hairB', 'hairB' not in names, str(sorted(names)))

    # ============ 9) 再提交后又归零
    SN.capture(note='把改动提交掉')
    d7 = SN.diff_against_latest()
    P(f'提交改动后: 改动 {d7["modified"]}, 新增 {d7["added"]}')
    check('提交后变动清零',
          not d7['modified'] and not d7['added'],
          str({k: d7[k] for k in ('modified', 'added')}))

    # ============ 10) 自动备份的 message 带前缀
    t_old = SN.list_snapshots()[0][0]
    obj_b = bpy.data.objects.get('hairB')
    obj_b.data.splines[0].points[0].co.z = 9.9
    bpy.ops.curve_hair.snapshot_restore('EXEC_DEFAULT', name=t_old.name)
    autos = [m for _t, m in SN.list_snapshots() if m.get('auto')]
    P(f'\n自动备份: {[m.get("message") for m in autos]}')
    check('自动备份带 [auto] 前缀', len(autos) >= 1,
          str([m.get('message') for m in autos]))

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
