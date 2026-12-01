"""Staged control with incremental/lagging fingers; RGB decisions never use object truth."""
import json
import time
from types import SimpleNamespace as NS
import numpy as np
import pytest
from test_casa_vla import runner, positive_review
from hexashell.benches.robocasa.vla import CAMERAS
from hexashell.benches.robocasa.vla_monitor import EpisodeMonitor, Referee, validate_result, configuration

class RefereeStub:
    def __init__(self, reply=None, fail=False):
        self.reply, self.fail, self.requests = reply, fail, []
    def evaluate(self, **kwargs):
        self.requests.append(kwargs)
        assert all(frame['step'] <= kwargs['step'] for frame in kwargs['frames'])
        assert not {'ground_truth', 'diagnostics', 'objects', 'success'} & kwargs.keys()
        if self.fail: raise TimeoutError('test referee unavailable')
        context = json.loads(kwargs['scene'])
        reply = self.reply(kwargs) if callable(self.reply) else self.reply
        if reply is None:
            reply = positive_review(kwargs['event_type'], extracted=context['checkpoint'] == 'extraction')
        return {k: v for k, v in reply.items() if k not in ('event_type', 'checkpoint')}


def real_monitor(tmp_path, reply=None, fail=False, **limits):
    sim, arm, client, run = runner()
    sim.env.sim = NS(render=lambda **kw: np.full((256,256,3), sim.steps % 256, np.uint8))
    arm.site_now = lambda: (np.eye(4), sim.tcp.copy())
    original = client.action
    def action(*args, **kwargs):
        value = original(*args, **kwargs)
        if sim.steps >= 18: value[2] = 1  # VLA itself extracts; no hidden native lift
        return value
    client.action = action
    referee = RefereeStub(reply, fail)
    monitor = EpisodeMonitor(sim, arm, config=dict(interval=2, confirmation=3, **limits),
                             output_dir=tmp_path, referee=referee)
    run.monitor_factory = lambda: monitor
    return sim, arm, client, run, monitor, referee


def closed_hand(sim): sim.grip_level, sim.width = 1., .025


