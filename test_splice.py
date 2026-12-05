import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from splice import splice


class SeamTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.rate = 16000
        t = np.arange(self.rate * 3) / self.rate
        self.low = 0.2 * np.sin(2*np.pi*100*t)
        self.high = 0.2 * np.sin(2*np.pi*500*t)
        self.take = dict(originalDry=root/'old.wav', candidateDry=root/'new.wav', offsetSeconds=0)
        self.cfg = dict(storage=root, repairTakes={'test': self.take})

    def run_take(self, old, new):
        sf.write(self.take['originalDry'], old, self.rate, subtype='FLOAT')
        sf.write(self.take['candidateDry'], new, self.rate, subtype='FLOAT')
        return splice(self.cfg, 'test', 1, 2)

    def test_unresolved_sustain(self):
        self.assertEqual(self.run_take(self.low, self.high)['state'], 'needs_review')

    def test_matching_low_note(self):
        result = self.run_take(self.low, self.low)
        self.assertEqual(result['boundaries'], ['matching_waveform']*2)

    def test_held_note_extended_to_rest(self):
        self.low[:14500] = self.high[:14500] = 0
        self.low[36400:] = self.high[36400:] = 0
        result = self.run_take(self.low, self.high)
        self.assertGreater(result['replaced'][1], 36400/self.rate)
        data, _ = sf.read(result['dry'])
        np.testing.assert_allclose(data[32000:36400], self.high[32000:36400], atol=4e-8)
