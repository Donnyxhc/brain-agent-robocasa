"""Policy/control contract, bounded execution, partial failure and controller handoff."""
from types import SimpleNamespace as NS
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).parent)]
from hexashell.benches.robocasa.vla import VLARunner, XR1Client, CAMERAS, STATE, native_action, validate
from hexashell.benches.robocasa.proxy import Robot
from hexashell.benches.pose import rotation_of, shown_angles
from hexashell.kernel.host import CallFailed
from hexashell.runtime.episode import Settings
from test_benches import _open


def env_stub():
    cc = NS(action_limits=(np.zeros(12), np.ones(12)),
            part_controllers=dict.fromkeys(['right', 'right_gripper', 'base', 'torso']),
            _action_split_indexes=dict(right=(0,6), right_gripper=(6,7), base=(7,10), torso=(10,11)))
    env = NS(action_dim=12, objects={'dish': object()}, contact=False,
             robots=[NS(composite_controller=cc, robot_model=NS(naming_prefix='robot0_'), gripper={})])
    def forbidden(*args):
        raise AssertionError('privileged grasp oracle must never be read')
    env._check_grasp = forbidden
    return env


class Sim:
    def __init__(self, horizon=1000):
        self.env = env_stub()
        self.steps, self.horizon, self.success = 0, horizon, False
        self.facts = {'instruction': 'Put the bowl inside the cabinet, then close the door.'}
        self.actions, self.frames, self.contacts = [], [], {}
        self.win_at = None
        self.grip_level, self.width = -1., .08
        self.tcp = np.eye(4)
    @property
    def over(self):
        return self.success or self.steps >= self.horizon
    def step(self, action):
        self.actions.append(action.copy())
        self.steps += 1
        self.grip_level = float(np.clip(self.grip_level + .2 * np.sign(action[6]), -1, 1))
        goal_width = max(.025, .04 * (1 - self.grip_level))
        self.width += .5 * (goal_width - self.width)
        self.tcp[:3, 3] += action[:3] * .01
        self.env.contact = self.contacts.get(self.steps, self.env.contact)
        self.success = self.steps == self.win_at
        self.frames.append(self.steps)
        return not self.over
    def arm_joints(self):
        return np.full(7, self.steps)
    def finger_width(self):
        return self.width


class Arm:
    def __init__(self, sim):
        self.sim, self.rows = sim, []
        self.hold, self.integral = np.eye(4), np.ones(6)
        self.grip_goal = -1
    def _record(self):
        self.rows.append(self.sim.steps)
    def site_now(self):
        pose = np.eye(4); pose[0,3] = self.sim.steps
        return np.eye(4), pose
    def level(self):
        return self.sim.grip_level
    def count_anew(self):
        self.counted = True


class Client:
    def __init__(self):
        self.n, self.resets, self.closed = 0, 0, False
        self.prompts = []
        self.action_value = np.zeros(12, np.float32)
        self.action_value[6] = 1
        self.fail_at = None
    def open(self, horizon):
        self.horizon = horizon; self.reset()
    def reset(self):
        self.resets += 1
    def action(self, env, instruction, timeout=None):
        self.n += 1; self.prompts.append(instruction)
        if self.n == self.fail_at:
            raise TimeoutError('prediction may already have consumed remote cache')
        return self.action_value.copy()
    def close(self):
        self.closed = True


def positive_review(event='post_grasp', *, extracted=False):
    if event == 'post_grasp':
        decision = dict(verdict='grasped', object_grasped=True, target_object_grasped=True,
                        object_lifted=extracted, target_moves_with_gripper=extracted,
                        object_clear_of_support=extracted, confidence=.8, reason='visible fingers around target',
                        evidence=['wrist and left agree'])
    else:
        decision = dict(verdict='ready_to_release', safe_to_release=True, confidence=.8,
                        reason='visible support under target', evidence=['left view shows aligned support'])
    return dict(event_type=event, checkpoint='extraction' if extracted else 'closed',
                ok=True, result=decision, usage={'prompt': 100, 'completion': 20})


