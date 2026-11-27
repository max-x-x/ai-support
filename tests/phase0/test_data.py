"""Integrity checks for provided snapshots and the curated evaluation split."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class DataIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((ROOT/'data/manifest.json').read_text())
        cls.dev = json.loads((ROOT/'data/evaluation/development.json').read_text())
        cls.holdout = json.loads((ROOT/'data/evaluation/holdout.json').read_text())

    def test_frozen_bytes_match_manifest(self):
        self.assertEqual(len(self.manifest['files']),11)
        for entry in self.manifest['files']:
            path=ROOT/entry['path']
            self.assertEqual(path.stat().st_size,entry['bytes'],path.name)
            with path.open('rb') as stream:
                self.assertEqual(hashlib.file_digest(stream,'sha256').hexdigest(),entry['sha256'],path.name)

    def test_no_case_or_product_family_leaks_between_splits(self):
        self.assertFalse({c['id'] for c in self.dev}&{c['id'] for c in self.holdout})
        self.assertFalse({c['family'] for c in self.dev}&{c['family'] for c in self.holdout})
        cases=self.dev+self.holdout
        self.assertEqual(len(cases),43)
        self.assertEqual(len({c['id'] for c in cases}),43)
        self.assertEqual(len({c['category'] for c in cases}),9)
        self.assertEqual((len(self.dev),len(self.holdout)),(28,15))

    def test_cases_trace_to_unique_provided_records(self):
        mapping=json.loads((ROOT/'data/private/case-provenance.json').read_text())
        records=json.loads((ROOT/'data/raw/2026-11-26/chat-records.json').read_text())
        self.assertEqual(len(records),495)
        self.assertEqual(len({r['id'] for r in records}),495)
        self.assertEqual(len(mapping),43)
        self.assertEqual(len({m['source_record_id'] for m in mapping}),43)
        self.assertTrue({m['source_record_id'] for m in mapping}<={r['id'] for r in records})

    def test_rubrics_and_evidence_are_explicit(self):
        for c in self.dev+self.holdout:
            self.assertTrue(c['must'])
            self.assertTrue(c['must_not'])
            self.assertEqual(c['grounding']['type'],'behavioral_rubric')
            self.assertEqual(c['grounding']['catalog_snapshot_sha256'],self.manifest['files'][0]['sha256'])
            self.assertNotIn('@',c['input'])
            evidence=c['grounding']['catalog_evidence']
            if evidence:
                self.assertGreaterEqual(evidence['count'],len(evidence['examples']))
                self.assertTrue(all(e['offer_id'] for e in evidence['examples']))


if __name__=='__main__':unittest.main()
