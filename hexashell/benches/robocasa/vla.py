"""Xiaomi XR1 adapter using the v2 Policy protocol, inside the simulator process.

One prediction consumes one remote cached action, followed by exactly one native
control step. Approved place release has an explicit stationary gripper-completion
subphase, recorded separately without consuming predictions. No SelectAction retries
and no automatic geometric fallback.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import time
from pathlib import Path

import numpy as np

CAMERAS = ('robot0_agentview_left', 'robot0_eye_in_hand', 'robot0_agentview_right')
STATE = (('robot0_base_to_eef_pos', 3), ('robot0_base_to_eef_quat', 4),
         ('robot0_base_pos', 3), ('robot0_base_quat', 4), ('robot0_gripper_qpos', 2))
OPERATIONS = ('arc', 'push_arc', 'rim_pick', 'pick', 'place')
DEFAULT_ENDPOINT = '127.0.0.1:50051'
DEFAULT_POLICY_ROOT = str(Path(__file__).resolve().parents[3] / 'third_party/lerobot_distributed')


def monitor_mode(instruction, operation):
    """Explicit local phase routing; never infer a fixture grasp from close commands."""
    if operation in ('pick', 'place'):
        return operation
    if operation == 'rim_pick' and re.match(r'^(?:pick(?: up)?|grasp|grab|lift)\b', instruction, re.I):
        return 'pick'
    return None


def validate_instruction(instruction):
    """Require a short explicit subtask; never derive one from the full task/target.

    These are format checks, not a grammatical or semantic proof of one action.
    The planner is responsible for verb + concrete object (+ destination).
    """
    if (not isinstance(instruction, str) or not 3 <= len(instruction) <= 160
            or instruction != instruction.strip() or not instruction.isascii()
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 '\-]*", instruction)
            or not 2 <= len(instruction.split()) <= 24
            or re.search(r"\b(?:and|then|finally|please)\b", instruction, re.I)):
        raise ValueError("run_vla: instruction must be one short English verb + object command, "
                         "e.g. 'open the cabinet' or 'pick up the bread'; "
                         "no full task, explanations or chained actions")
    return instruction


def validate(operation, target, max_steps, base_clip, force_reset, instruction):
    validate_instruction(instruction)
    if operation not in OPERATIONS:
        raise ValueError('run_vla: operation must be arc, push_arc, rim_pick, pick or place')
    if target is not None and (not isinstance(target, str) or not target.strip() or len(target) > 160):
        raise ValueError('run_vla: target is a short visual label (review metadata only)')
    if type(max_steps) is not int or not 1 <= max_steps <= 320:
        raise ValueError('run_vla: max_steps must be an integer in 1..320')
    if base_clip is not None and (isinstance(base_clip, bool) or not isinstance(base_clip, (int, float))
                                  or not math.isfinite(base_clip) or not 0 <= base_clip <= 1):
        raise ValueError('run_vla: base_clip must be None or a finite number in 0..1')
    if type(force_reset) is not bool:
        raise ValueError('run_vla: force_reset must be a bool')


class XR1Client:
    """Isolated Policy session. grpc/protobuf are needed only in the sim environment."""
    def __init__(self, endpoint=None, policy_root=None, timeout_s=30.0):
        import grpc
        root = Path(policy_root or os.environ.get('RLDX_POLICY_ROOT', DEFAULT_POLICY_ROOT))
        path = root / 'proto' / 'policy_pb2.py'
        if not path.is_file():
            raise FileNotFoundError(f'{path} missing; set RLDX_POLICY_ROOT to lerobot_distributed')
        spec = importlib.util.spec_from_file_location('_hexashell_policy_pb2', path)
        self.pb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.pb)
        self.timeout_s = float(timeout_s)
        self.session_id = None
        self.request_events = []
        self.channel = grpc.insecure_channel(
            (endpoint or os.environ.get('RLDX_BACKEND_ENDPOINT', DEFAULT_ENDPOINT)).removeprefix('grpc://'),
            options=[('grpc.max_send_message_length', 64 * 1024**2),
                     ('grpc.max_receive_message_length', 64 * 1024**2)])
        self.rpc = {name: self.channel.unary_unary(
            '/lerobot_distributed.policy.Policy/' + name,
            request_serializer=lambda m: m.SerializeToString(), response_deserializer=cls.FromString)
            for name, cls in {'GetSpec': self.pb.PolicySpec, 'OpenSession': self.pb.SessionSpec,
                              'Reset': self.pb.EmptyResponse, 'CloseSession': self.pb.EmptyResponse,
                              'SelectAction': self.pb.Action}.items()}

    def request(self, name, message, timeout=None):
        import grpc
        for attempt in range(1, 4):
            try:
                return self.rpc[name](message, timeout=self.timeout_s if timeout is None else timeout)
            except (grpc.RpcError, TimeoutError, ConnectionError) as exc:
                if isinstance(exc, grpc.RpcError) and exc.code() not in {
                        grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED,
                        grpc.StatusCode.RESOURCE_EXHAUSTED, grpc.StatusCode.ABORTED,
                        grpc.StatusCode.INTERNAL}:
                    raise  # invalid credentials/arguments are not transient network failures
                self.request_events.append(dict(kind='vla_request_failed', method=name,
                                                attempt=attempt, error=f'{type(exc).__name__}: {exc}'))
                if attempt == 3:
                    raise
                time.sleep(.5 * attempt)
                if name == 'SelectAction':
                    # A timed-out prediction may have consumed the remote chunk.
                    # Reset policy cache and replan from this SAME observation;
                    # never replay physics or retry an ambiguous cached action.
                    self.request('Reset', self.pb.ResetRequest(session_id=self.session_id), timeout=5.0)

    @staticmethod
    def validate_spec(spec):
        if (spec.policy_type != 'xr1' or spec.state_dim != 16 or spec.action_dim != 12
                or sorted(spec.scene_image_names) != sorted(CAMERAS)):
            raise ValueError('Expected Xiaomi xr1 Policy: state=16, action=12, RoboCasa left/wrist/right cameras')

    def open(self, horizon):
        self.validate_spec(self.request('GetSpec', self.pb.EmptyRequest()))
        scene = dict(name='hexashell_robocasa', backend={'type': 'robocasa'},
                     embodiment={'type': 'panda_omron'},
                     cameras=[dict(name=n, source=n, height=256, width=256) for n in CAMERAS],
                     obs=dict(state_dim=16, components=['agent_pos'],
                              transforms=['robocasa_agent_pos_to_openpi']),
                     action={'dim': 12}, runtime=dict(max_episode_steps=horizon, fps=20))
        reply = self.request('OpenSession', self.pb.SceneBinding(scene_yaml=json.dumps(scene)))
        if not reply.session_id:
            raise ValueError('Policy returned an empty session ID')
        self.session_id = reply.session_id
        self.validate_spec(reply.policy_spec)
        self.reset()

    def reset(self):
        self.request('Reset', self.pb.ResetRequest(session_id=self.session_id))

    def pack(self, value):
        value = np.ascontiguousarray(value, dtype=np.float32)
        if not np.isfinite(value).all():
            raise ValueError('Non-finite XR1 observation')
        return self.pb.NamedTensor(data=value.tobytes(), shape=value.shape, dtype='float32')

    def observation(self, env, instruction):
        validate_instruction(instruction)
        obs = env._get_observations(force_update=True)
        fields = []
        for name, width in STATE:
            value = np.asarray(obs[name], dtype=np.float32)
            if value.shape != (width,):
                raise ValueError(f'XR1 observation {name} must have shape ({width},)')
            fields.append(value)
        request = self.pb.Observation(batch_size=1, session_id=self.session_id, task=[instruction])
        request.state.CopyFrom(self.pack(np.concatenate(fields)[None]))
        for name in CAMERAS:
            rgb = np.asarray(env.sim.render(width=256, height=256, camera_name=name))[::-1]
            if rgb.shape != (256, 256, 3) or rgb.dtype != np.uint8:
                raise ValueError('XR1 requires uint8 RGB 256x256 images')
            request.images[name].CopyFrom(self.pack(rgb.transpose(2, 0, 1)[None] / 255.0))
        return request

    def action(self, env, instruction, timeout=None):
        request = self.observation(env, instruction)
        result = self.request('SelectAction', request, timeout).action
        if (tuple(result.shape) != (1, 12) or result.dtype != 'float32' or len(result.data) != 48):
            raise ValueError('XR1 must return float32 (1,12) action with 48 bytes')
        action = np.frombuffer(result.data, dtype=np.float32).copy()
        if not np.isfinite(action).all():
            raise ValueError('Non-finite XR1 action')
        return action

    def close(self):
        try:
            if self.session_id:
                self.request('CloseSession', self.pb.SessionRequest(session_id=self.session_id), timeout=5.0)
        finally:
            self.session_id = None
            self.channel.close()


def native_action(env, action, base_clip):
    """PandaOmronKeyConverter.unmap_action contract, then official part index assembly.

    Policy gripper/mode are 0..1; RoboCasa expects -1/+1. In particular zero is
    OPEN/ARM mode, not a neutral native command. base_motion includes the torso.
    """
    a = np.asarray(action, dtype=float).copy()
    if a.shape != (12,) or not np.isfinite(a).all():
        raise ValueError('Invalid XR1 action')
    if base_clip is not None:
        a[7:11] = np.clip(a[7:11], -base_clip, base_clip)
    parts = {'robot0_right': a[:6], 'robot0_right_gripper': -1.0 if a[6] < .5 else 1.0,
             'robot0_base': a[7:10], 'robot0_torso': a[10:11],
             'robot0_base_mode': -1.0 if a[11] < .5 else 1.0}
    if len(env.robots) != 1 or env.action_dim != 12:
        raise ValueError('XR1 requires one PandaOmron with 12 native actions')
    robot = env.robots[0]
    cc = robot.composite_controller
    out = np.zeros(cc.action_limits[0].shape)
    filled = np.zeros(out.shape, bool)
    for part in cc.part_controllers:
        start, end = cc._action_split_indexes[part]
        out[start:end] = parts.pop(robot.robot_model.naming_prefix + part)
        filled[start:end] = True
    out[-1] = parts.pop(robot.robot_model.naming_prefix + 'base_mode')
    filled[-1] = True
    if parts or out.shape != (12,) or not filled.all():
        raise ValueError('Unexpected PandaOmron controller parts')
    return out


class VLARunner:
    def __init__(self, sim, robot, client_factory=XR1Client, *, monitor_factory=None,
                 monitor_config=None, monitor_dir=None):
        self.sim, self.robot, self.factory = sim, robot, client_factory
        self.client = None
        self.continuation = None
        self.monitor = None
        self.monitor_factory = monitor_factory
        self.monitor_config = monitor_config or {}
        self.monitor_dir = monitor_dir

    def close(self):
        client, self.client = self.client, None
        self.continuation = None
        if client is not None:
            client.close()
        if self.monitor is not None:
            self.monitor.close()

    def _monitor(self):
        if self.monitor is None:
            if self.monitor_factory is not None:
                self.monitor = self.monitor_factory()
            else:
                from .vla_monitor import EpisodeMonitor
                if self.monitor_dir is None:
                    raise RuntimeError('Monitor requires an episode record directory')
                self.monitor = EpisodeMonitor(self.sim, self.robot, config=self.monitor_config,
                                              output_dir=self.monitor_dir)
        return self.monitor

    def run(self, instruction, *, operation, target=None, max_steps=320, base_clip=.1, force_reset=False):
        validate(operation, target, max_steps, base_clip, force_reset, instruction)
        sim, robot = self.sim, self.robot
        before = sim.steps
        result = dict(instruction=instruction, operation=operation, target=target, policy='xr1', stop='cap', steps=0,
                      success=False, error=None, cache_reset=False, monitor=None, monitor_events=[],
                      actions=[], monitor_mode=monitor_mode(instruction, operation), notes=[])
        started = time.monotonic()
        deadline = started + 600.0
        touched_physics = False
        policy_client = self.client
        request_start = len(getattr(policy_client, "request_events", []))
        try:
            if sim.over:
                result['stop'] = 'success' if sim.success else 'episode_budget'
                return result
            identity = (sim.steps, instruction, operation, target, base_clip)
            continuing = not force_reset and self.continuation == identity
            monitor = self._monitor() if result['monitor_mode'] else None
            if monitor is not None:
                monitor.begin(instruction, operation, target, reset=not continuing)
                result['notes'].append('Monitor is an RGB estimate, not contact truth or task success. '
                    'Pick continues through closure and VLA extraction before a verified handoff. '
                    'Approved release uses logged stationary gripper-completion steps. '
                    'GPT checks release outcome and possible loss.')
            else:
                result['notes'].append('Grasp/release Monitor disabled for this operation. '
                    'Fixture closing/opening does not interrupt VLA; inspect actual progress after the call.')
            if self.client is None:
                self.client = self.factory()
                policy_client = self.client
                self.client.open(sim.horizon)
                result['cache_reset'] = True
            elif force_reset or self.continuation != identity:
                self.client.reset()
                result['cache_reset'] = True
            for _ in range(min(max_steps, sim.horizon - sim.steps)):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    result['stop'] = 'wall_budget'
                    break
                completing_release = monitor is not None and monitor.stage == 'opening'
                # This is an explicit, bounded gripper subphase, not another policy
                # prediction or a geometric fallback. Arm/base deltas stay zero.
                action = (np.zeros(12, dtype=np.float32) if completing_release else
                          self.client.action(sim.env, instruction, timeout=min(30.0, remaining)))
                native = native_action(sim.env, action, 0 if completing_release else base_clip)
                record = dict(step_before=sim.steps, policy=None if completing_release else action.tolist(),
                              native=native.tolist(), applied=False,
                              controller='gripper_completion' if completing_release else 'xiaomi')
                result['actions'].append(record)
                event = monitor.before_step(action) if monitor is not None else None
                if event:
                    review = monitor.evaluate(event, action, deadline)
                    result['monitor'] = review
                    result['monitor_events'].append(review)
                    decision = review.get('result', {})
                    ready = (review.get('ok') is True and decision.get('verdict') == 'ready_to_release'
                             and decision.get('safe_to_release') is True)
                    if not ready:
                        record['vetoed'] = 'pre_release'
                        result['stop'] = 'monitor_review'
                        result['notes'].append('Proposed open action was NOT executed. Inspect target/support; '
                                               'uncertain or failed Monitor cannot authorize release.')
                        break
                    monitor.authorize_release()
                    # Do not move a partly released object while finishing opening.
                    native = native_action(sim.env, np.zeros(12), 0)
                    record.update(native=native.tolist(), controller='gripper_completion')
                # A slow referee/RPC cannot authorize motion after this call's wall budget.
                if time.monotonic() >= deadline:
                    result['stop'] = 'wall_budget'
                    break
                touched_physics = True
                try:
                    sim.step(native)
                finally:
                    if sim.steps > record['step_before']:
                        record.update(applied=True, step_after=sim.steps)
                        robot._record()
                result['steps'] = sim.steps - before
                # Success/horizon keep their original precedence. No terminal VLM request.
                if sim.over:
                    result['stop'] = 'success' if sim.success else 'episode_budget'
                    break
                after = monitor.after_step(action) if monitor is not None else None
                if monitor is not None:
                    record['gripper_phase'] = monitor.feedback()
                    if monitor.stop:
                        result['stop'] = monitor.stop
                        result['notes'].append(monitor.note)
                        break
                if after:
                    review = monitor.evaluate(after, action, deadline)
                    result['monitor'] = review
                    result['monitor_events'].append(review)
                    stop, note = monitor.accept_grasp_review(review)
                    result['notes'].append(note)
                    if stop:
                        result['stop'] = stop
                        break
            if monitor is not None:
                result['gripper_phase'] = monitor.feedback()
            # Only capped uninterrupted calls can reuse the remote action chunk. A veto
            # consumes a prediction without physics; never continue its stale cached tail.
            self.continuation = ((sim.steps, instruction, operation, target, base_clip)
                                 if result['stop'] == 'cap' else None)
        except Exception as exc:
            result['stop'] = 'error'
            result['error'] = f'{type(exc).__name__}: {exc}'
            try:
                self.close()
            except Exception as cleanup:
                result['notes'].append(f'Policy cleanup failed: {cleanup}')
        finally:
            result['request_events'] = list(getattr(policy_client, 'request_events', []))[request_start:]
            result.update(steps=sim.steps-before, success=bool(sim.success), control_attempted=touched_physics)
            if touched_physics:
                _, robot.hold = robot.site_now()
                robot.integral[:] = 0
                robot.came_from = sim.arm_joints()
                robot.grip_goal = robot.level()
                robot.count_anew()
        return result
