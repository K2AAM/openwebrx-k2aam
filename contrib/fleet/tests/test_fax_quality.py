"""Image-quality estimates and conservative matching without any receiver hardware."""
import base64
import json
import math
import random
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch
import zlib

from test_fax_archive import metadata, NOW, PNG
from fax_archive import FaxArchive
import fax_quality as q
import fleet


def chart(seed=1, noise=0, band=0):
    rng = random.Random(seed)
    w, h = 256, 192
    data = bytearray()
    for y in range(h):
        for x in range(w):
            # Thin curving lines, a grid, and distinct block-detail pattern.
            ink = x < 140 and (abs((y+int(13*math.sin(x/(12+seed))))%35-17)<2
                               or x%43<2 or (x//19+y//23*seed)%9==0)
            value = 12 if ink else 249
            value += rng.gauss(0,noise)
            if y%17<2:
                value -= band
            data.append(max(0,min(255,round(value))))
    return w,h,bytes(data)


def png(w,h,data):
    def chunk(kind, body):
        return struct.pack(">I",len(body))+kind+body+struct.pack(">I",zlib.crc32(kind+body))
    scan = b"".join(b"\0"+data[y*w:(y+1)*w] for y in range(h))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,0,0,0,0))+chunk(b"IDAT",zlib.compress(scan))+chunk(b"IEND",b"")


class Quality(unittest.TestCase):
    def test_quality_order_noise_blank_and_completion(self):
        clean=q.analyze_pixels(*chart(),"end_marker")
        noisy=q.analyze_pixels(*chart(noise=28,band=80),"end_marker")
        rng=random.Random(42)
        noise=q.analyze_pixels(256,192,bytes(rng.randrange(256) for _ in range(256*192)),"end_marker")
        blank=q.analyze_pixels(256,192,bytes([255])*(256*192),"end_marker")
        incomplete=q.analyze_pixels(*chart(),"interrupted")
        self.assertGreater(clean["score"],noisy["score"])
        self.assertGreater(noisy["score"],noise["score"])
        self.assertLessEqual(noise["score"],25)
        self.assertLessEqual(blank["score"],45)
        self.assertLessEqual(incomplete["score"],65)
        self.assertIsNone(noise["fingerprint"])
        self.assertIsNone(incomplete["fingerprint"])

    def test_grayscale_header_and_real_decoder(self):
        self.assertEqual(q.parse_pgm(b"P5\n# test\n2 2\n255\n"+bytes([10,32,0,255])),(2,2,bytes([10,32,0,255])))
        with self.assertRaises(ValueError):
            q.parse_pgm(b"P5\n2 2\n255\nmissing pixels")
        if not q.decoder_available():
            self.skipTest("ImageMagick unavailable")
        self.assertEqual(q.analyze(png(*chart()),{"format":"png","completion":"end_marker"})["state"],"scored")
        with self.assertRaises(ValueError):
            q.analyze(PNG,{"format":"png"})

    def test_match_metadata_and_spatial_gates(self):
        aa=q.analyze_pixels(*chart(),"end_marker")
        bb=q.analyze_pixels(*chart(noise=12,band=24),"end_marker")
        cc=q.analyze_pixels(*chart(seed=8),"end_marker")
        a=dict(id="a",name="one",received=NOW,station="NMF",frequency=4233100,metadata={"width":256,"height":192},quality=aa)
        b=dict(a,id="b",name="two",frequency=6338600,quality=bb)
        self.assertIsNotNone(q.likely_match(a,b))
        for other in (dict(b,station="NMG"),dict(b,station=None),dict(b,received=NOW+121),
                      dict(b,quality=cc),dict(b,name=a["name"],frequency=a["frequency"]),
                      dict(b,metadata={"width":256,"height":256}),dict(b,quality={})):
            self.assertIsNone(q.likely_match(a,other))
        self.assertIsNone(q.similarity(None,"invalid"))