class FakeMonitor:
    def __init__(self):
        self.pre = False
        self.after_at = None
        self.review = positive_review()
        self.events = []
        self.begins = []
        self.stage, self.stop, self.note = 'approach', None, ''
    def begin(self, *args, **kwargs): self.begins.append(args)
    def feedback(self): return {'stage': self.stage}
    def authorize_release(self): self.stage = 'opening'
    def accept_grasp_review(self, review): return 'grasp_review', 'fake visual review'
    def before_step(self, action): return 'pre_release' if self.pre else None
    def after_step(self, action):
        self.n = getattr(self, 'n', 0) + 1
        return 'post_grasp' if self.n == self.after_at else None
    def evaluate(self, event, action, deadline):
        self.events.append(event)
        return self.review
    def close(self): pass


def runner(horizon=1000):
    sim = Sim(horizon); arm = Arm(sim); client = Client()
    return sim, arm, client, VLARunner(sim, arm, lambda: client, monitor_factory=FakeMonitor)


def test_converter_binary_thresholds_and_base_torso_clipping():
    env = env_stub()
    action = np.arange(12, dtype=float)
    for val, expected in [(0, -1), (.499, -1), (.5, 1), (1, 1)]:
        action[6] = action[11] = val
        native = native_action(env, action, .1)
        assert native[6] == native[11] == expected
        np.testing.assert_allclose(native[7:11], .1)
        np.testing.assert_allclose(native[:6], action[:6])
    np.testing.assert_allclose(native_action(env, action, 0)[7:11], 0)
    np.testing.assert_allclose(native_action(env, action, None)[7:11], action[7:11])
    with pytest.raises(ValueError): native_action(env, np.full(12, np.nan), None)


def test_each_prediction_steps_once_records_video_trajectory_and_syncs_hold():
    sim, arm, client, run = runner()
    out = run.run('pick up the bread', operation='arc', target='handle', max_steps=4)
    assert out['stop'] == 'cap' and not out['success'] and out['steps'] == 4
    assert client.n == len(sim.actions) == len(out['actions']) == 4
    assert sim.frames == arm.rows == [1,2,3,4]
    assert all(a['applied'] for a in out['actions'])
    assert client.prompts == ['pick up the bread'] * 4
    assert sim.facts['instruction'] not in client.prompts
    assert out['instruction'] == 'pick up the bread'
    assert arm.hold[0,3] == 4 and arm.grip_goal == sim.grip_level and arm.counted
    assert not arm.integral.any()
    np.testing.assert_equal(arm.came_from, sim.arm_joints())


def test_cache_continuity_and_manual_intervention_changed_target_and_force_reset():
    sim, arm, client, run = runner()
    kw=dict(operation='push_arc', target='door', max_steps=1)
    assert run.run('pick up the bread', **kw)['cache_reset']
    assert not run.run('pick up the bread', **kw)['cache_reset']
    sim.steps += 1  # native goto/drive/gripper between VLA calls
    assert run.run('pick up the bread', **kw)['cache_reset']
    assert run.run('pick up the bread', **kw, force_reset=True)['cache_reset']
    assert run.run('pick up the bread', operation='arc', target='door', max_steps=1)['cache_reset']
    assert run.run('pick up the bread', operation='arc', target='other door', max_steps=1)['cache_reset']
    assert run.run('pick up the bread', operation='arc', target='other door', base_clip=0, max_steps=1)['cache_reset']
    assert client.resets == 6


@pytest.mark.parametrize('horizon,win,stop,steps', [(2,None,'episode_budget',2),(10,3,'success',3)])
def test_native_episode_budget_and_success(horizon, win, stop, steps):
    sim, arm, client, run = runner(horizon); sim.win_at=win
    out=run.run('pick up the bread', operation='push_arc', max_steps=10)
    assert out['stop'] == stop and out['steps'] == steps and out['success'] == bool(win)
    assert len(sim.frames) == client.n == steps






def test_partial_prediction_error_keeps_trajectory_and_never_retries():
    sim, arm, client, run=runner();client.fail_at=3
    out=run.run('pick up the bread', operation='rim_pick',max_steps=10)
    assert out['stop']=='error' and out['steps']==2 and client.n==3
    assert sim.frames==arm.rows==[1,2] and len(out['actions'])==2
    assert client.closed and run.client is None and 'TimeoutError' in out['error']
    assert arm.hold[0,3]==2