def test_incremental_closure_then_vla_extraction_before_handoff(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    out = run.run('pick up the bowl', operation='pick', max_steps=80)
    assert out['stop'] == 'grasp_review'
    first, second = referee.requests
    a, b = json.loads(first['scene']), json.loads(second['scene'])
    assert a['checkpoint'] == 'closed' and first['step'] >= 10
    assert a['robot_proprioception']['grip_level'] == 1
    assert a['robot_proprioception']['stable_steps'] >= 3
    assert b['checkpoint'] == 'extraction' and second['step'] >= first['step'] + 5
    assert b['robot_proprioception']['eef_displacement_m'] >= .05
    assert b['robot_proprioception']['qualified_steps'] >= 5
    assert out['monitor']['result']['object_clear_of_support']
    assert out['steps'] == client.n == len(sim.frames) == len(arm.rows) == len(out['actions'])
    assert all(a['controller'] == 'xiaomi' for a in out['actions'])
    assert out['gripper_phase']['stage'] == 'verified' and not out['success']
    assert 'grasp_contact' not in out
    assert {'close_candidate','closed','extraction','post_grasp'} <= {f['phase'] for f in second['frames']}
    assert {f['camera'] for f in second['frames']} == set(CAMERAS)
    events = list(tmp_path.rglob('event.json'))
    assert len(events) == 2 and monitor.gate.snapshot()['history_count'] == 2
    for event in events:
        saved = json.loads(event.read_text())
        assert all((event.parent / f['file']).is_file() for f in saved['frames'])
    assert 'images' not in out['monitor']


@pytest.mark.parametrize('operation', ['arc','push_arc'])
def test_fixture_gripper_changes_never_load_monitor_or_interrupt_vla(operation):
    sim, arm, client, run = runner()
    def forbidden(): raise AssertionError('fixture must not construct Monitor')
    run.monitor_factory = forbidden
    original = client.action
    def action(*args, **kwargs):
        value = original(*args, **kwargs); value[6] = (client.n // 12) % 2
        return value
    client.action = action
    out = run.run('open the cabinet', operation=operation, max_steps=60)
    assert out['stop'] == 'cap' and out['steps'] == client.n == 60
    assert not out['monitor_events'] and run.monitor is None


def test_pick_two_close_steps_then_reopen_is_not_release(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    original = client.action
    def action(*args, **kwargs):
        value = original(*args, **kwargs); value[6] = 1 if client.n in (3,4) else 0
        return value
    client.action = action
    out = run.run('pick up the bowl', operation='pick', max_steps=15)
    assert out['stop'] == 'cap' and out['steps'] == 15 and not referee.requests


@pytest.mark.parametrize('verdict,ok', [('uncertain',True),('not_ready',True),('ready_to_release',False)])
def test_pre_release_veto_never_executes_open(tmp_path, verdict, ok):
    reply = positive_review('pre_release'); reply['result']['verdict'] = verdict
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, reply, fail=not ok)
    closed_hand(sim); client.action_value[6] = 0
    out = run.run('place the bowl on the counter', operation='place', max_steps=30)
    assert out['stop'] == 'monitor_review' and not sim.steps
    assert not out['control_attempted'] and not out['actions'][0]['applied']
    assert out['actions'][0]['vetoed'] == 'pre_release' and monitor.stage == 'holding'
    assert not run.continuation
    run.run('place the bowl on the counter', operation='place', max_steps=30)
    assert client.resets == 2 and len(referee.requests) == 2


def test_release_completes_opening_stationary_without_post_release_request(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    closed_hand(sim); client.action_value[:6] = 1; client.action_value[6] = 0
    client.action_value[7:11] = 1
    out = run.run('place the bowl on the counter', operation='place', max_steps=40)
    assert out['stop'] == 'release_review' and out['steps'] > 10
    assert client.n == 1 and len(referee.requests) == 1
    assert referee.requests[0]['event_type'] == 'pre_release' and referee.requests[0]['step'] == 0
    assert sim.frames == arm.rows == list(range(1,out['steps']+1))
    assert sim.grip_level == -1 and out['gripper_phase']['stable_steps'] >= 3
    for action, record in zip(sim.actions, out['actions']):
        np.testing.assert_array_equal(action[:6],0); np.testing.assert_array_equal(action[7:11],0)
        assert action[6] == action[11] == -1
        assert record['controller'] == 'gripper_completion' and record['applied']
    assert out['actions'][0]['policy'] is not None
    assert all(a['policy'] is None for a in out['actions'][1:]) and not run.continuation


def test_opening_cap_resumes_without_reauthorizing_or_exceeding_budget(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    closed_hand(sim); client.action_value[6] = 0
    first = run.run('place the bowl on the counter', operation='place', max_steps=3)
    assert first['stop'] == 'cap' and first['steps'] == 3 and sim.grip_level > -1
    second = run.run('place the bowl on the counter', operation='place', max_steps=30)
    assert second['stop'] == 'release_review' and len(referee.requests) == 1
    assert client.n == client.resets == 1 and not second['cache_reset']


def test_native_intervention_invalidates_release_authorization(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    closed_hand(sim); client.action_value[6] = 0
    run.run('place the bowl on the counter', operation='place', max_steps=3)
    sim.step(sim.actions[-1])
    run.run('place the bowl on the counter', operation='place', max_steps=30)
    assert len(referee.requests) == client.resets == 2


def test_capped_pick_keeps_phase_and_policy_history(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    first = run.run('pick up the bowl', operation='pick', max_steps=3)
    assert first['stop'] == 'cap' and not referee.requests
    assert sim.grip_level == pytest.approx(-.4)
    second = run.run('pick up the bowl', operation='pick', max_steps=80)
    assert second['stop'] == 'grasp_review' and client.resets == 1
    assert len(referee.requests) == 2 and run.monitor is monitor


def test_positive_close_without_extraction_cannot_handoff(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, extraction_wait=12)
    client.action = lambda *a, **kw: client.action_value.copy()
    out = run.run('pick up the bowl', operation='pick', max_steps=70)
    assert out['stop'] == 'monitor_review' and len(referee.requests) == 2
    assert out['monitor']['checkpoint'] == 'extraction'
    assert out['gripper_phase']['eef_displacement_m'] == 0 and not run.continuation


@pytest.mark.parametrize('missing', ['target_moves_with_gripper','object_clear_of_support'])
def test_eef_motion_without_visual_object_evidence_cannot_handoff(tmp_path, missing):
    def reply(request):
        out = positive_review(extracted=json.loads(request['scene'])['checkpoint'] == 'extraction')
        out['result'][missing] = False
        return out
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, reply)
    out = run.run('pick up the bowl', operation='pick', max_steps=80)
    assert out['stop'] == 'monitor_review' and out['gripper_phase']['eef_displacement_m'] >= .05


def test_uncertain_close_retries_once_then_extracts_without_reset(tmp_path):
    count = [0]
    def reply(request):
        count[0] += 1
        out = positive_review(extracted=json.loads(request['scene'])['checkpoint'] == 'extraction')
        if count[0] == 1: out['result']['verdict'] = 'uncertain'
        return out
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, reply)
    out = run.run('pick up the bowl', operation='pick', max_steps=100)
    assert out['stop'] == 'grasp_review' and len(referee.requests) == 3
    assert referee.requests[1]['step'] - referee.requests[0]['step'] == 8 and client.resets == 1


def test_repeated_uncertainty_is_bounded(tmp_path):
    reply = positive_review(); reply['result']['verdict'] = 'uncertain'
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, reply)
    out = run.run('pick up the bowl', operation='pick', max_steps=100)
    assert out['stop'] == 'monitor_review' and len(referee.requests) == 2 and not run.continuation


def test_no_api_failure_fallback_to_contact_truth(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, fail=True)
    out = run.run('pick up the bowl', operation='pick', max_steps=80)
    assert out['stop'] == 'monitor_review' and out['steps'] >= 10
    assert not out['monitor']['ok'] and not out['success']


def test_horizon_precedes_visual_request(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path); sim.horizon = 3
    out = run.run('pick up the bowl', operation='pick', max_steps=30)
    assert out['stop'] == 'episode_budget' and out['steps'] == 3 and not referee.requests


def test_negative_settled_close_stops_without_cached_pass(tmp_path):
    reply = positive_review()
    reply['result'].update(verdict='not_grasped',object_grasped=False,target_object_grasped=False)
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, reply)
    out = run.run('pick up the bowl', operation='pick', max_steps=80)
    assert out['stop'] == 'monitor_review' and out['steps'] >= 10
    assert not run.continuation


def test_responses_adapter_inputs_usage_and_secret_redaction(monkeypatch):
    from hexashell.runtime.responses import ResponsesGateway
    seen = []
    def post(self, payload, timeout_s):
        seen.append((self.url, json.loads(payload)))
        return 200, {'choices': [dict(finish_reason='stop', message={'content': json.dumps(positive_review()['result'])})],
                     'usage': {'prompt_tokens': 12, 'completion_tokens': 8}}, None
    monkeypatch.setattr(ResponsesGateway, '_post', post)
    config = dict(base_url='https://example.invalid/v1', api_key='test-secret', model='test',
                  api='responses', reasoning='medium', max_tokens=4096, timeout_s=30)
    referee = Referee(config)
    referee.deadline = time.monotonic() + 40
    frames = [dict(step=2, phase='post_grasp', camera='wrist', jpeg=b'jpeg')]
    result = referee.evaluate(event_type='post_grasp', task='pick up the bowl',
                              scene='{"operation":"pick","target":"red bowl"}', step=2, frames=frames)
    assert result['usage'] == {'prompt': 12, 'completion': 8, 'cached': 0, 'reasoning': 0}
    assert seen[0][0] == 'https://example.invalid/v1/responses'
    payload = seen[0][1]
    assert payload['reasoning']['effort'] == 'medium' and payload['max_output_tokens'] == 4096
    assert 'input_image' in json.dumps(payload) and 'test-secret' not in json.dumps(result)
    def broken(self, payload, timeout_s):
        raise RuntimeError('error echoed test-secret')
    monkeypatch.setattr(ResponsesGateway, '_post', broken)
    with pytest.raises(RuntimeError) as exc:
        referee.evaluate(event_type='post_grasp', task='pick up the bowl', scene='{}', step=2, frames=frames)
    assert 'test-secret' not in str(exc.value)
    assert 'test-secret' not in json.dumps(exc.value.vlm_metadata)


@pytest.mark.parametrize('mutation', [dict(confidence=True), dict(confidence=float('nan')),
                                     dict(object_grasped='yes'), dict(evidence='seen')])
def test_invalid_json_types_cannot_enable_grasp(mutation):
    with pytest.raises(ValueError):
        validate_result(positive_review()['result'] | mutation, 'post_grasp')


def test_private_configuration_does_not_export_credentials_to_sim_environment(monkeypatch):
    from hexashell.benches.session import server_env
    monkeypatch.setenv('HEXA_MONITOR_API_KEY', 'private-monitor-key')
    monkeypatch.setenv('PLANNER_MODEL', 'test-model')
    assert configuration()['api_key'] == 'private-monitor-key'
    assert 'HEXA_MONITOR_API_KEY' not in server_env(None, None)


def test_actual_planner_settings_override_unrelated_environment(monkeypatch):
    monkeypatch.setenv('PLANNER_BASE_URL', 'https://wrong.invalid/v1')
    monkeypatch.setenv('PLANNER_MODEL', 'wrong-model')
    monkeypatch.delenv('HEXA_MONITOR_API_KEY', raising=False)
    settings = NS(api='responses', api_base='https://actual.invalid/v1', model='actual-model',
                  api_key=lambda: 'private-actual-key', ca_file='')
    conf = configuration(settings)
    assert conf['base_url'] == settings.api_base and conf['model'] == settings.model
    assert conf['api_key'] == 'private-actual-key' and conf['api'] == 'responses'


def test_late_monitor_approval_cannot_execute_after_wall_budget(monkeypatch):
    import hexashell.benches.robocasa.vla as module
    sim, arm, client, run = runner()
    monitor = run._monitor()
    monitor.pre = True
    monitor.review = positive_review('pre_release')
    now = [0.0]
    monkeypatch.setattr(module.time, 'monotonic', lambda: now[0])
    original = monitor.evaluate
    def slow(*args):
        value = original(*args)
        now[0] = 601
        return value
    monitor.evaluate = slow
    out = run.run('place the bowl on the counter', operation='place', max_steps=10)
    assert out['stop'] == 'wall_budget' and not out['steps']
    assert len(out['actions']) == 1 and not out['actions'][0]['applied']
    assert not run.continuation and not sim.frames




def test_initial_closed_pick_still_needs_visual_extraction(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    closed_hand(sim)
    out = run.run('pick up the bowl', operation='pick', max_steps=80)
    assert out['stop'] == 'grasp_review' and len(referee.requests) == 2
    assert referee.requests[0]['step'] >= 3
    assert all(action[6] == 1 for action in sim.actions)


def test_force_reset_invalidates_opening_authorization_without_native_motion(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    closed_hand(sim); client.action_value[6] = 0
    run.run('place the bowl on the counter', operation='place', max_steps=3)
    run.run('place the bowl on the counter', operation='place', max_steps=30, force_reset=True)
    assert len(referee.requests) == 2 and client.resets == 2


def test_release_completion_cannot_exceed_horizon(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    closed_hand(sim); client.action_value[6] = 0; sim.horizon = 4
    out = run.run('place the bowl on the counter', operation='place', max_steps=30)
    assert out['stop'] == 'episode_budget' and out['steps'] == 4
    assert client.n == 1 and len(out['actions']) == len(sim.frames) == 4
    assert len(referee.requests) == 1


def test_unsettled_opening_times_out_instead_of_reporting_release_completed(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, open_wait=12)
    closed_hand(sim); client.action_value[6] = 0
    sim.finger_width = lambda: .04 + .005 * (sim.steps % 2)
    out = run.run('place the bowl on the counter', operation='place', max_steps=40)
    assert out['stop'] == 'monitor_review' and out['steps'] == 12
    assert len(referee.requests) == 1 and not run.continuation


def test_proprioception_displacement_uses_fixed_frame_not_moving_base_coordinates(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, extraction_wait=12)
    client.action = lambda *a, **kw: client.action_value.copy()
    def moving_frame():
        base, relative = np.eye(4), np.eye(4)
        base[0,3], relative[0,3] = .01*sim.steps, -.01*sim.steps
        return base, relative
    arm.site_now = moving_frame
    out = run.run('pick up the bowl', operation='pick', max_steps=70)
    assert out['stop'] == 'monitor_review'
    assert out['gripper_phase']['eef_displacement_m'] == pytest.approx(0)


def test_horizontal_clearance_does_not_require_vertical_lift(tmp_path):
    def reply(request):
        out = positive_review(extracted=json.loads(request['scene'])['checkpoint'] == 'extraction')
        out['result']['object_lifted'] = False
        return out
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path, reply)
    original = client.action
    def horizontal(*args, **kwargs):
        action = original(*args, **kwargs)
        action[0], action[2] = action[2], 0
        return action
    client.action = horizontal
    out = run.run('pick up the bowl', operation='pick', max_steps=80)
    assert out['stop'] == 'grasp_review' and sim.tcp[2,3] == 0


@pytest.mark.parametrize('limits', [dict(settle_steps=0), dict(close_wait=2), dict(open_wait=1),
    dict(verify_steps=65), dict(extraction_m=float('nan')), dict(extraction_m=1), dict(retry_steps=True)])
def test_invalid_limits_fail_before_physics(tmp_path, limits):
    with pytest.raises(ValueError): real_monitor(tmp_path, **limits)


def test_obstructed_but_stationary_fingers_are_not_completed_opening(tmp_path):
    sim, arm, client, run, monitor, referee = real_monitor(tmp_path)
    closed_hand(sim); client.action_value[6] = 0
    sim.finger_width = lambda: .04
    out = run.run('place the bowl on the counter', operation='place', max_steps=40)
    assert out['stop'] == 'monitor_review' and out['steps'] == 32
    assert out['gripper_phase']['grip_level'] == -1
    assert out['gripper_phase']['finger_width_m'] == .04
