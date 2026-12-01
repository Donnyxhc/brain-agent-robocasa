"""Request snapshots replace one another; archives and planner output stay intact."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hexashell.benches.robocasa.memory import PositionMemory
from hexashell.runtime.conversation import Conversation
from hexashell.runtime import llm


def test_many_measurements_send_only_latest_table_without_losing_archive_or_stdout():
    memory = PositionMemory('move mug to shelf')
    cup = memory.remember((1, 2, 3), step=0, label='mug', role='object', thing_id=1)
    shelf = memory.remember((4, 5, 6), step=0, label='shelf', role='destination', thing_id=2)
    conv = Conversation('rules')
    for step in range(40):
        memory.remember((step, 2, 3), step=step, label='mug', memory_id=cup)
        feedback = memory.feedback()
        conv.assistant('', [{'id': f'c{step}', 'type': 'function',
                             'function': {'name': 'python', 'arguments': '{}'}}])
        conv.tool(f'c{step}', f'planner output {step}\n{feedback}', replaceable_feedback=feedback)
    source = copy.deepcopy(conv.messages)
    wire = conv.wire()
    assert len(memory.entries) == 2 and shelf != cup
    assert sum('Position memory (fixed start frame' in m.get('content', '') for m in wire) == 1
    assert wire[-1]['content'].endswith(memory.feedback())
    assert '(39.000, 2.000, 3.000)' in wire[-1]['content']
    assert '(0.000, 2.000, 3.000)' not in wire[-1]['content']
    assert [m['content'] for m in wire if m['role'] == 'tool'] == [f'planner output {i}' for i in range(40)]
    assert all('_replaceable_feedback' not in m for m in wire)
    assert conv.messages == source and conv.wire() == wire
    record = conv.for_record()
    assert sum('Position memory (fixed start frame' in m.get('content', '') for m in record) == 40
    assert all('_replaceable_feedback' not in m for m in record)


def test_only_marked_suffix_is_replaced_even_when_stdout_prints_identical_memory():
    conv = Conversation('rules')
    feedback = 'Position memory: original measured location'
    conv.tool('a', feedback + '\n' + feedback, replaceable_feedback=feedback)
    conv.tool('b', 'ordinary tool output, no automatic feedback')
    assert conv.wire()[1]['content'] == feedback  # Deliberate print survives.
    conv.tool('c', 'perception unavailable', replaceable_feedback='')
    wire = conv.wire()
    assert wire[-1]['content'] == 'perception unavailable'
    assert not any(m.get('role') == 'user' for m in wire)
    with pytest.raises(ValueError, match='exact host-appended suffix'):
        conv.tool('invalid', 'ordinary output', replaceable_feedback='not its suffix')


def test_compaction_clears_dependent_signed_thinking_only_on_wire():
    conv = Conversation('rules')
    def blocks(text):
        return [{'type': 'thinking', 'thinking': text, 'signature': 'signed'},
                {'type': 'text', 'text': text}]
    conv.assistant('before', [], blocks('before'))
    conv.tool('a', 'stdout\nold snapshot', replaceable_feedback='old snapshot')
    conv.assistant('after', [], blocks('after'))
    conv.tool('b', 'error output\nnew snapshot', replaceable_feedback='new snapshot')
    original = copy.deepcopy(conv.messages)
    wire = conv.wire()
    assert wire[1]['_blocks'] == blocks('before')
    assert wire[3]['_blocks'] == [{'type': 'text', 'text': 'after'}]
    assert conv.messages == original
    _, turns = llm.to_anthropic(wire)
    assert turns[-1]['role'] == 'user'


def test_feedback_has_one_coordinate_per_identity_and_preserves_freshness():
    memory = PositionMemory('move mug')
    mid = memory.remember((1, 2, 3), step=0, label='mug', role='object')
    fresh = memory.feedback()
    assert fresh.count('(1.000, 2.000, 3.000)') == 1 and 'current=last' in fresh
    memory.sync(1)
    assert 'current=N/A' in memory.feedback()
    memory.remember((2, 2, 3), step=1, label='mug', memory_id=mid)
    assert len(memory.entries) == 1 and '(1.000, 2.000, 3.000)' not in memory.feedback()
