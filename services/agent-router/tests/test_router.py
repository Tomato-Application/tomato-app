import unittest
from unittest.mock import Mock

from botocore.exceptions import ClientError

from router.server import (
    MODEL_ALIAS,
    PRIMARY_MODEL_ID,
    BedrockRouter,
    extract_text,
    openai_response,
    parse_chat_request,
)


class RouterRequestTests(unittest.TestCase):
    def test_parses_system_and_user_messages(self):
        system, messages, max_tokens = parse_chat_request({
            "model": MODEL_ALIAS,
            "messages": [
                {"role": "system", "content": "Be concise."},
                {"role": "user", "content": "Check pod health."},
            ],
        })
        self.assertEqual(system, [{"text": "Be concise."}])
        self.assertEqual(messages[0]["role"], "user")
        self.assertEqual(messages[0]["content"], [{"text": "Check pod health."}])
        self.assertEqual(max_tokens, 1024)

    def test_rejects_unapproved_model_alias(self):
        with self.assertRaises(ValueError):
            parse_chat_request({
                "model": PRIMARY_MODEL_ID,
                "messages": [{"role": "user", "content": "hello"}],
            })

    def test_rejects_streaming(self):
        with self.assertRaises(ValueError):
            parse_chat_request({
                "model": MODEL_ALIAS,
                "stream": True,
                "messages": [{"role": "user", "content": "hello"}],
            })

    def test_requires_user_message(self):
        with self.assertRaises(ValueError):
            parse_chat_request({
                "model": MODEL_ALIAS,
                "messages": [{"role": "system", "content": "system only"}],
            })

    def test_caps_output_tokens(self):
        with self.assertRaises(ValueError):
            parse_chat_request({
                "model": MODEL_ALIAS,
                "max_tokens": 4097,
                "messages": [{"role": "user", "content": "hello"}],
            })


class BedrockRouterTests(unittest.TestCase):
    def test_invokes_approved_haiku_inference_profile(self):
        client = Mock()
        client.converse.return_value = {
            "output": {"message": {"content": [{"text": "model answer"}]}},
            "usage": {"inputTokens": 10, "outputTokens": 4},
            "stopReason": "end_turn",
        }
        router = BedrockRouter(client)
        response = router.complete(
            [],
            [{"role": "user", "content": [{"text": "hello"}]}],
            100,
            "test-request",
        )
        self.assertEqual(
            client.converse.call_args.kwargs["modelId"],
            "us.anthropic.claude-haiku-4-5-20251001-v1:0",
        )
        self.assertEqual(response["choices"][0]["message"]["content"], "model answer")
        client.converse.assert_called_once()

    def test_does_not_retry_or_fallback_for_throttling(self):
        client = Mock()
        client.converse.side_effect = ClientError(
            {"Error": {"Code": "ThrottlingException", "Message": "throttled"}},
            "Converse",
        )
        router = BedrockRouter(client)
        with self.assertRaises(ClientError):
            router.complete(
                [],
                [{"role": "user", "content": [{"text": "hello"}]}],
                100,
                "test-request",
            )
        client.converse.assert_called_once()

    def test_does_not_fallback_for_access_denied(self):
        client = Mock()
        client.converse.side_effect = ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "denied"}},
            "Converse",
        )
        router = BedrockRouter(client)
        with self.assertRaises(ClientError):
            router.complete(
                [],
                [{"role": "user", "content": [{"text": "hello"}]}],
                100,
                "test-request",
            )
        client.converse.assert_called_once()

    def test_extract_text_rejects_empty_response(self):
        with self.assertRaises(RuntimeError):
            extract_text({"output": {"message": {"content": []}}})

    def test_openai_response_usage(self):
        response = openai_response(
            request_id="req",
            content="ok",
            usage={"inputTokens": 5, "outputTokens": 2},
            finish_reason="stop",
        )
        self.assertEqual(response["usage"]["total_tokens"], 7)
        self.assertEqual(response["model"], MODEL_ALIAS)


if __name__ == "__main__":
    unittest.main()
