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

    def test_same_input_reuses_the_verified_candidate_and_preserves_original(self):
        from worker import digest
        first=self.run_take(self.low,self.low)
        h=digest(self.take['originalDry'])
        self.assertEqual(first,splice(self.cfg,"test",1,2))
        self.assertEqual(digest(self.take['originalDry']),h)
        Path(first["dry"]).write_bytes(b'bad')
        with self.assertRaises(ValueError):splice(self.cfg,'test',1,2)

    def test_unsorted_or_overlapping_repairs_never_return_partial_audio(self):
        from splice import repair
        self.run_take(self.low,self.low)
        self.cfg["repairSheets"]={"two":{"patches":[dict(take="test",start=.1,end=1.1),
                                                       dict(take="test",start=1.13,end=2.0)]}}
        rec=repair(self.cfg,"two",sheet=True)
        self.assertEqual(rec["state"],"needs_review")
        self.assertEqual(rec["outputs"],{})
        self.assertEqual(rec["patches"][0]["state"],"not_applied")
        self.assertFalse(list(Path(rec["receipt"]).parent.glob("*.wav")))

    def test_preserving_approved_entry_is_optional_and_exit_must_still_be_safe(self):
        from splice import repair
        self.run_take(self.low,self.high)
        self.cfg["repairSheets"]={"one":{"patches":[dict(take="test",start=1,end=2,retainEntrance=True)]}}
        rec=repair(self.cfg,"one",sheet=True)
        self.assertEqual(rec["state"],"needs_review")
        self.high[34000:]=self.low[34000:]
        self.assertEqual(self.run_take(self.low,self.high)["state"],"needs_review")
        ready=repair(self.cfg,"one",sheet=True)
        self.assertEqual(ready["state"],"rendered")
        data,_=sf.read(ready["dry"],dtype='float32')
        np.testing.assert_equal(data[:16000],self.low[:16000].astype('float32'))
        self.assertEqual(ready["patches"][0]["retainedPriorEntry"],1)

    def test_nonfinite_invalid_offset_and_clipping_are_rejected(self):
        self.run_take(self.low,self.high)
        for bad in (True,-1,None,"x",float('nan')):
            with self.assertRaises(ValueError):splice(self.cfg,'test',bad,2)
            self.take["offsetSeconds"]=bad
            with self.assertRaises(ValueError):splice(self.cfg,'test',1,2)
            self.take["offsetSeconds"]=0
        self.high[:16000]=self.low[:16000]
        self.high[32000:]=self.low[32000:]
        self.high[17000]=1.25
        self.assertEqual(self.run_take(self.low,self.high)["reason"],"unsafe_peak")

    def test_preserve_entry_keeps_pickup_even_when_an_earlier_rest_exists(self):
        from splice import repair
        for x in (self.high,self.low):
            x[:6000]=x[27000:]=0
        self.run_take(self.low,self.high)
        self.cfg["repairSheets"]={"one":{"patches":[dict(take="test",start=1,end=2,retainEntrance=True)]}}
        r=repair(self.cfg,"one",sheet=True)
        self.assertEqual(r["patches"][0]["retainedPriorEntry"],1)
        y,_=sf.read(r["dry"],dtype='float32')
        np.testing.assert_equal(y[:16000],self.low[:16000].astype("float32"))

    def test_no_silent_precision_loss(self):
        self.run_take(self.low,self.low)
        for fmt in ["DOUBLE","PCM_32"]:
            sf.write(self.take["originalDry"],self.low,self.rate,subtype=fmt)
            with self.assertRaisesRegex(ValueError,"lossless"):
                splice(self.cfg,"test",1,2)

    def test_cache_hits_check_input_again_under_lock(self):
        from unittest.mock import patch
        self.run_take(self.low,self.low)
        class SwapInput:
            def __enter__(inner):
                sf.write(self.take["candidateDry"],self.high,self.rate,subtype='FLOAT')
            def __exit__(inner,*args):
                return False
        with patch("splice.FileLock",return_value=SwapInput()):
            with self.assertRaisesRegex(ValueError,"Inputs changed"):
                splice(self.cfg,"test",1,2)
