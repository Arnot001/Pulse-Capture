"""Tests use invented pixels only; the private footage stays outside Git."""
import unittest
import numpy as np

from tools.meme_studio.costume_spike import render

class CostumeSpikeTests(unittest.TestCase):
    def setUp(self):
        self.rgb = np.full((130,130,3), 38, np.uint8)
        self.key = dict(garment=[[20,90],[240,90],[240,240],[20,240]],
                        neck=[130,110,.16],
                        protect=[[[115,90],[145,90],[145,126],[115,126]]])

    def test_replaces_garment_only(self):
        out, alpha = render(self.rgb,self.key)
        self.assertEqual(out.shape,self.rgb.shape)
        np.testing.assert_array_equal(out[alpha==0],self.rgb[alpha==0])
        np.testing.assert_array_equal(out[55:62,59:70],self.rgb[55:62,59:70])
        self.assertTrue(np.all(np.any(out[alpha==1]!=self.rgb[alpha==1],axis=1)))

    def test_costume_moves_with_traced_geometry(self):
        out, _ = render(self.rgb,self.key)
        next_key = dict(self.key, neck=[145,124,-.1])
        moved, _ = render(self.rgb,next_key)
        self.assertGreater(np.count_nonzero(np.any(out!=moved,axis=2)), 1000)

    def test_no_empty_garment_outline(self):
        with self.assertRaises(ValueError):
            render(self.rgb,dict(self.key,garment=[]))

if __name__=='__main__':
    unittest.main()
