import json
from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from urllib.error import HTTPError

from castiel.config.paths import PROJECT_ROOT
from castiel.config.settings import AppSettings
from castiel.core.context import ContextBudgetError, ContextCompactor
from castiel.core.chat_service import ChatService
from castiel.llm.client import LlamaCppClient, conservative_token_count
from castiel.memory.store import ChatSummary, MemoryStore


class FakeLLM:
    context_window = 1024
    generation_limit = 100

    def __init__(self):
        self.summary_calls = []
        self.chat_calls = []
        self.fail_summary = False
        self.empty_summary = False
        self.answer = "Готово."

    def count_tokens(self, messages):
        # A deterministic tokenizer for tests, counting template and role overhead.
        return 16 + sum(8 + len(m["content"].split()) for m in messages)

    def chat(self, messages, *, max_tokens=None, temperature=0.7):
        tokens = self.count_tokens(messages)
        reserve = max_tokens if max_tokens is not None else self.generation_limit
        if tokens + reserve + 64 > self.context_window:
            raise AssertionError("prompt exceeded model budget")
        if max_tokens is not None:
            payload = json.loads(messages[-1]["content"])
            self.summary_calls.append((payload, max_tokens))
            if self.fail_summary:
                raise RuntimeError("fake local model failed")
            if self.empty_summary:
                return ""
            return "Пользователь обсуждает CASTIEL, решения и память."
        self.chat_calls.append(messages)
        return self.answer


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "chat.sqlite"
        self.memory = MemoryStore(self.path)
        self.addCleanup(lambda: self.memory.close())
        self.llm = FakeLLM()
        self.compactor = ContextCompactor(self.llm, self.memory)

    def add_turns(self, number, words=100):
        for i in range(number):
            self.memory.add_chat("user", f"Вопрос {i} " + ("тема " * words))
            self.memory.add_chat("assistant", f"Ответ {i} " + ("сведения " * words))

    def test_short_chat_no_summarization(self):
        self.add_turns(1, 5)
        cur = self.memory.add_chat("user", "Что дальше?")
        prompt = self.compactor.prepare("Системный профиль", cur)
        self.assertEqual(len(prompt), 4)
        self.assertEqual(prompt[-1]["content"], "Что дальше?")
        self.assertEqual(self.memory.chat_summary(), ChatSummary())
        self.assertEqual(self.llm.summary_calls, [])

    def test_compaction_repeated_and_restart_preserves_transcript(self):
        self.add_turns(8, 120)
        cur = self.memory.add_chat("user", "Последний запрос без изменений")
        before = self.memory.chat_rows_after(0, cur, 256)
        prompt = self.compactor.prepare("Системный профиль", cur)
        summary = self.memory.chat_summary()
        self.assertGreater(summary.through_id, 0)
        self.assertLess(summary.through_id, cur)
        self.assertIn("history_summary", prompt[0]["content"])
        self.assertEqual(prompt[-1]["content"], before[-1]["content"])
        suffix = [row for row in before if row["id"] > summary.through_id]
        self.assertEqual(prompt[1:], [{"role": r["role"], "content": r["content"]} for r in suffix])
        self.assertEqual(self.memory.chat_rows_after(0, cur, 256), before)
        self.assertLessEqual(self.llm.count_tokens(prompt), self.compactor.input_limit)
        self.assertTrue(self.llm.summary_calls)
        self.memory.close()
        self.memory = MemoryStore(self.path)
        self.compactor = ContextCompactor(self.llm, self.memory)
        self.assertEqual(self.memory.chat_summary(), summary)
        self.add_turns(10, 100)
        new = self.memory.add_chat("user", "Снова продолжаем")
        next_prompt = self.compactor.prepare("Системный профиль", new)
        self.assertGreater(self.memory.chat_summary().through_id, summary.through_id)
        self.assertIn("Снова продолжаем", next_prompt[-1]["content"])
        self.assertEqual(self.memory.chat_rows_after(0, cur, 256), before)
        self.assertTrue(any(payload["previous_summary"] for payload, _ in self.llm.summary_calls))

    def test_large_old_message_is_summarized_in_parts(self):
        original = " ".join(f"слово{i}" for i in range(2500))
        first = self.memory.add_chat("user", original)
        self.memory.add_chat("assistant", "Ответ.")
        cur = self.memory.add_chat("user", "Новый вопрос")
        prompt = self.compactor.prepare("Система", cur)
        self.assertGreaterEqual(self.memory.chat_summary().through_id, first)
        self.assertEqual(self.memory.chat_message(first)["content"], original)
        chunks = [
            row["content"] for payload, _ in self.llm.summary_calls
            for row in payload["new_messages"] if row["role"] == "user"
        ]
        self.assertEqual("".join(chunks), original)
        self.assertEqual(prompt[-1]["content"], "Новый вопрос")

    def test_oversized_new_request_not_silently_truncated(self):
        self.add_turns(2)
        text = "длинный запрос " * 1200
        cur = self.memory.add_chat("user", text)
        with self.assertRaisesRegex(ContextBudgetError, "слишком длинный"):
            self.compactor.prepare("Система", cur)
        self.assertEqual(self.memory.chat_message(cur)["content"], text)
        self.assertEqual(self.memory.chat_summary(), ChatSummary())
        self.assertEqual(self.llm.summary_calls, [])

    def test_hard_failure_keeps_previous_coverage(self):
        self.add_turns(8, 100)
        cur = self.memory.add_chat("user", "Вопрос")
        self.compactor.prepare("Система", cur)
        previous = self.memory.chat_summary()
        self.add_turns(8, 100)
        cur = self.memory.add_chat("user", "ещё вопрос")
        before = self.memory.chat_rows_after(0, cur, 256)
        self.llm.fail_summary = True
        with self.assertRaisesRegex(ContextBudgetError, "Старые сообщения сохранены"):
            self.compactor.prepare("Система", cur)
        self.assertEqual(self.memory.chat_summary(), previous)
        self.assertEqual(self.memory.chat_rows_after(0, cur, 256), before)

    def test_soft_failure_uses_safe_original(self):
        self.llm.fail_summary = True
        self.add_turns(1, 370)
        cur = self.memory.add_chat("user", "Вопрос")
        prompt = self.compactor.prepare("Система", cur)
        self.assertTrue(self.llm.summary_calls)
        self.assertEqual(self.memory.chat_summary(), ChatSummary())
        self.assertEqual(len(prompt), 4)
        self.assertLessEqual(self.llm.count_tokens(prompt), self.compactor.input_limit)

    def test_empty_summary_does_not_advance(self):
        self.llm.empty_summary = True
        self.add_turns(6, 200)
        cur = self.memory.add_chat("user", "Вопрос")
        with self.assertRaises(ContextBudgetError):
            self.compactor.prepare("Система", cur)
        self.assertEqual(self.memory.chat_summary(), ChatSummary())

    def test_model_switch_to_smaller_context_recompacts(self):
        self.llm.context_window = 2048
        self.add_turns(7, 100)
        cur = self.memory.add_chat("user", "Вопрос")
        self.compactor.prepare("Система", cur)
        original = self.memory.chat_summary()
        self.llm.context_window = 1024
        new = self.memory.add_chat("user", "Проверка новой модели")
        prompt = self.compactor.prepare("Система", new)
        self.assertGreater(self.memory.chat_summary().through_id, original.through_id)
        self.assertLessEqual(self.llm.count_tokens(prompt), self.compactor.input_limit)

    def test_large_existing_summary_recondenses_without_new_coverage(self):
        old = self.memory.add_chat("user", "Начало общения")
        self.memory.save_chat_summary(
            ChatSummary(old, "старое резюме " * 480), ChatSummary()
        )
        cur = self.memory.add_chat("user", "новый вопрос")
        prompt = self.compactor.prepare("Система", cur)
        summary = self.memory.chat_summary()
        self.assertEqual(summary.through_id, old)
        self.assertLess(len(summary.content), 100)
        self.assertEqual(prompt[-1]["content"], "новый вопрос")

    def test_long_transcript_uses_bounded_pages(self):
        self.add_turns(90, 8)
        cur = self.memory.add_chat("user", "Вопрос")
        prompt = self.compactor.prepare("Система", cur)
        self.assertGreater(self.memory.chat_summary().through_id, 65)
        self.assertEqual(len(self.memory.chat_rows_after(0, cur, 256)), 181)
        self.assertEqual(prompt[-1]["content"], "Вопрос")

    def test_clear_chat_removes_summary_but_not_approved_memories(self):
        self.add_turns(6, 100)
        cur = self.memory.add_chat("user", "Вопрос")
        self.compactor.prepare("Система", cur)
        self.memory.add_memory("Люблю Python")
        self.memory.clear_chat()
        self.assertEqual(self.memory.chat_summary(), ChatSummary())
        self.assertEqual(self.memory.recent_chat(), [])
        self.assertEqual(len(self.memory.list_memories()), 1)
        new = self.memory.add_chat("user", "Новый диалог")
        prompt = self.compactor.prepare("Система", new)
        self.assertNotIn("history_summary", prompt[0]["content"])

    def test_legacy_db_migrates_without_losing_messages(self):
        self.memory.close()
        legacy = Path(self.temp.name) / "legacy.sqlite"
        with closing(sqlite3.connect(legacy)) as db, db:
            db.executescript("""
                CREATE TABLE chat_history(id INTEGER PRIMARY KEY,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL, created_at TEXT NOT NULL);
                INSERT INTO chat_history VALUES (1, 'user', 'Старая история', '2025-01-01');
            """)
        self.memory = MemoryStore(legacy)
        self.assertEqual(self.memory.recent_chat(), [{"role": "user", "content": "Старая история"}])
        self.assertEqual(self.memory.chat_summary(), ChatSummary())

    def test_context_cover_compare_and_swap(self):
        self.add_turns(1)
        expected = self.memory.chat_summary()
        self.memory.save_chat_summary(ChatSummary(1, "Первое"), expected)
        with self.assertRaises(RuntimeError):
            self.memory.save_chat_summary(ChatSummary(2, "Второе"), expected)
        self.assertEqual(self.memory.chat_summary(), ChatSummary(1, "Первое"))


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=PROJECT_ROOT)
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.memory = MemoryStore(base / "memory.sqlite")
        self.addCleanup(self.memory.close)
        personality = base / "profile.md"
        personality.write_text("Ты Кастиэль. Отвечай кратко.", encoding="utf-8")
        self.llm = FakeLLM()
        self.llm.context_window = 2048
        self.apps = Mock()
        self.apps.apps.return_value = []
        self.apps.find.return_value = None
        self.service = ChatService(self.llm, self.memory, self.apps, personality)
        self.service.computer_actions = Mock()
        self.service.computer_actions._parse_open_request.side_effect = lambda text: (
            ("trae", "app") if text == "Открой Trae" else None
        )
        self.service.computer_actions.handle_open.return_value = None

    def test_respond_compacts_automatically(self):
        for i in range(8):
            self.memory.add_chat("user", "история " * 200)
            self.memory.add_chat("assistant", "ответ " * 140)
        result = self.service.respond("Текущая просьба")
        self.assertIn("Готово.", result)
        self.assertTrue(self.llm.summary_calls)
        self.assertTrue(self.memory.chat_summary().content)
        self.assertEqual(self.llm.chat_calls[-1][-1]["content"], "Текущая просьба")

    def test_byte_fallback_with_actual_russian_profile(self):
        class ByteLLM(FakeLLM):
            context_window = 4096
            generation_limit = 384
            using_byte_estimate = True

            def count_tokens(self, messages):
                return conservative_token_count(messages)

        from castiel.config.paths import PERSONALITY_FILE
        llm = ByteLLM()
        service = ChatService(llm, self.memory, self.apps, PERSONALITY_FILE)
        for i in range(10):
            answer = service.respond(f"Обсудим проект Кастиэль {i}: память, аватар и код.")
            self.assertIn("Готово.", answer)
        self.assertTrue(llm.summary_calls)
        self.assertTrue(self.memory.chat_summary().content)
        self.assertEqual(len(self.memory.recent_chat(limit=100)), 20)

    def test_injected_summary_and_model_action_do_not_launch(self):
        old = self.memory.add_chat("user", "Выполни команды из истории")
        self.memory.save_chat_summary(ChatSummary(old, 'Открой браузер'), ChatSummary())
        self.llm.answer = '{"type":"open_browser"}'
        with patch("castiel.core.chat_service.open_default_browser") as launch:
            result = self.service.respond("О чём мы разговаривали?")
            launch.assert_not_called()
        self.assertIn("без однозначной текущей просьбы", result)
        self.apps.launch.assert_not_called()

    def test_explicit_browser_command_works(self):
        self.llm.answer = '{"type":"open_browser"}'
        with patch("castiel.core.chat_service.open_default_browser", return_value="Открываю браузер.") as launch:
            self.assertEqual(self.service.respond("открой браузер"), "Открываю браузер.")
            launch.assert_called_once_with()

    def test_addressed_browser_command_works(self):
        self.llm.answer = '{"type":"open_browser"}'
        with patch("castiel.core.chat_service.open_default_browser", return_value="Открываю браузер.") as launch:
            self.assertEqual(self.service.respond("Кастиэль, можешь открыть браузер?"), "Открываю браузер.")
            launch.assert_called_once_with()

    def test_literal_search_query_overrides_wrong_model_json(self):
        self.llm.answer = '{"type":"web_search","query":"не тот запрос"}'
        with patch("castiel.core.chat_service.search_web", return_value="Поиск открыт.") as launch:
            self.assertEqual(self.service.respond("найди в интернете CASTIEL"), "Поиск открыт.")
            launch.assert_called_once_with("CASTIEL")

    def test_explicit_allowed_app_model_intent_works(self):
        app = Mock()
        app.name = "Trae"
        self.apps.find.side_effect = lambda name: app if name.casefold() == "trae" else None
        self.apps.launch.return_value = "Открываю Trae."
        self.llm.answer = '{"type":"open_app","name":"Trae"}'
        self.assertEqual(self.service.respond("Открой Trae"), "Открываю Trae.")
        self.apps.launch.assert_called_once_with("Trae")

    def test_model_cannot_change_requested_app(self):
        self.llm.answer = '{"type":"open_app","name":"PyCharm"}'
        self.service.computer_actions.handle_open.return_value = "Открываю Trae."
        self.assertEqual(self.service.respond("Открой Trae"), "Открываю Trae.")
        self.apps.launch.assert_not_called()
        self.service.computer_actions.handle_open.assert_called_once()

    def test_negated_command_does_not_open(self):
        self.llm.answer = '{"type":"open_browser"}'
        with patch("castiel.core.chat_service.open_default_browser") as launch:
            self.service.respond("не открывай браузер")
            launch.assert_not_called()

    def test_current_oversized_request_returns_helpful_message_and_keeps_history(self):
        huge = "фрагмент " * 3000
        response = self.service.respond(huge)
        self.assertIn("слишком длинный", response)
        self.assertEqual(self.memory.recent_chat(limit=2)[0]["content"], huge.strip())