class ArchiveQuality(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now=NOW
        self.store=FaxArchive(self.temp.name,Mock(),clock=lambda:self.now)
        self.first=png(*chart())
        self.second=png(*chart(noise=23,band=76))
        for i,(name,img,freq) in enumerate((("one",self.first,4233100),("two",self.second,6338600)),1):
            self.store.save(name,metadata(i,image=img,format="png",width=256,height=192,frequency_hz=freq),img)

    @unittest.skipUnless(q.decoder_available(),"ImageMagick unavailable")
    def test_backfill_restart_match_filters_and_retention(self):
        self.assertEqual(self.store.summary([],True)["quality"]["pending"],2)
        self.assertEqual(self.store.analyze_pending(allowed=lambda:False),0)
        self.assertEqual(self.store.analyze_pending(1),1)
        self.assertEqual(self.store.summary([],True)["quality"]["pending"],1)
        self.store=FaxArchive(self.temp.name,Mock(),clock=lambda:self.now)
        self.assertEqual(self.store.analyze_pending(),1)
        self.assertEqual(self.store.analyze_pending(),0)
        row=self.store.list(name="one")["captures"][0]
        self.assertNotIn("fingerprint",row["quality"])
        self.assertEqual(self.store.image(row["id"]),("png",self.first))
        result=self.store.matches(row["id"])
        self.assertEqual(len(result["candidates"]),2)
        self.assertEqual(result["recommended_id"],row["id"])
        report=self.store.heatmap(7,name="one")
        self.assertEqual(len(report["rows"]),1)
        cell=report["rows"][0]["cells"][int(NOW//7200)%12]
        self.assertEqual(cell,{"count":1,"scored":1,"median":row["quality"]["score"]})
        self.assertEqual(self.store.heatmap(7,station="unknown")["rows"],[])
        self.now+=91*86400
        self.store.prune()
        self.assertIsNone(self.store.matches(row["id"]))
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM fax_quality").fetchone()[0],0)

    def test_reception_breakdown_groups_paths_minimum_samples_and_filters(self):
        # No image decoding is required to test the aggregation itself.
        when = NOW - 86400
        for index, (site, frequency, station, antenna, score, state) in enumerate([
            *[("one", 4233100, "NMF", "C", score, "scored") for score in (82, 91, 53, 65, 90)],
            ("one", 4233100, "NMF", "C", None, "error"),
            ("one", 4233100, "NMF", "A", 95, "scored"),
            ("two", 6338600, "NMF", "C", 99, "scored"),
            ("two", 7878100, "DWD", "C", 83, "scored"),
            ("two", 6338600, None, None, None, "pending"),
        ], 100):
            self.store.save(site, metadata(index, when=when, frequency_hz=frequency,
                                           station_hint=station, antenna=antenna), PNG)
            if state != "pending":
                with self.store.connect() as db:
                    row = db.execute("SELECT id FROM capture WHERE remote_id=?", (f"{index:032x}",)).fetchone()
                    db.execute("INSERT INTO fax_quality(id,model,result) VALUES(?,?,?)",
                               (row["id"], q.MODEL, json.dumps(
                                   {"state": state, "model": q.MODEL, "score": score})))
        result = self.store.heatmap(7, station="NMF", frequency=4233100)
        self.assertEqual(result["min_scores"], 5)
        channel, = result["channels"]
        self.assertEqual((channel["count"], channel["scored"], channel["median"]), (8, 6, 86))
        self.assertEqual((channel["good"], channel["fair"], channel["poor"]), (4,1,1))
        self.assertEqual((channel["pending"], channel["unavailable"]), (1,1))
        self.assertEqual(channel["best_hour"], int(when//7200)%12*2)
        self.assertEqual(channel["best_hour_scored"], 6)
        c, a = result["receiver_paths"]
        self.assertEqual((c["antenna"],c["scored"],c["median"],c["best_hour_scored"]), ("C",5,82,5))
        self.assertEqual((a["antenna"],a["scored"],a["median"],a["best_hour"]), ("A",1,95,None))
        self.assertEqual(self.store.heatmap(7,station="DWD")["channels"][0]["frequency_hz"],7878100)
        unknown, = self.store.heatmap(7,station="unknown")["receiver_paths"]
        self.assertIsNone(unknown["antenna"])
        self.assertIsNone(unknown["median"])
        self.assertEqual(unknown["pending"],1)
        self.assertEqual(self.store.heatmap(7,name="unavailable")["channels"],[])
        self.now += 8*86400
        self.assertEqual(self.store.heatmap(7)["channels"],[])

    def test_missing_decoder_does_not_fake_scores(self):
        with patch.object(q,"decoder_available",return_value=False):
            self.assertEqual(self.store.analyze_pending(),0)
            stats=self.store.summary([],True)["quality"]
            self.assertFalse(stats["available"])
            self.assertEqual(stats["pending"],2)
            self.assertEqual(stats["scored"],0)

    @unittest.skipUnless(q.decoder_available(),"ImageMagick unavailable")
    def test_corrupt_image_failure_isolated_and_api_auth(self):
        self.store.save("one",metadata(3,when=NOW+1),PNG)
        self.assertEqual(self.store.analyze_pending(),3)
        stats=self.store.summary([],True)["quality"]
        self.assertEqual((stats["failed"],stats["scored"]),(1,2))
        h=object.__new__(fleet.Handler)
        h.who=Mock(return_value=None);h.send=Mock()
        h.path="/api/faxes/heatmap?days=7"
        with patch.object(fleet,"FAXES",self.store,create=True):
            h.do_GET();h.send.assert_not_called()
            h.who.return_value="owner"
            h.do_GET();self.assertEqual(h.send.call_args.args[0],200)
            h.path="/api/faxes/heatmap?days=99"
            h.do_GET();self.assertEqual(h.send.call_args.args[0],400)
            h.path="/api/faxes/matches/not-an-id"
            h.do_GET();self.assertEqual(h.send.call_args.args[0],404)
