"""Episode-local RGB Monitor adapter. No object/contact/success labels enter the referee.

Reuse the cloned Monitor gate for evidence/history/artifacts, with an explicit XR1
command-edge adapter (gripper is index 6, not Monitor's legacy robocasa index 11).
Only post_grasp and pre_release are supported. Fixture and native tools are not monitored.
"""
from __future__ import annotations

import base64
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import time

import numpy as np

from .vla import CAMERAS, monitor_mode


def configuration(settings=None):
    """Private host -> simulator config; never include this in agent records."""
    base = settings.api_base if settings else os.environ.get('PLANNER_BASE_URL', '')
    model = settings.model if settings else os.environ.get('PLANNER_MODEL', '')
    api = settings.api if settings else os.environ.get('PLANNER_API', 'responses')
    key = os.environ.get('HEXA_MONITOR_API_KEY', '')
    if not key and settings is not None:
        try:
            key = settings.api_key()
        except RuntimeError:
            pass  # fail at a visual checkpoint without moving or using an oracle
    key = key or os.environ.get('OPENAI_API_KEY') or os.environ.get('RELAY_API_KEY', '')
    return dict(base_url=os.environ.get('HEXA_MONITOR_BASE_URL') or base, api_key=key,
                model=os.environ.get('HEXA_MONITOR_MODEL') or model,
                api=os.environ.get('HEXA_MONITOR_API') or api,
                reasoning=os.environ.get('HEXA_MONITOR_REASONING', 'medium'),
                max_tokens=int(os.environ.get('HEXA_MONITOR_MAX_TOKENS', '4096')),
                timeout_s=float(os.environ.get('HEXA_MONITOR_TIMEOUT_S', '90')),
                retries=int(os.environ.get('HEXA_MONITOR_RETRIES', '2')),
                interval=int(os.environ.get('HEXA_MONITOR_SAMPLE_STEPS', '20')),
                confirmation=int(os.environ.get('HEXA_MONITOR_CLOSE_STEPS', '3')),
                settle_steps=int(os.environ.get('HEXA_MONITOR_SETTLE_STEPS', '3')),
                close_wait=int(os.environ.get('HEXA_MONITOR_CLOSE_WAIT_STEPS', '32')),
                extraction_m=float(os.environ.get('HEXA_MONITOR_EXTRACTION_M', '0.05')),
                verify_steps=int(os.environ.get('HEXA_MONITOR_VERIFY_STEPS', '5')),
                extraction_wait=int(os.environ.get('HEXA_MONITOR_EXTRACTION_WAIT_STEPS', '64')),
                retry_steps=int(os.environ.get('HEXA_MONITOR_RETRY_STEPS', '8')),
                max_grasp_reviews=int(os.environ.get('HEXA_MONITOR_MAX_GRASP_REVIEWS', '3')),
                open_wait=int(os.environ.get('HEXA_MONITOR_OPEN_WAIT_STEPS', '32')),
                ca_file=os.environ.get('HEXA_MONITOR_CA_FILE') or (settings.ca_file if settings else ''))


def gate_module():
    # Load precisely the checkout's gate, without sys.path collisions with another
    # package named monitor or importing its unrelated legacy Chat client.
    name = '_hexashell_monitor_gate'
    if name not in sys.modules:
        path = Path(__file__).resolve().parents[3] / 'monitor/monitor/gate.py'
        if not path.is_file():
            raise RuntimeError(f'Monitor source missing: {path}')
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(name, None)
            raise
    return sys.modules[name]


