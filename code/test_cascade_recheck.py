import unittest
from collections import Counter
import sys
from recheck_cascade_unassessed import rendered_rule_payloads


class PayloadTests(unittest.TestCase):
    def test_case_variants_without_else(self):
        for rule in ['IF ready THEN act', 'If ready then act', 'if ready THEN act']:
            result = rendered_rule_payloads(rule)
            self.assertEqual(result['condition'], 'ready')
            self.assertEqual(result['action'], 'act')
            self.assertEqual(result['else_action'], '')

    def test_else(self):
        for rule in ['IF ready THEN act ELSE wait', 'If ready then act else wait']:
            self.assertEqual(rendered_rule_payloads(rule)['else_action'], 'wait')
            self.assertEqual(rendered_rule_payloads(rule)['action'], 'act')

    def test_nonconditional(self):
        self.assertEqual(rendered_rule_payloads('You must act')['action'], 'You must act')

    def test_frozen_sample_regression(self):
        from recheck_cascade_unassessed import SNAPSHOT
        from build_cascade_manual_review import read, LLM
        sys.path.insert(0, str(SNAPSHOT))
        import deterministic_rule_risk as module
        counts = Counter()
        fixed = []
        for row in read(LLM)[1]:
            rule = row['judged_text']
            try:
                old = module._rendered_rule_payloads(rule)
            except IndexError:
                fixed.append(row['rule_id'])
                self.assertTrue(rendered_rule_payloads(rule)['action'])
                continue
            self.assertEqual(old, rendered_rule_payloads(rule))
            counts['unchanged'] += 1
        self.assertEqual(len(fixed), 4)
        self.assertEqual(counts['unchanged'], 1805)
        print('1805 unchanged payloads; 4 latent/original IndexErrors fixed:', fixed)


if __name__ == '__main__':
    unittest.main()
