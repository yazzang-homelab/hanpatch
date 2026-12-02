"""The OCI hub's `b-ai/*` relay lanes: served-model fail-closed check, judge identities."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from hanpatch import providers as P
from hanpatch import qa as qamod
from hanpatch import qagate

OCI_BASE = P.ENDPOINTS['oci'][0]


class _Response:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self._body).encode()


def _serve(monkeypatch, body, seen=None):
    def open_request(request, timeout):
        if seen is not None:
            seen['data'] = request.data
        return _Response(body)
    monkeypatch.setattr(P.urllib.request, 'urlopen', open_request)


def _reply(model, content='{"ok": 1}', reasoning=None, finish='stop'):
    msg = {'content': content}
    if reasoning is not None:
        msg['reasoning_content'] = reasoning
    body = {'choices': [{'message': msg, 'finish_reason': finish}]}
    if model is not ...:
        body['model'] = model
    return body


def _bai():
    return P.Provider('oci', OCI_BASE, 'k', 'b-ai/deepseek-v4.1-flash')


# --- served-model check -----------------------------------------------------

def test_exact_full_requested_id_is_accepted(monkeypatch):
    _serve(monkeypatch, _reply('b-ai/deepseek-v4.1-flash'))
    prov = _bai()
    assert prov.chat('s', 'u') == '{"ok": 1}'
    assert prov.errors == 0 and prov.consecutive_errors == 0


def test_bare_stripped_owner_prefix_is_accepted(monkeypatch):
    _serve(monkeypatch, _reply('deepseek-v4.1-flash'))
    assert _bai().chat('s', 'u') == '{"ok": 1}'


@pytest.mark.parametrize('served', [
    'b-ai/qwen3.8-flash',            # a different relayed model
    'DeepSeek-V4.1-Flash',           # case variant: no normalization
    'deepseek-v4.1-flash-0731',      # dated snapshot: no alias
    'gpt-6-astra',                   # the hub's own seat
    '',
    None,                            # non-string
    42,                              # non-string
    ...,                             # key missing
])
def test_wrong_missing_or_nonstring_served_model_fails_closed(monkeypatch, served):
    _serve(monkeypatch, _reply(served))
    prov = _bai()
    with pytest.raises(RuntimeError, match='served model mismatch'):
        prov.chat('s', 'u')
    assert prov.errors == 1 and prov.consecutive_errors == 1


def test_mismatch_is_refused_before_content_is_read(monkeypatch):
    # Content is present and well-formed; the check must still refuse rather than
    # relabel the provenance to the model that actually answered.
    body = _reply('qwen3.8-flash')
    body['choices'][0]['message']['content'] = '{"0": {"a": 5, "f": 5, "d": "pass"}}'
    _serve(monkeypatch, body)
    with pytest.raises(RuntimeError, match='served model mismatch'):
        _bai().chat('s', 'u')


def test_other_oci_models_are_unaffected_by_the_check(monkeypatch):
    _serve(monkeypatch, _reply('gpt-5.6-luna-2026-09-01'))
    prov = P.Provider('oci', OCI_BASE, 'k', 'gpt-5.6-luna')
    assert prov.chat('s', 'u') == '{"ok": 1}'
    _serve(monkeypatch, _reply(...))
    assert prov.chat('s', 'u') == '{"ok": 1}'


def test_bai_prefix_on_another_endpoint_is_unaffected(monkeypatch):
    _serve(monkeypatch, _reply('something-else'))
    prov = P.Provider('a6', 'https://a6.a6api.com/v1', 'k', 'b-ai/deepseek-v4.1-flash')
    assert prov.chat('s', 'u') == '{"ok": 1}'


def test_oci_request_knobs_unchanged_and_body_is_utf8(monkeypatch):
    seen = {}
    _serve(monkeypatch, _reply('deepseek-v4.1-flash'), seen)
    _bai().chat('심사관', '한국어 원문')
    payload = json.loads(seen['data'].decode('utf-8'))
    assert payload['reasoning_effort'] == 'low'
    assert payload['response_format'] == {'type': 'json_object'}
    assert payload['model'] == 'b-ai/deepseek-v4.1-flash'
    # Literal Korean bytes on the wire, not `\uXXXX` escapes.
    assert '한국어 원문'.encode('utf-8') in seen['data']
    assert b'\\ud55c' not in seen['data']


# --- content contract for the relays -----------------------------------------

@pytest.mark.parametrize('content,reasoning', [
    ('', 'Let me evaluate each...'),      # reasoning-only
    (None, 'Let me evaluate each...'),
    ('', None),                           # empty
    ('   ', None),
    (None, None),
    ({'a': 1}, None),                     # non-string content
    (7, None),
])
def test_bai_refuses_missing_or_reasoning_only_content(monkeypatch, content, reasoning):
    _serve(monkeypatch, _reply('deepseek-v4.1-flash', content=content, reasoning=reasoning))
    prov = _bai()
    with pytest.raises(RuntimeError, match='no content'):
        prov.chat('s', 'u')
    assert prov.errors == 1 and prov.consecutive_errors == 1


def test_bai_refuses_truncated_reply_even_with_content(monkeypatch):
    _serve(monkeypatch, _reply('deepseek-v4.1-flash', content='{"0": {"a": 5', finish='length'))
    prov = _bai()
    with pytest.raises(RuntimeError, match='finish_reason=length'):
        prov.chat('s', 'u')
    assert prov.errors == 1


def test_bai_returns_content_only_when_reasoning_is_present(monkeypatch):
    _serve(monkeypatch, _reply('deepseek-v4.1-flash', content='{"0": {"d": "pass"}}',
                               reasoning='scratchpad text'))
    prov = _bai()
    assert prov.chat('s', 'u') == '{"0": {"d": "pass"}}'
    assert prov.errors == 0 and prov.consecutive_errors == 0


def test_generic_reasoning_fallback_still_applies_to_other_lanes(monkeypatch):
    _serve(monkeypatch, _reply('gpt-5.6-luna', content='', reasoning='fallback text'))
    prov = P.Provider('oci', OCI_BASE, 'k', 'gpt-5.6-luna')
    assert prov.chat('s', 'u') == 'fallback text'
    _serve(monkeypatch, _reply('x', content='{"ok": 1}', finish='length'))
    assert P.Provider('a6', 'https://a6.a6api.com/v1', 'k', 'qwen3.8-max').chat('s', 'u') == '{"ok": 1}'


# --- judge identities -------------------------------------------------------

def test_bai_judges_are_three_distinct_known_identities():
    assert len(qamod.BAI_JUDGES) == 3
    assert all(j in qamod.JUDGES for j in qamod.BAI_JUDGES)
    assert all(j.startswith('oci:b-ai/') for j in qamod.BAI_JUDGES)
    idents = {qamod.lane_model(j) for j in qamod.BAI_JUDGES}
    assert len(idents) == 3
    assert not any(qamod.reserved(j) for j in qamod.BAI_JUDGES)
    assert not any('claude' in j for j in qamod.BAI_JUDGES)


def test_bai_judges_are_not_in_any_implicit_pool():
    assert not set(qamod.BAI_JUDGES) & set(qamod.CHEAP_QA_JUDGES)
    assert not set(qamod.BAI_JUDGES) & set(qamod.LEGACY_JUDGES)
    assert not set(qamod.BAI_JUDGES) & set(qamod.RETIRED_JUDGES)
    assert not set(qamod.BAI_JUDGES) & set(qamod.LUNA_JUDGES)


def test_prior_identities_are_preserved():
    for lane in (qamod.GATEWAY_JUDGES + qamod.LUNA_JUDGES + qamod.LEGACY_JUDGES
                 + qamod.RETIRED_JUDGES + qamod.codex_judges() + qamod.claude_judges()):
        assert lane in qamod.JUDGES or lane in qamod.REVOKED_GATEWAY_LANES
    assert qagate.REQUIRED_JUDGES == 2


def test_explicit_models_admit_bai_and_default_pool_does_not(monkeypatch):
    monkeypatch.delenv('HANPATCH_QA_MODELS', raising=False)
    monkeypatch.setattr(qamod, '_POOL_OVERRIDE', '')
    assert qamod.active_judges() == qamod.CHEAP_QA_JUDGES
    monkeypatch.setattr(qamod, '_POOL_OVERRIDE', ','.join(qamod.BAI_JUDGES))
    assert qamod.active_judges() == qamod.BAI_JUDGES


def test_bai_producer_may_not_judge_its_own_pair(monkeypatch):
    monkeypatch.setattr(qagate, 'independence', lambda: 'model')
    rec = {'judge': 'oci:b-ai/deepseek-v4.1-flash'}
    # Same model on any endpoint disqualifies; a different relayed model does not.
    assert qagate.disqualified(rec, 'oci:b-ai/deepseek-v4.1-flash')
    assert qagate.disqualified(rec, 'a6:deepseek-v4.1-flash')
    assert qagate.disqualified(rec, 'oci:b-ai/qwen3.8-flash') is None
    assert qagate.disqualified({'judge': 'oci:b-ai/glm-5.3-flash'},
                               'oci:b-ai/deepseek-v4.1-flash') is None


if __name__ == '__main__':
    raise SystemExit(pytest.main([__file__, '-q']))
