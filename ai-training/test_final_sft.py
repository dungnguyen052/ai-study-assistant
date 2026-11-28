import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import final_sft as final

CONFIG = Path(final.__file__).with_name('model-config.json')


class OneShotTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.scratch = Path(temporary.name)
        self.run = self.scratch / final.RUN_ID

    def test_fixed_schedule_starts_clean_and_aligns_validation(self):
        plan = final.final_plan(CONFIG, 1536)
        self.assertEqual((plan['lora_rank'], plan['lora_alpha'], plan['learning_rate']), (8, 16, 2e-5))
        self.assertEqual((plan['epochs'], plan['max_steps'], plan['eval_steps'], plan['save_steps']), (2, 384, 96, 96))
        self.assertEqual((plan['base_initialization'], plan['quant_type'], plan['scheduler']), ('clean', 'nf4', 'cosine'))
        self.assertEqual(final.final_plan(CONFIG, 1544)['eval_steps'], 193)

    def test_started_run_cannot_restart_before_first_complete_checkpoint(self):
        marker = final.guard_launch('NEW_RUN', self.run)
        final.json_file(marker, {'fixture': 'durable marker'})
        with self.assertRaisesRegex(ValueError, 'Chỉ dùng RESUME'):
            final.guard_launch('NEW_RUN', self.run)
        with self.assertRaisesRegex(ValueError, 'Không thể khôi phục'):
            final.guard_launch('RESUME', self.run)
        (self.run / 'checkpoints').mkdir()
        self.assertEqual(final.guard_launch('RESUME', self.run), marker)

    def test_initialized_destination_retry_checks_version_write_before_return(self):
        store = Mock()
        store.remote.head.return_value = 2
        with patch.object(final.KaggleRunStore, 'from_secret', return_value=store):
            self.assertIs(final.prepare_final_destination(final.CHECKPOINT_DATASET, 'NEW_RUN', self.run, self.scratch), store)
        store.prepare.assert_called_once_with(self.run, mode='NEW_RUN')
        self.assertEqual(store.commit.call_args.args[1], {'version': 1, 'run_id': final.RUN_ID, 'state': 'initialized'})

    def test_terminal_resume_promotes_adapter_without_loading_trainer(self):
        plan = final.final_plan(CONFIG, 1600)
        identity = {'training': plan}
        final.json_file(self.run / 'reports' / final.START, identity)
        (self.run / 'checkpoints').mkdir()
        state = {'global_step': 300, 'max_steps': 400, 'eval_steps': 100, 'save_steps': 100,
                 'log_history': [{'step': i, 'eval_loss': loss} for i, loss in ((100, 0.6), (200, 0.5999), (300, 0.601))]}
        store = Mock()
        with (patch.dict(sys.modules, {'transformers': SimpleNamespace(TrainerCallback=object, set_seed=Mock())}),
              patch.object(final, 'restore_checkpoint', return_value=self.scratch / 'checkpoint-300'),
              patch.object(final, 'checked_checkpoint_step', return_value=state),
              patch.object(final, 'promote_best_candidate', return_value={'step': 200, 'loss': 0.5999}) as promote,
              patch.object(final, 'training_model', side_effect=AssertionError('unexpected training model'))):
            final.fit_final('RESUME', self.run, self.scratch, None, {}, ([], []), identity, None, store)
        self.assertEqual(promote.call_args.args[-1], 300)
        self.assertTrue((self.run / 'reports' / final.TRAINING_REPORT).is_file())
        store.publish.assert_called_once_with(self.run)

    def test_new_run_writes_launch_record_before_train_and_uses_clean_base(self):
        plan = final.final_plan(CONFIG, 32)
        identity = {'training': plan}
        epochs = plan['max_steps']

        @dataclass
        class State:
            global_step: int
            max_steps: int
            eval_steps: int
            save_steps: int
            log_history: list

        interval = plan['eval_steps']
        trainer = Mock(state=State(epochs, epochs, interval, interval,
                                   [{'step': step, 'eval_loss': 1 / step} for step in range(interval, epochs + 1, interval)]))
        store = Mock()

        def construct(*args):
            on_checkpoint = args[-1]

            def train(*, resume_from_checkpoint):
                self.assertIsNone(resume_from_checkpoint)
                self.assertEqual(store.publish.call_count, 1)
                self.assertTrue((self.run / 'reports' / final.START).is_file())
                control = SimpleNamespace(should_save=False)
                trainer.accelerator.optimizer_step_was_skipped = False
                callback = trainer.add_callback.call_args.args[0]
                self.assertTrue(callback.on_step_end(None, SimpleNamespace(global_step=1), control).should_save)
                on_checkpoint(self.scratch / f'checkpoint-{epochs}', 0.25)
                return SimpleNamespace(global_step=epochs, training_loss=0.6)

            trainer.train.side_effect = train
            return trainer, {}

        with (patch.dict(sys.modules, {'transformers': SimpleNamespace(TrainerCallback=object, set_seed=Mock())}),
              patch.object(final, 'training_model') as model, patch.object(final, 'construct_trainer', side_effect=construct),
              patch.object(final, 'publish_checkpoint'), patch.object(final, 'verify_checkpoint', return_value={'step': epochs}),
              patch.object(final, 'publish_best_candidate'),
              patch.object(final, 'promote_best_candidate', return_value={'step': epochs, 'loss': 0.25})):
            final.fit_final('NEW_RUN', self.run, self.scratch, None, {}, ([], []), identity, None, store)
        model.assert_called_once_with(None, {}, plan)
        self.assertEqual(store.publish.call_count, 3)

    def test_tokenizer_and_historical_special_token_mismatch_blocks(self):
        tokenizer = SimpleNamespace(pad_token_id=2, eos_token_id=7, chat_template='pinned-template')
        config = {'model_type': 'qwen3', 'max_position_embeddings': 40960}
        generation = {'eos_token_id': [7, 2]}
        audit = {'chat_template_sha256': final.digest_bytes(b'pinned-template'),
                 'special_tokens': {'eos_token_id': [7, 2], 'pad_token_id': 2}}
        self.assertEqual(final.verify_model_inputs(tokenizer, config, generation, audit)['pad_token_id'], 2)
        with self.assertRaisesRegex(ValueError, 'EOS'):
            final.verify_model_inputs(tokenizer, config, {'eos_token_id': [12]}, audit)
        with self.assertRaisesRegex(ValueError, 'chat template'):
            final.verify_model_inputs(tokenizer, config, generation, {**audit, 'chat_template_sha256': '0' * 64})


if __name__ == '__main__':
    unittest.main()