def test_invalid_inputs_refuse_before_loading_or_advancing():
    sim, arm, client, run=runner()
    for kw in [dict(operation='goto'),dict(operation='arc',max_steps=321),
               dict(operation='arc',max_steps=True),dict(operation='arc',base_clip=float('nan')),
               dict(operation='arc',force_reset=1)]:
        with pytest.raises(ValueError):run.run('pick up the bread', **kw)
    assert sim.steps==client.n==0 and run.client is None


def test_strict_xiaomi_spec():
    spec=NS(policy_type='xr1',state_dim=16,action_dim=12,scene_image_names=list(CAMERAS))
    XR1Client.validate_spec(spec)
    for field,value in [('policy_type','rldx-1'),('action_dim',7),('state_dim',15),('scene_image_names',[])]:
        bad=NS(**vars(spec));setattr(bad,field,value)
        with pytest.raises(ValueError):XR1Client.validate_spec(bad)


def test_initial_inventory_gate_and_native_fallbacks_remain_available():
    s,rec,pictures,out=_open(horizon=1200)
    try:
        s.card(Settings(skills=False));r=Robot(s.dispatch)
        with pytest.raises(CallFailed,match='Initial localization required'):
            r.run_vla('pick up the bread', operation='arc')
        assert s.step==0
        assert r.arc((0,0,1),10,dry_run=True).dry_run
        assert r.push_arc((0,0,1),10,dry_run=True).dry_run
        r.localize_initial([dict(label='door',role='fixture',visible=False,reason='not visible')])
        with pytest.raises(CallFailed,match='operation must be'):
            r.run_vla('pick up the bread', operation='goto')
        assert s.step==0
        assert 'run_vla FIRST' in (Path(__file__).resolve().parents[1]/'prompts/robocasa/01_rules.md').read_text()
        text,_=s.card(Settings(skills=True))
        assert 'ACTION PRIORITY OVERRIDE' in text
    finally:
        s.close();rec.close();shutil.rmtree(out)


@pytest.mark.parametrize('operation', ['rim_pick', 'pick'])
def test_host_updates_actual_pose_holding_and_invalidates_memory(monkeypatch, operation):
    s,rec,pictures,out=_open(horizon=1200)
    try:
        host=s.host
        thing=host._measure('red box')
        assert thing.found and host.memory.by_thing
        actual=np.array(host.proprio['tcp']);actual[:3,:3]=rotation_of(31,27,19)
        def rpc(op,**kwargs):
            assert op=='run_vla'
            assert kwargs['instruction']=='pick up the bread'
            host.proprio={**host.proprio,'tcp':actual,'width':.025}
            s.status['step']=3
            return {'result':dict(stop='grasp_review',steps=3,success=False,monitor=positive_review(extracted=True),
                                  grip_level=1,actions=[],cache_reset=True)}
        monkeypatch.setattr(host,'_call',rpc)
        result=host._run_vla('pick up the bread', operation=operation,target='red box',max_steps=10)
        assert result.stop=='grasp_review' and not result.ok and host.holding
        np.testing.assert_allclose(host.asked,shown_angles(actual[:3,:3]))
        assert host.grip_goal==0 and host.held_width==.025
        entry=next(iter(host.memory.entries.values()))
        assert entry['current_xyz'] is None and 'VLA' in entry['review']
        assert not host.scene.carried
    finally:
        s.close();rec.close();shutil.rmtree(out)


def test_recorder_failure_after_physics_keeps_applied_action_and_control_row():
    sim, arm, client, run=runner()
    step=sim.step
    def broken_recording(action):
        step(action)
        sim.env.contact=True
        raise RuntimeError('video writer failed after physics')
    sim.step=broken_recording
    out=run.run('pick up the bread', operation='rim_pick',max_steps=10)
    assert out['stop']=='error' and out['steps']==1 and client.n==1
    assert out['actions'][0]['applied'] and out['actions'][0]['step_after']==1
    assert out['monitor'] is None and arm.rows==[1] and arm.hold[0,3]==1


