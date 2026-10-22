# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and all contributors
# SPDX-License-Identifier: AGPL-3.0-only

"""提示词 few-shot：P1/P2/P3 各 3 个示例，并注入到 user 消息。"""

from app.modules.reasonableness import prompts


def test_each_prompt_block_has_three_examples():
    for block in (prompts.P1_EXAMPLES, prompts.P2_EXAMPLES, prompts.P3_EXAMPLES):
        assert block.count("【示例") == 3
        assert block.count("输出") == 3


def test_user_messages_embed_examples():
    assert prompts.P1_EXAMPLES in prompts.integrate_user("既往", "本次")
    assert prompts.P2_EXAMPLES in prompts.terms_user("事实集")
    assert prompts.P3_EXAMPLES in prompts.rerank_user('{"limit": 1}')


def test_examples_are_json_parseable():
    import json

    for block in (prompts.P1_EXAMPLES, prompts.P2_EXAMPLES, prompts.P3_EXAMPLES):
        examples = block.split("【示例")[1:]
        assert len(examples) == 3
        for example in examples:
            payload = example.split("输出：", 1)[1].strip()
            assert isinstance(json.loads(payload), dict)