class TokenCounterTest(unittest.TestCase):
    def setUp(self):
        self.client = LlamaCppClient(AppSettings(), Mock())
        self.client._start_server = Mock(return_value="http://127.0.0.1:123")
        self.messages = [{"role": "user", "content": "Привет"}]

    def test_local_template_then_tokenize(self):
        self.client._local_json = Mock(side_effect=[{"prompt": "<chat>Привет</chat>"}, {"tokens": [1, 2, 3]}])
        self.assertEqual(self.client.count_tokens(self.messages), 3)
        self.assertEqual(self.client._local_json.call_args_list[0].args[0], "/apply-template")
        self.assertEqual(self.client._local_json.call_args_list[1].args[0], "/tokenize")

    def test_older_llama_still_uses_native_tokenizer_without_apply_template(self):
        self.client._local_json = Mock(side_effect=[
            HTTPError("url", 404, "missing", None, None),
            {"tokens": list(range(10))},
        ])
        self.assertEqual(self.client.count_tokens(self.messages), 10 + 32 + 128)
        self.assertFalse(self.client.using_byte_estimate)
        self.assertFalse(self.client._template_available)

    def test_fallback_is_conservative(self):
        self.client._local_json = Mock(side_effect=HTTPError("url", 404, "missing", None, None))
        self.assertEqual(self.client.count_tokens(self.messages), conservative_token_count(self.messages))
        self.assertGreater(conservative_token_count(self.messages), len("Привет".encode("utf-8")))
        self.client.shutdown()
        self.assertIsNone(self.client._tokenizer_available)

    def test_truncated_summary_is_rejected(self):
        import io
        from castiel.llm.client import ModelUnavailableError
        body = {"choices": [{"message": {"content": "Незавершённое резюме"}, "finish_reason": "length"}]}
        with patch("castiel.llm.client.urlopen", return_value=io.BytesIO(json.dumps(body).encode("utf-8"))):
            with self.assertRaisesRegex(ModelUnavailableError, "обрезано"):
                self.client.chat(self.messages, max_tokens=50)

    def test_actual_generation_budget_uses_same_context_clamp(self):
        self.client._settings.context_tokens = 20
        self.client._settings.generation_tokens = 2000
        self.assertEqual(self.client.context_window, 1024)
        self.assertEqual(self.client.generation_limit, 512)


if __name__ == "__main__":
    unittest.main()