def test_wall_budget_does_not_send_an_extra_prediction(monkeypatch):
    import hexashell.benches.robocasa.vla as module
    sim,arm,client,run=runner()
    times = iter([0, 601])
    monkeypatch.setattr(module.time,'monotonic',lambda: next(times, 601))
    out=run.run('pick up the bread', operation='arc',max_steps=320)
    assert out['stop']=='wall_budget' and not out['success']
    assert sim.steps==client.n==0


@pytest.mark.parametrize('instruction', [None, '', ' ', 'pick', 'open the cabinet then pick up the bread',
    'open the cabinet and pick up the bread', 'open the cabinet; pick up the bread',
    'open the cabinet\npick up the bread', '请打开柜子', 'explain why: open the cabinet',
    'open the cabinet.'])
def test_invalid_subtasks_do_not_load_policy_or_step(instruction):
    sim,arm,client,run=runner()
    with pytest.raises(ValueError,match=r'verb \+ object'):
        run.run(instruction,operation='arc',max_steps=10)
    assert sim.steps==client.n==0 and run.client is None


def test_missing_instruction_never_falls_back_to_full_benchmark():
    sim,arm,client,run=runner()
    with pytest.raises(TypeError):run.run(operation='arc')
    assert sim.steps==client.n==0


def test_changed_subtask_discards_old_cache_with_same_target_and_operation():
    sim,arm,client,run=runner()
    kw=dict(operation='rim_pick',target='bread',max_steps=1)
    first=run.run('pick up the bread',**kw)
    second=run.run('pick up the bread',**kw)
    third=run.run('place the bread in the basket',**kw)
    assert first['cache_reset'] and not second['cache_reset'] and third['cache_reset']
    assert client.resets==2
    assert client.prompts==['pick up the bread','pick up the bread','place the bread in the basket']
    assert third['instruction']=='place the bread in the basket'
    assert sim.facts['instruction']=='Put the bowl inside the cabinet, then close the door.'




def test_proxy_transports_exact_instruction_separately_from_target_metadata():
    calls=[]
    robot=Robot(lambda name,args,kwargs:calls.append((name,args,kwargs)))
    robot.run_vla('open the cabinet',operation='arc',target='left cabinet handle')
    name,args,kwargs=calls[0]
    assert name=='run_vla' and args==('open the cabinet',)
    assert kwargs['target']=='left cabinet handle' and kwargs['operation']=='arc'


















@pytest.mark.parametrize('stop,steps,grip', [('monitor_review', 0, 1), ('release_review', 1, -1)])
def test_host_visual_checkpoint_is_reviewrequired_and_discards_carried_associations(monkeypatch, stop, steps, grip):
    s, rec, pictures, folder = _open(horizon=1200)
    try:
        host = s.host
        thing = host._measure('red box')
        host.scene.carried[thing.id] = host._tcp().copy()
        review = positive_review('pre_release')
        if stop == 'monitor_review':
            review['result'].update(verdict='uncertain', safe_to_release=False)
        def rpc(op, **kwargs):
            assert op == 'run_vla' and '_monitor_config' in kwargs
            s.status['step'] = steps
            return {'result': dict(stop=stop, steps=steps, success=False, monitor=review,
                                   grip_level=grip, actions=[], cache_reset=False)}
        monkeypatch.setattr(host, '_call', rpc)
        with pytest.raises(CallFailed) as exc:
            host._run_vla('place the bowl on the counter', operation='place')
        assert exc.value.kind == 'ReviewRequired' and stop in exc.value.text
        assert host.holding is (False if grip < 0 else None)
        assert not host.scene.carried and not host.scene.by_hand
        assert s.step == steps
    finally:
        s.close(); rec.close(); shutil.rmtree(folder)