SYSTEM = '''You are a visual gripper-event referee, not a controller or task-success oracle.
Use ONLY the supplied chronological RGB frames and the stated local instruction/target.
Commands are intent, not contact evidence. Occlusion, a closed hand or a stationary object
alone do not prove a grasp. Compare fingers and the target across views and times.
This Monitor is ONLY for movable-object pick/rim_pick and place, never door/fixture operation.
At checkpoint=closed, judge target identity and opposing-finger capture after closure settles;
an object still on its support is NOT by itself evidence of a failed grasp. Do not require a
lift at this checkpoint. At checkpoint=extraction, compare close_candidate, closed, extraction
and current frames: require the SAME target to move with the hand and visibly clear its prior
support, upward OR along a clear horizontal exit. A hand displacement or closed command is
only a scheduling cue, never evidence of object motion. Occluded clearance/co-motion => uncertain.
Never infer a free lift unless visible. For pre_release, judge the current target's alignment
with visible support/container. Unknown or missing support/identity => uncertain.
Output ONE JSON object, no markdown. Always include verdict, confidence (0..1), reason
(string), evidence (array of strings).
post_grasp: verdict grasped|not_grasped|uncertain, object_grasped (bool),
target_object_grasped (bool), object_lifted (bool), target_moves_with_gripper (bool),
object_clear_of_support (bool), grasp_relation (string). The last two booleans may be false
at checkpoint=closed; both must have visual evidence at checkpoint=extraction to allow carry.
pre_release: verdict ready_to_release|not_ready|uncertain, safe_to_release (bool),
target_relation (string). Ready is a visual prediction, never proof of stable placement
or full-task success. Do not claim unseen subsequent outcomes.'''


def validate_result(value, event):
    if not isinstance(value, dict):
        raise ValueError('Monitor response must be an object')
    allowed = ({'grasped', 'not_grasped', 'uncertain'} if event == 'post_grasp'
               else {'ready_to_release', 'not_ready', 'uncertain'})
    if value.get('verdict') not in allowed:
        raise ValueError('Invalid Monitor verdict')
    confidence = value.get('confidence')
    if (type(confidence) not in (int, float) or not math.isfinite(confidence)
            or not 0 <= confidence <= 1):
        raise ValueError('Invalid Monitor confidence')
    if not isinstance(value.get('reason'), str) or not value['reason'].strip():
        raise ValueError('Missing Monitor reason')
    evidence = value.get('evidence')
    if not isinstance(evidence, list) or not all(isinstance(v, str) for v in evidence):
        raise ValueError('Invalid Monitor evidence')
    fields = ('object_grasped', 'target_object_grasped', 'object_lifted',
              'target_moves_with_gripper', 'object_clear_of_support') if event == 'post_grasp' else ('safe_to_release',)
    if any(type(value.get(key)) is not bool for key in fields):
        raise ValueError('Monitor decision fields must be booleans')
    # Inconsistent positive answers can never enable a handoff/open action.
    if event == 'post_grasp' and value['verdict'] == 'grasped':
        if not (value['object_grasped'] and value['target_object_grasped'] and evidence):
            value['verdict'] = 'uncertain'
    if event == 'pre_release' and value['verdict'] == 'ready_to_release':
        if not (value['safe_to_release'] and evidence):
            value['verdict'] = 'uncertain'
    return value


class Referee:
    """Use the project's Responses/Chat protocol, preserving usage and actual prompts."""
    def __init__(self, config):
        self.config = config
        self.deadline = 0.0

    def evaluate(self, *, event_type, task, scene, step, frames):
        from ...runtime.llm import Gateway
        from ...runtime.responses import ResponsesGateway
        c = self.config
        if not all(c.get(key) for key in ('base_url', 'api_key', 'model')):
            raise RuntimeError('Monitor needs API base/key/model; set HEXA_MONITOR_* or planner environment')
        if c['api'] not in ('responses', 'openai-responses', 'chat', 'openai'):
            raise ValueError('HEXA_MONITOR_API must be responses or chat')
        parts = [dict(type='text', text=json.dumps(dict(event=event_type, instruction=task,
                                                       context=json.loads(scene), step=step)))]
        manifest = [parts[0]]
        for frame in frames:
            meta = {key: frame[key] for key in ('phase', 'step', 'camera')}
            parts.append(dict(type='text', text=json.dumps(meta)))
            parts.append(dict(type='image_url', image_url={'url': 'data:image/jpeg;base64,' +
                              base64.b64encode(frame['jpeg']).decode('ascii')}))
            manifest.append(dict(type='image', **meta))
        metadata = dict(prompt={'version': 'hexashell-gripper-v2-staged', 'system': SYSTEM, 'user_parts': manifest},
                        model=c['model'], api=c['api'], usage={}, attempts=[], raw_response='')
        cls = ResponsesGateway if c['api'] in ('responses', 'openai-responses') else Gateway
        gateway = cls(c['base_url'], c['api_key'], c['model'],
                      reasoning_effort=c['reasoning'] or None, max_tokens=c['max_tokens'],
                      request_timeout_s=c['timeout_s'], retries=int(c.get('retries', 2)), stream=True,
                      log=metadata['attempts'].append, ca_file=c.get('ca_file') or None)
        try:
            reply = gateway.ask([dict(role='system', content=SYSTEM), dict(role='user', content=parts)], [],
                                deadline=min(self.deadline, time.monotonic() + c['timeout_s'] * (1 + int(c.get('retries', 2)))))
            metadata.update(raw_response=reply.text, usage=reply.usage)
            if reply.finish_reason != 'stop':
                raise ValueError('Monitor response incomplete')
            parsed = validate_result(json.loads(reply.text), event_type)
            return json.loads(json.dumps(dict(result=parsed, **metadata)).replace(c['api_key'], '[redacted]'))
        except Exception as exc:
            # The gate saves failed attempts, partial text and paid usage too.
            # Credentials are never added to metadata or the returned exception.
            safe = str(exc).replace(c['api_key'], '[redacted]')
            error = RuntimeError(safe)
            error.vlm_metadata = json.loads(json.dumps(metadata).replace(c['api_key'], '[redacted]'))
            raise error from None
        finally:
            gateway.close()


