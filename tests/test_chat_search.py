from types import SimpleNamespace as NS
import pytest

import chat_search
import ui_chat


def test_search_only_on_official_endpoint():
    for url in ('https://api.deepseek.com.invalid', 'http://api.deepseek.com', 'https://example.org'):
        with pytest.raises(ValueError):
            chat_search.search_options(url)
    assert chat_search.search_options('https://api.deepseek.com/v1/') == {
        'model': 'deepseek-flash', 'tools': [{'type': 'deepseek_web_search'}]}


def test_streamed_search_and_follow_up(monkeypatch):
    state = dict(llm_web_search=True, llm_chat_messages=[], summaries=[], ui_language='zh')
    monkeypatch.setattr(ui_chat, 'st', NS(session_state=state))
    monkeypatch.setattr(ui_chat, 'english', lambda: False)
    monkeypatch.setattr(ui_chat, 'model_settings', lambda: ('mock', 'normal', 'https://api.deepseek.com'))
    calls = [{'index': 0, 'calls': [{'type': 'deepseek_web_search', 'status': 'completed', 'signature': 'opaque'}]}]
    def citation(url):
        return {'type': 'url_citation', 'url_citation': {'url': url}}
    citations = [citation('https://example.org/a'), citation('javascript:alert(1)'), citation('https://example.org/a')]
    requests = []
    def create(**kw):
        requests.append(kw)
        yield NS(choices=[NS(delta=NS(content='回答'))])
        yield NS(choices=[NS(delta=NS(server_tool_calls=calls,annotations=citations),finish_reason='stop')])
    monkeypatch.setattr(ui_chat, 'OpenAI', lambda **kwargs: NS(chat=NS(completions=NS(create=create))))
    answer = list(ui_chat.stream_general_llm('联网查一下'))
    assert requests[0]['model'] == 'deepseek-flash'
    assert requests[0]['tools'] == [{'type': 'deepseek_web_search'}]
    assert answer[0] == ('content', '回答') and answer[1][0] == 'web'
    result = answer[1][1]
    assert result['searched'] and result['citations'] == [('https://example.org/a', 'example.org')]
    assert 'example.org' in chat_search.search_caption(result, True)
    state['llm_chat_messages'] = [dict(role='user', content='联网查一下'), dict(role='assistant',content='回答',web=result)]
    list(ui_chat.stream_general_llm('继续'))
    assert requests[-1]['messages'][-2]['server_tool_calls'] == calls
    state['llm_web_search'] = False
    list(ui_chat.stream_general_llm('不联网'))
    assert requests[-1]['model'] == 'normal' and 'tools' not in requests[-1]
    assert 'server_tool_calls' not in requests[-1]['messages'][-2]
    assert '未使用' in chat_search.search_caption(chat_search.search_result(NS()), False)
