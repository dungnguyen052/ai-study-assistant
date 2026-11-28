import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from specialized_tutor_run import (
    LEGACY_INPUT_ARCHIVE,
    LEGACY_INPUT_CODE,
    LEGACY_INPUT_MANIFEST,
    MAX_QUALITY_CHECKS,
    MAX_UPDATES,
    RUN_PREFIX,
    final_acceptance,
    quality_state,
    require_scope,
    resume_identity,
    training_plan,
    validate_report,
)

SUITE = 'a' * 64


def validation(step, *, gain=0.2, qualified=True, stage='validation', loss=1.0):
    return {'step': step, 'validation_loss': loss,
            'validation': {'stage': stage, 'suite_sha256': SUITE, 'qualified': qualified,
                           'comparisons': {'C_vs_B': {'tutoring': {'delta': gain},
                                                       'retention': {'delta': 0.0},
                                                       'instruction': {'delta': 0.0}}}}}


class SpecializedRunTest(unittest.TestCase):
    def setUp(self):
        self.plan = {**training_plan(RUN_PREFIX + 'fixture', 64), 'validation_sha256': SUITE}
        self.interval = self.plan['eval_steps']

    def test_schedule_caps_cost_and_uses_quality_without_loss_based_promotion(self):
        for size in (25, 64, 100, 1000):
            plan = training_plan(RUN_PREFIX + 'fixture', size)
            self.assertLessEqual(plan['max_steps'], min(MAX_UPDATES, (size // 8) * 2))
            self.assertLessEqual(plan['max_steps'] // plan['eval_steps'], MAX_QUALITY_CHECKS)
            self.assertEqual(plan['eval_steps'], plan['save_steps'])
            self.assertEqual(plan['max_steps'] % plan['eval_steps'], 0)
            self.assertNotEqual(plan['evaluation'], 'epoch-validation-best')
        entries = [validation(i * self.interval, loss=1 / i) for i in (1, 2, 3)]
        self.assertEqual(quality_state(entries, self.plan), (self.interval, True))
        entries[-1] = validation(3 * self.interval, gain=0.3)
        self.assertEqual(quality_state(entries, self.plan), (3 * self.interval, False))

    def test_no_candidate_and_holdout_never_pick_checkpoint(self):
        steps = [self.interval * index for index in (1, 2, 3)]
        failed = [validation(step, qualified=False) for step in steps]
        self.assertEqual(quality_state(failed, self.plan), (None, True))
        with self.assertRaisesRegex(ValueError, 'dừng sớm'):
            quality_state(failed + [validation(4 * self.interval)], self.plan)
        with self.assertRaisesRegex(ValueError, 'suite validation'):
            quality_state([validation(self.interval, stage='holdout')], self.plan)

    def test_resume_requires_matching_selection_and_step(self):
        identity = {'training': self.plan}
        step = 3 * self.interval
        progress = {'identity': identity, 'global_step': step, 'quality_history': [
            validation(index * self.interval) for index in range(1, 4)
        ], 'selected_checkpoint': self.interval, 'early_stopped': True, 'status': 'completed'}
        validate_report(progress, identity, step)
        with self.assertRaisesRegex(ValueError, 'chọn checkpoint'):
            validate_report({**progress, 'selected_checkpoint': step}, identity, step)
        with self.assertRaisesRegex(ValueError, 'bước checkpoint'):
            validate_report(progress, identity, step + 1)

    def test_resume_keeps_verified_legacy_zip_checkpoint_identity(self):
        old_sources = {**LEGACY_INPUT_CODE, 'train_sft.py': '3' * 64}
        current_sources = {'specialized_tutor_run.py': '1' * 64, 'specialized_dataset.py': '2' * 64,
                           'specialized_input.py': '4' * 64, 'train_sft.py': '3' * 64}
        current = {'dataset_fingerprint': LEGACY_INPUT_MANIFEST, 'training': self.plan,
                   'environment': {'source_sha256': current_sources, 'gpu': 'Tesla T4'}}
        old = {**current, 'dataset_fingerprint': LEGACY_INPUT_ARCHIVE,
               'environment': {**current['environment'], 'source_sha256': old_sources}}
        self.assertIs(resume_identity(old, current), old)
        self.assertIs(resume_identity(current, current), current)
        with self.assertRaisesRegex(ValueError, 'RESUME'):
            resume_identity({**old, 'training': {**self.plan, 'eval_steps': 1}}, current)
        with self.assertRaisesRegex(ValueError, 'RESUME'):
            resume_identity(old, {**current, 'dataset_fingerprint': 'f' * 64})
        with self.assertRaisesRegex(ValueError, 'RESUME'):
            resume_identity(old, {**current, 'environment': {
                **current['environment'], 'source_sha256': {**current_sources, 'train_sft.py': 'f' * 64}
            }})

    def test_new_run_cannot_target_historical_checkpoint_store(self):
        require_scope(RUN_PREFIX + 'fixture', 'owner/ai-study-tutor-specialized-fixture')
        with self.assertRaisesRegex(ValueError, 'Private Dataset'):
            require_scope(RUN_PREFIX + 'fixture', 'owner/ai-study-assistant-final-checkpoint')
        with self.assertRaisesRegex(ValueError, 'RUN_ID'):
            require_scope('kaggle-v2-final', 'owner/ai-study-tutor-specialized-fixture')

    def test_no_candidate_preserves_verdict_and_does_not_consult_holdout(self):
        store = Mock()
        with tempfile.TemporaryDirectory() as directory, patch('specialized_tutor_run.base_arms') as base:
            run = Path(directory)
            args = (run, run, {'dataset_fingerprint': SUITE}, {'selected_checkpoint': None}, None, None, None, None, store)
            verdict = final_acceptance(*args)
            self.assertEqual(verdict['status'], 'EXPERIMENT_NOT_MET')
            self.assertIs(verdict['holdout_evaluated'], False)
            self.assertEqual(final_acceptance(*args), verdict)
            base.assert_not_called()
            store.publish.assert_called_once_with(run)