class EpisodeMonitor:
    """RGB decisions scheduled by robot proprioception, never by object truth.

    Closed -> VLA extraction -> temporal visual verification -> handoff.
    Place authorizes one stationary, bounded open-completion phase.
    """
    def __init__(self, sim, robot, *, config, output_dir, referee=None):
        self.sim, self.robot = sim, robot
        self.config = config
        defaults = dict(confirmation=3, settle_steps=3, close_wait=32, extraction_m=.05,
                        verify_steps=5, extraction_wait=64, retry_steps=8,
                        max_grasp_reviews=3, open_wait=32)
        self.limits = {k: config.get(k, v) for k, v in defaults.items()}
        for key, value in self.limits.items():
            if (key != 'extraction_m' and (type(value) is not int or value < 1)) or (
                    key == 'extraction_m' and (type(value) not in (int, float)
                    or not math.isfinite(value) or not .01 <= value <= .15)):
                raise ValueError(f'Invalid Monitor limit: {key}')
        if (self.limits['close_wait'] < max(self.limits['confirmation'], self.limits['settle_steps'])
                or self.limits['open_wait'] < self.limits['settle_steps']
                or self.limits['extraction_wait'] < self.limits['verify_steps']
                or config.get('timeout_s', 90) <= 0 or config.get('max_tokens', 4096) < 1):
            raise ValueError('Monitor wait windows must cover confirmation/settling; budgets must be positive')
        self.referee = referee or Referee(config)
        module = gate_module()
        self.gate = module.PnPReleaseGate(module.PnPReleaseGateConfig(
            sample_interval_steps=config.get('interval', 20), max_process_samples=3,
            closed_confirmation_steps=self.limits['confirmation'],
            grasp_confirmation_steps=self.limits['confirmation'],
            grasp_max_wait_steps=self.limits['close_wait'],
            fail_open=False, output_dir=str(output_dir)), self.referee)
        self.gate.reset(task='local VLA operations', scene='hexashell',
                        backend='rldx_robocasa365', obs=self.observation())
        self.last_context = None
        self.last_step = sim.steps
        self.stage, self.stop, self.note = 'idle', None, ''
        self.instruction = self.operation = self.target = self.mode = None

    def observation(self):
        images = {}
        for cam in CAMERAS:
            rgb = np.asarray(self.sim.env.sim.render(width=256, height=256, camera_name=cam))[::-1]
            if rgb.shape != (256, 256, 3) or rgb.dtype != np.uint8:
                raise ValueError('Monitor needs uint8 RGB 256x256 for all three cameras')
            images[cam] = rgb[None].copy()
        return {'images': images}

    def position(self):
        # Both transforms describe the robot, not a task object. Compose them so
        # a base-frame change cannot be mistaken for an end-effector displacement.
        base, hand = self.robot.site_now()
        xyz = (base @ hand)[:3, 3].copy()
        if not np.isfinite(xyz).all():
            raise ValueError('Non-finite end-effector proprioception')
        return xyz

    def width(self):
        width = float(self.sim.finger_width())
        if not math.isfinite(width):
            raise ValueError('Non-finite finger proprioception')
        return width

    def capture(self, phase):
        return gate_module()._capture_images(self.observation(), phase=phase, step=self.sim.steps)

    def begin(self, instruction, operation, target, *, reset=False):
        context = (instruction, operation, target)
        self.instruction, self.operation, self.target = context
        self.mode = monitor_mode(instruction, operation)
        if reset or self.last_step != self.sim.steps or self.last_context != context:
            self.stage = 'holding' if self.mode == 'place' else 'approach'
            self.stop, self.note = None, ''
            self.closed_steps = self.stable_steps = self.open_steps = 0
            self.qualified_steps = self.reviews = self.uncertain_retries = 0
            self.anchor = None
            self.extraction_started = self.review_due = self.checkpoint = None
            self.previous_width = self.width()
            self.closed_images = self.candidate_images = self.extraction_images = None
            # New local operation gets its own visual baseline, while the gate's
            # event history/counters and artifact directory remain episode-local.
            self.gate._initial = self.capture('operation_start')
            self.gate._process.clear()
        self.last_context = context
        self.last_step = self.sim.steps

    def before_step(self, action):
        # Pick preparation/regrasp opens are NOT object releases. Fixtures never
        # enter this monitor at all. A place release needs explicit authorization.
        if self.mode == 'place' and self.stage == 'holding' and action[6] < .5:
            return 'pre_release'
        return None

    def authorize_release(self):
        self.stage = 'opening'
        self.open_steps = self.stable_steps = 0
        self.previous_width = self.width()

    def _review(self, checkpoint):
        self.checkpoint = checkpoint
        return 'post_grasp'

    def after_step(self, action):
        self.last_step = self.sim.steps
        width = self.width()
        self.stable_steps = self.stable_steps + 1 if abs(width - self.previous_width) <= .0005 else 0
        self.previous_width = width
        if self.sim.steps % self.gate.config.sample_interval_steps == 0:
            self.gate.observe(step=self.sim.steps, obs=self.observation())
        if self.stage == 'opening':
            self.open_steps += 1
            # Panda's nominal full gap is 8 cm. A settled but obstructed opening
            # must not be reported as completed merely because its command saturated.
            complete = (self.robot.level() <= -1 + 1e-6 and width >= .075
                        and self.stable_steps >= self.limits['settle_steps'])
            if complete or self.open_steps >= self.limits['open_wait']:
                self.stop = 'release_review' if complete else 'monitor_review'
                self.note = ('Approved stationary opening completed; this is NOT visual proof of release/support. '
                             'GPT must inspect support and the fingers before retreat.' if complete else
                             'Approved opening did not settle within its bounded window. Inspect before recovery.')
            return None
        if self.mode != 'pick':
            return None
        if action[6] < .5:
            # A policy may reopen to adjust its approach. Invalidate all evidence
            # for this candidate, but retain total review/retry limits for the call.
            self.stage = 'approach'
            self.closed_steps = self.qualified_steps = self.stable_steps = 0
            self.anchor = self.extraction_started = self.review_due = None
            self.closed_images = self.candidate_images = self.extraction_images = None
            return None
        if self.stage == 'approach':
            self.stage = 'closing'
            self.anchor = self.position()
            self.candidate_images = self.capture('close_candidate')
            self.closed_steps = self.stable_steps = 0
        self.closed_steps += 1
        if self.reviews >= self.limits['max_grasp_reviews']:
            self.stop, self.note = 'monitor_review', 'Bounded grasp-review budget exhausted; inspect before retrying.'
            return None
        if self.stage == 'extracting':
            displacement = float(np.linalg.norm(self.position() - self.anchor))
            if displacement >= self.limits['extraction_m']:
                if not self.qualified_steps:
                    self.extraction_images = self.capture('extraction')
                self.qualified_steps += 1
            else:
                self.qualified_steps = 0
                self.extraction_images = None
        if self.review_due is not None:
            if self.sim.steps >= self.review_due:
                self.review_due = None
                return self._review('extraction' if self.stage == 'extracting' else 'closed')
            return None
        if self.stage == 'closing':
            settled = (self.robot.level() >= 1 - 1e-6
                       and self.stable_steps >= self.limits['settle_steps']
                       and self.closed_steps >= self.limits['confirmation'])
            if settled or self.closed_steps >= self.limits['close_wait']:
                return self._review('closed')
        elif self.stage == 'extracting':
            elapsed = self.sim.steps - self.extraction_started
            if self.qualified_steps >= self.limits['verify_steps'] or elapsed >= self.limits['extraction_wait']:
                return self._review('extraction')
        return None

    def accept_grasp_review(self, review):
        self.reviews += 1
        decision = review.get('result', {})
        positive = (review.get('ok') is True and decision.get('verdict') == 'grasped'
                    and decision.get('target_object_grasped') is True
                    and decision.get('object_grasped') is True)
        if review.get('ok') is not True:
            return 'monitor_review', 'Visual referee unavailable; inspect before further motion.'
        if decision.get('verdict') == 'uncertain':
            if not self.uncertain_retries and self.reviews < self.limits['max_grasp_reviews']:
                self.uncertain_retries += 1
                self.review_due = self.sim.steps + self.limits['retry_steps']
                return None, 'Visual evidence uncertain; allow one bounded VLA observation window, then recheck.'
            return 'monitor_review', 'Visual evidence remains uncertain after a bounded recheck.'
        if not positive:
            return 'monitor_review', 'Settled-gripper visual check did not establish the intended hold; inspect and correct.'
        if self.checkpoint == 'closed':
            if (self.robot.level() < 1 - 1e-6
                    or self.stable_steps < self.limits['settle_steps']):
                return 'monitor_review', 'Closure wait exhausted without settled closure; no grasp handoff.'
            self.closed_images = self.capture('closed')
            self.stage = 'extracting'
            self.extraction_started = self.sim.steps
            self.qualified_steps = 0
            return None, 'Target capture candidate only; VLA continues a short clear extraction before handoff.'
        verified = (self.qualified_steps >= self.limits['verify_steps']
                    and decision.get('target_moves_with_gripper') is True
                    and decision.get('object_clear_of_support') is True)
        if verified:
            self.stage = 'verified'
            return 'grasp_review', ('RGB target capture, co-motion and clearance verified after VLA extraction. '
                                    'GPT checks fresh views, then goto/drive handles transport.')
        return 'monitor_review', ('Extraction did not establish sustained end-effector displacement AND visual '
                                  'target co-motion/clearance. Inspect; no verified grasp handoff.')

    def feedback(self):
        displacement = 0.0 if self.anchor is None else float(np.linalg.norm(self.position() - self.anchor))
        return dict(stage=self.stage, checkpoint=self.checkpoint, close_steps=self.closed_steps,
                    stable_steps=self.stable_steps, opening_steps=self.open_steps,
                    grip_level=float(self.robot.level()), finger_width_m=self.width(),
                    eef_displacement_m=displacement, qualified_steps=self.qualified_steps,
                    reviews=self.reviews)

    def evaluate(self, event, action, deadline):
        if deadline - time.monotonic() <= 1:
            return dict(event_type=event, step=self.sim.steps, ok=False, error='Monitor wall budget exhausted')
        self.gate._start_event(event)
        self.referee.deadline = deadline
        # Preserve candidate and closed frames across periodic sampling, so the
        # extraction verdict compares the same object before and after motion.
        process = self.gate._process
        evidence = list(process)
        evidence.extend(group for group in (self.candidate_images, self.closed_images, self.extraction_images) if group)
        unique = {group[0]['step']: group for group in evidence if group}
        self.gate._process = [unique[step] for step in sorted(unique)]
        context = dict(operation=self.operation, target=self.target,
                       checkpoint=self.checkpoint if event == 'post_grasp' else 'pre_release',
                       robot_proprioception=self.feedback())
        try:
            result = self.gate.evaluate_event(event_type=event, step=self.sim.steps,
                task=self.instruction, scene=json.dumps(context), obs=self.observation(), action=action)
        finally:
            self.gate._process = process
        result['checkpoint'] = context['checkpoint']
        return {key: value for key, value in result.items() if key != 'images'}

    def close(self):
        pass