def test_visual_review_interrupts_worker_cell_and_next_cell_can_observe(tmp_path):
    from hexashell.kernel.host import Kernel
    def dispatch(name, args, kwargs):
        if name == 'run_vla':
            raise CallFailed('ReviewRequired', 'monitor_review: inspect fresh RGB')
        return 'fresh view'
    kernel = Kernel(tmp_path, dispatch, proxy='hexashell.benches.robocasa.proxy')
    try:
        stopped = kernel.run("robot.run_vla('pick up the bowl', operation='pick')\nprint('UNSAFE FOLLOW-ON')")
        assert 'ReviewRequired' in stopped.error and 'UNSAFE FOLLOW-ON' not in stopped.output
        observed = kernel.run("print(robot.look('left'))")
        assert observed.error is None and 'fresh view' in observed.output
    finally:
        kernel.close()


@pytest.mark.parametrize('stop,extracted', [('cap', False), ('grasp_review', False)])
def test_host_does_not_promote_capture_candidate_to_verified_holding(monkeypatch, stop, extracted):
    session, rec, pictures, folder = _open(horizon=1200)
    try:
        host = session.host
        def rpc(op, **kwargs):
            session.status['step'] = 15
            return {'result': dict(stop=stop, steps=15, success=False,
                monitor=positive_review(extracted=extracted), grip_level=1,
                actions=[], cache_reset=True, gripper_phase={'stage':'extracting'})}
        monkeypatch.setattr(host, '_call', rpc)
        out = host._run_vla('pick up the bowl', operation='pick')
        assert host.holding is None
        assert out.gripper_phase['stage'] == 'extracting'
    finally:
        session.close(); rec.close(); shutil.rmtree(folder)


@pytest.mark.parametrize('kind', ['vla', 'monitor', 'transport', 'normal_review'])
def test_host_service_failures_survive_caught_tool_error(monkeypatch, kind):
    import json
    s, rec, pictures, out = _open(horizon=1200)
    try:
        review = dict(ok=kind == 'normal_review', error='Monitor timeout' if kind == 'monitor' else None,
                      result={'verdict': 'uncertain'})
        result = dict(stop='error' if kind == 'vla' else 'monitor_review', steps=0, success=False,
                      grip_level=-1, error='RPC timeout' if kind == 'vla' else None,
                      monitor=review if kind in {'monitor', 'normal_review'} else None)
        def rpc(*args, **kwargs):
            if kind == 'transport':
                raise TimeoutError('simulator socket lost')
            return {'result': result}
        monkeypatch.setattr(s.host, '_call', rpc)
        with pytest.raises((CallFailed, TimeoutError)):
            s.host._run_vla('pick up the bread', operation='pick')
        path = rec.dir / 'service_errors.jsonl'
        if kind == 'normal_review':
            assert not path.exists() and not s.errors
        else:
            failures = [json.loads(line) for line in path.read_text().splitlines()]
            assert failures[-1]['service'] == ('monitor' if kind == 'monitor' else 'vla')
            assert s.errors
    finally:
        s.close(); rec.close(); shutil.rmtree(out)


@pytest.mark.parametrize('recover', [True, False])
def test_xr1_prediction_retry_resets_remote_cache_without_physics(monkeypatch, recover):
    import hexashell.benches.robocasa.vla as module
    class RpcError(Exception):
        pass
    monkeypatch.setitem(sys.modules, 'grpc', NS(RpcError=RpcError))
    monkeypatch.setattr(module.time, 'sleep', lambda *args: None)
    client = XR1Client.__new__(XR1Client)
    client.timeout_s, client.session_id, client.request_events = 30., 'session', []
    client.pb = NS(ResetRequest=lambda **kwargs: kwargs)
    calls = []
    def predict(message, timeout):
        calls.append(('SelectAction', message))
        if not recover or len(calls) == 1:
            raise TimeoutError('ambiguous remote cache consumption')
        return 'action'
    def reset(message, timeout):
        calls.append(('Reset', message))
    client.rpc = {'SelectAction': predict, 'Reset': reset}
    if recover:
        assert client.request('SelectAction', 'same observation') == 'action'
        assert [name for name, _ in calls] == ['SelectAction', 'Reset', 'SelectAction']
    else:
        with pytest.raises(TimeoutError):
            client.request('SelectAction', 'same observation')
        assert len(client.request_events) == 3
    assert all(value == 'same observation' for name, value in calls if name == 'SelectAction')
