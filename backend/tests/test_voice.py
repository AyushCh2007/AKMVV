import os
from math import pi, sin
from struct import pack
import wave
from decimal import Decimal
from io import BytesIO
from unittest import IsolatedAsyncioTestCase, TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import test_phase2
from app.core.business_errors import BusinessError
from app.core.health import WHISPER_MEDIUM
from app.main import app
from app.models import Customer, Draft, Product
from app.schemas.voice import VoiceConfig
from app.voice import speaches
from app.voice.lexicon import number, tokens
from app.voice.parser import parse
from app.voice.quality import usable_transcript

SALE = "Ramesh ko 2 kilo chawal aur 1 kilo chini diya, total 180 rupaye udhaar mein."
PHYSICAL_SALE = "रमेश को 2 किलो राइस और 1 किलो सुगर दिया, टोटल 180 रूपीस उधार में"
REPAYMENT = "Ramesh ne 100 rupaye cash diye."


def wav(seconds=1, amplitude=4096):
    output = BytesIO()
    with wave.open(output, "wb") as stream:
        stream.setparams((1, 2, 8_000, 0, "NONE", "not compressed"))
        samples = [round(amplitude * sin(index * 2 * pi * 320 / 8000)) for index in range(8000 * seconds)]
        stream.writeframes(pack(f"<{len(samples)}h", *samples))
    return output.getvalue()


class ParserTest(TestCase):
    def setUp(self):
        self.products = [
            Product(id=uuid4(), name=name, unit=unit, selling_price=Decimal(price))
            for name, unit, price in (("Rice", "kg", "60"), ("Sugar", "kg", "60"), ("Assam Tea", "pack", "110"))
        ]
        self.customers = [Customer(id=uuid4(), name="Ramesh")]

    def test_anchored_totals_and_joined_words(self):
        for command in (
            "रमेशको दोकिलोचावल और एककिलोचीनी उधारदिया कुलमिलाकर एकसौअस्सी रूपए",
            "Ramesh ko 2kg chawal aur 1kg cheeni udhaarmein diya, totl ek sau assi rupey",
            "रमेश को दो किलो चावल और एक किलो चीनी दिया तोर्टल 180 रूपे उधार में",
            "Sold 2 kg of rice and 1 kg of sugar to Ramesh on credit, total amount ₹१८०",
        ):
            with self.subTest(command=command):
                draft, context = parse(command, self.products, self.customers)
                self.assertEqual((draft.amount, draft.customer_id, draft.payment_method),
                                 (Decimal("180.00"), self.customers[0].id, "credit"))
                self.assertEqual([item.quantity for item in draft.items], [Decimal("2"), Decimal("1")])
                self.assertFalse(context.issues)

    def test_uncertain_name_and_malformed_compound_require_clarification(self):
        draft, context = parse("नमेश को दो किलो चावल और एक किलो चीनी उधार दिया कुल एक सो अस्टी रुपें",
                               self.products, self.customers)
        self.assertIsNone(draft.amount)
        self.assertIsNone(draft.customer_id)
        self.assertIn("amount", [issue.field for issue in context.issues])
        self.assertEqual([candidate.name for issue in context.issues for candidate in issue.candidates], ["Ramesh"])
        for total in ("कुल एक दर्जन सौ रुपये", "total 180 or 200 rupees", "total 180 rupees or 200 rupees",
                      "total 180 rupees or 200", "total one rupees twenty",
                      "total ₹180 and 200", "total 180, total 200"):
            with self.subTest(total=total):
                draft, context = parse(f"Sold 2 kg of rice on credit to Ramesh, {total}", self.products, self.customers)
                self.assertIsNone(draft.amount)
                self.assertIn("amount", [issue.field for issue in context.issues])
        draft, context = parse("Sold 2 kg of rixe in cash", self.products, self.customers)
        self.assertIsNone(draft.items[0].product_id)
        self.assertEqual([candidate.name for issue in context.issues for candidate in issue.candidates], ["Rice"])

    def test_transcript_quality(self):
        for text in ("", "!!", "ॐ"*20, "ॐ ॐ ॐ", "رامیش کو دو کلو چاول", "本日は晴天", "ab"*60,
                     "rice " * 20, "मैं ठीक हूँ " * 10, "a" * 2001):
            with self.subTest(text=text[:35]):
                self.assertFalse(usable_transcript(text))
        for text in ("3", "१११", "150.00", "3 kilo", "A", "Ramesh", "मीरा", "दो", "चावल", "श्री गणेश", SALE,
                     "Hold 2 kilograms of rice to Ramesh for Rs. 120 on credit."):
            with self.subTest(text=text):
                self.assertTrue(usable_transcript(text))

    def test_multilingual_examples(self):
        for subject in (
            SALE, PHYSICAL_SALE, "रमेश को दो किलो चावल और एक किलो चीनी उधार दिया, कुल १८० रुपये।",
            "Sold two kilograms of rice and one kilogram of sugar to Ramesh for one hundred eighty rupees on credit.",
            "रमेश को टू के. जी. राईस एंड वन केजी शुगर दिया, टॉटल वन हंड्रेड एंड एटी रुपीज़ क्रेडिट पर",
            "Ramesh ko २ kg राइस और 1 किलो sugar दिया टोटल ₹१८० क्रेडीट पर",
        ):
            with self.subTest(subject=subject):
                data, context = parse(subject, self.products, self.customers)
                self.assertEqual((data.type, data.amount, data.payment_method, data.customer_id),
                                 ("sale", Decimal("180"), "credit", self.customers[0].id))
                self.assertEqual([(item.product_id, item.quantity, item.unit) for item in data.items],
                                 [(self.products[0].id, Decimal(2), "kg"), (self.products[1].id, Decimal(1), "kg")])
                self.assertEqual(context.issues, [])
                self.assertEqual(context.price_sources, {"0": "catalog", "1": "catalog"})
                self.assertEqual([item.unit_price for item in data.items], [Decimal("60"), Decimal("60")])

    def test_cross_script_aliases_preserve_ambiguity(self):
        alias_collision = Product(id=uuid4(), name="राइस", unit="kg", selling_price=Decimal("60"))
        data, context = parse(PHYSICAL_SALE, [*self.products, alias_collision], self.customers)
        self.assertIsNone(data.items[0].product_id)
        self.assertEqual({candidate.id for candidate in context.issues[0].candidates},
                         {self.products[0].id, alias_collision.id})
        for command, issue in (
            ("2 केजी राइस ऑर 1 किलो शुगर कैश", "items"),
            ("2 किलो राइस, टोटल 120 रूपीस ऑर 180, कैश", "amount"),
            ("2 किलो राइस 120 रुपीज ऑर 180 कैश", "amount"),
            ("2 किलो राइस कैश ऑर क्रेडिट", "payment_method"),
            ("2 किलो राइस नॉट क्रेडिट", "payment_method"),
        ):
            with self.subTest(command=command):
                data, context = parse(command, self.products, self.customers)
                self.assertIn(issue, {entry.field for entry in context.issues})
                if issue == "amount":
                    self.assertIsNone(data.amount)
                if issue == "payment_method":
                    self.assertIsNone(data.payment_method)

    def test_cross_script_unit_currency_and_payment(self):
        data, _ = parse("Sold पांच सौ ग्राम्स राइस for 30 रूपीज़ यू. पी. आई.", self.products, self.customers)
        self.assertEqual((data.payment_method, data.amount), ("upi", Decimal("30")))
        self.assertEqual((data.items[0].unit, data.items[0].quantity, data.items[0].unit_price),
                         ("g", Decimal(500), Decimal("0.06")))
        data, _ = parse("रमेश ने वन हंड्रेड रूपीस कॅश दिए", self.products, self.customers)
        self.assertEqual((data.type, data.amount, data.payment_method), ("repayment", Decimal("100"), "cash"))

    def test_other_types_and_price_sources(self):
        examples = (
            ("Sold two kilograms of rice to Ramesh for 120 rupees on credit.", "sale", 120),
            ("Ramesh paid 100 rupees in cash.", "repayment", 100),
            (REPAYMENT, "repayment", 100),
            ("रमेश ने १०० रुपये नकद दिए।", "repayment", 100),
            ("Bought ten kilograms of rice for 400 rupees.", "purchase", 400),
            ("10 kilo rice 400 rupaye mein kharida.", "purchase", 400),
            ("बिजली का बिल 200 रुपये दिया।", "expense", 200),
            ("Paid 200 rupees for electricity.", "expense", 200),
            ("Electricity bill ke liye 200 rupaye diye.", "expense", 200),
            ("Add 150 rupees credit for Ramesh.", "credit", 150),
        )
        for subject, kind, total in examples:
            with self.subTest(subject=subject):
                data, context = parse(subject, self.products, self.customers)
                self.assertEqual((data.type, data.amount, context.issues), (kind, Decimal(total), []))
                if kind == "purchase":
                    self.assertEqual((data.items[0].unit_price, context.price_sources), (Decimal(40), {"0": "spoken_total"}))
        data, context = parse("Bought 2 kg rice at 40 rupees per kg and 1 kg sugar at 44 rupees per kg from Anand Traders.",
                              self.products, self.customers)
        self.assertEqual([line.unit_price for line in data.items], [Decimal(40), Decimal(44)])
        self.assertEqual(data.supplier_name, "anand traders")
        self.assertEqual(context.price_sources, {"0": "spoken", "1": "spoken"})

    def test_normalization_and_catalog_unit_conversion(self):
        self.assertEqual(number(tokens("one thousand two hundred and ten")), Decimal(1210))
        self.assertEqual(number(tokens("एक सौ अस्सी")), Decimal(180))
        self.assertEqual(number(tokens("एक सौ पैंतालिस")), Decimal(145))
        self.assertEqual(number(tokens("अठाईस")), Decimal(28))
        self.assertIsNone(number(tokens("एक सौ और")))
        self.assertIsNone(number(tokens("वन हंड्रेड -20")))
        self.assertEqual(number(tokens("ढाई")), Decimal("2.5"))
        self.assertEqual(number(tokens("१,५००.२५")), Decimal("1500.25"))
        self.assertIsNone(number(tokens("one or two")))
        data, _ = parse("Sold 500 grams of chawal in cash and 2 packets of tea.", self.products, self.customers)
        self.assertEqual([(item.unit, item.unit_price) for item in data.items], [("g", Decimal("0.06")), ("pack", Decimal(110))])

    def test_unknown_ambiguous_and_negative(self):
        data, context = parse("Sold -2 kilo mystery to Stray for 180 rupees or 200 rupees on credit.", self.products, self.customers)
        self.assertIsNone(data.items[0].quantity)
        self.assertSetEqual({issue.field for issue in context.issues}, {"customer_id", "items.0.product_id", "amount"})
        data, context = parse("Sold 2 kg rice cash or UPI.", self.products, self.customers)
        self.assertIsNone(data.payment_method)
        self.assertEqual(context.issues[0].field, "payment_method")
        data, _ = parse("Sold 2 kg rice to Ramesh cash or credit.", self.products, self.customers)
        self.assertIsNone(data.payment_method)
        self.assertEqual(data.customer_id, self.customers[0].id)
        _, context = parse("Sold 2 kg rice cash.", [*self.products, Product(id=uuid4(), name="Rice")], self.customers)
        self.assertEqual(len(context.issues[0].candidates), 2)
        data, _ = parse("Usne abhi 100 rupaye cash diye.", self.products, self.customers)
        self.assertIsNone(data.customer_id)
        with self.assertRaisesRegex(BusinessError, "Name a sale"):
            parse("Maybe later, yes?", self.products, self.customers)


class AudioTest(IsolatedAsyncioTestCase):
    def test_validation(self):
        valid = wav()
        self.assertEqual(speaches.validate_audio(valid, "audio/wav", VoiceConfig(available=True, max_seconds=30, max_bytes=1_000_000)), "wav")
        limits = VoiceConfig(available=True, max_seconds=1, max_bytes=40_000)
        for audio, mime, code in (
            (b"", "audio/wav", "empty_audio"), (b"garbage", "audio/wav", "invalid_audio"),
            (valid, "audio/mpeg", "unsupported_audio"), (wav(3), "audio/wav", "audio_too_large"),
            (wav(2), "audio/wav", "audio_too_long"), (wav(0), "audio/wav", "poor_audio"),
            (wav(amplitude=0), "audio/wav", "poor_audio"), (wav(amplitude=8), "audio/wav", "poor_audio"),
        ):
            with self.subTest(code=code), self.assertRaises(BusinessError) as caught:
                speaches.validate_audio(audio, mime, limits)
            self.assertEqual(caught.exception.code, code)

    async def test_client_transcribes_against_default_medium(self):
        audio = wav()
        async def upstream(request):
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": WHISPER_MEDIUM}]})
            self.assertEqual(request.url.path, "/v1/audio/transcriptions")
            body = await request.aread()
            self.assertIn(WHISPER_MEDIUM.encode(), body)
            self.assertIn(b'name="language"\r\n\r\nhi', body)
            self.assertIn(b'name="temperature"\r\n\r\n0', body)
            self.assertIn(b'name="vad_filter"\r\n\r\ntrue', body)
            self.assertIn(b'filename="recording.wav"', body)
            self.assertIn(audio, body)
            return httpx.Response(200, json={"text": "  रमेश ने 100 रुपये नकद दिए।  "})

        with patch.object(speaches, "client", return_value=httpx.AsyncClient(
            base_url="http://speaches", transport=httpx.MockTransport(upstream),
        )):
            self.assertEqual((await speaches.transcribe(audio, "audio/wav", "hi", speaches.limits())).text,
                             "रमेश ने 100 रुपये नकद दिए।")

    async def test_client_failure_and_auto_language(self):
        for failure, expected in [
            ("missing", "speech_unavailable"), ("timeout", "speech_timeout"), ("bad", "speech_invalid_response"),
            ("quiet", "poor_audio"), ("unreachable", "speech_unavailable"),
        ]:
            async def upstream(request):
                if request.url.path == "/v1/models":
                    if failure == "unreachable":
                        raise httpx.ConnectError("Service is not running")
                    return httpx.Response(200, json={"data": [] if failure == "missing" else [{"id": WHISPER_MEDIUM}]})
                self.assertNotIn(b'name="language"', await request.aread())
                if failure == "timeout":
                    raise httpx.ReadTimeout("transcription")
                return httpx.Response(200, json={"text": None if failure == "bad" else "..."})

            with self.subTest(failure=failure), patch.object(speaches, "client", return_value=httpx.AsyncClient(
                base_url="http://speaches", transport=httpx.MockTransport(upstream),
            )), self.assertRaises(BusinessError) as caught:
                await speaches.transcribe(wav(), "audio/wav", "auto", speaches.limits())
            self.assertEqual(caught.exception.code, expected)

    async def test_recognizer_output_hallucinations_are_retryable(self):
        for text in ("", "ॐ"*30, "رميش نے نقد رقم دی", "thank you " * 10, "ab"*100, "a"*2005):
            async def upstream(request):
                if request.url.path == "/v1/models":
                    return httpx.Response(200, json={"data": [{"id": WHISPER_MEDIUM}]})
                return httpx.Response(200, json={"text": text})

            with self.subTest(text=text[:35]), patch.object(speaches, "client", return_value=httpx.AsyncClient(
                base_url="http://speaches", transport=httpx.MockTransport(upstream),
            )), self.assertRaises(BusinessError) as caught:
                await speaches.transcribe(wav(), "audio/wav", "auto", speaches.limits())
            self.assertEqual((caught.exception.status, caught.exception.code), (422, "poor_audio"))

    def test_api_rejects_bad_upload_and_cross_origin(self):
        with TestClient(app) as browser:
            response = browser.post("/api/v1/voice/transcribe", files={"file": ("empty.wav", b"", "audio/wav")})
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (422, "empty_audio"))
            response = browser.post("/api/v1/voice/transcribe", files={"file": ("input.wav", wav(), "audio/wav")},
                                    data={"language": "hinglish"})
            self.assertEqual(response.status_code, 422)
            response = browser.post("/api/v1/voice/transcribe", files={"file": ("input.wav", wav(), "audio/wav")},
                                    headers={"Origin": "https://other.invalid"})
            self.assertEqual(response.status_code, 403)


@skipUnless(os.getenv("AKMVV_PHASE2_TESTS") == "1", "requires the dedicated PostgreSQL verification database")
class VoiceDraftTest(TestCase):
    # Reuse the write-test guard and per-test isolated database setup.
    setUp = test_phase2.PhaseTwoTest.setUp
    drop_test_database = test_phase2.PhaseTwoTest.drop_test_database
    response = test_phase2.PhaseTwoTest.response
    confirm = test_phase2.PhaseTwoTest.confirm
    counts = test_phase2.PhaseTwoTest.counts
    ledger = test_phase2.PhaseTwoTest.ledger
    product = test_phase2.PhaseTwoTest.product

    def voice(self, transcript=SALE):
        return self.response("POST", "/voice/parse", 201, {"transcript": transcript})

    def correct(self, draft, field, transcript, expected=200):
        return self.response("POST", f"/drafts/{draft['draft_id']}/correct", expected,
                             {"version": draft["version"], "field": field, "transcript": transcript})

    def test_bad_text_cannot_create_or_change_a_draft(self):
        baseline = self.counts()
        invalid = "राम राम राम राम राम"
        rejected = self.response("POST", "/voice/parse", 422, {"transcript": invalid})
        self.assertEqual(rejected["error"]["code"], "invalid_transcript")
        draft = self.voice()
        self.assertEqual(self.correct(draft, "items.0.quantity", "ॐ" * 100, 422)["error"]["code"], "invalid_transcript")
        self.assertEqual(self.response("GET", f"/drafts/{draft['draft_id']}"), draft)
        with Session(self.db) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Draft)), 1)
        applied = self.correct(draft, "items.0.quantity", "३")
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["draft"]["payload"]["items"][0]["quantity"], "3.000")
        self.assertEqual(self.counts(), baseline)

    def test_sale_repayment_replay_and_ledger(self):
        baseline = self.counts()
        draft = self.voice(PHYSICAL_SALE)
        self.assertTrue(draft["can_confirm"])
        self.assertEqual(draft["payload"]["amount"], "180.00")
        self.assertEqual(draft["calculated_total"], "180.00")
        self.assertEqual(draft["voice_context"]["price_sources"], {"0": "catalog", "1": "catalog"})
        self.assertEqual(draft["payload"]["customer_id"], test_phase2.RAMESH)
        self.assertEqual(self.counts(), baseline)
        with Session(self.db) as session:
            saved = session.get(Draft, draft["draft_id"])
            self.assertNotIn(PHYSICAL_SALE, str(saved.voice_context))
        self.confirm(draft, expected=422, confirmed="yes maybe")
        self.confirm(draft, expected=400, confirmed=False)
        self.assertEqual(self.counts(), baseline)
        key = "voice-lost-response"
        saved = self.confirm(draft, key)
        counts = self.counts()
        self.assertEqual(self.confirm(draft, key), saved)
        self.confirm(draft, expected=409)
        self.assertEqual(self.counts(), counts)
        self.assertEqual(self.product()["stock_qty"], "23.000")
        self.assertEqual(self.product(test_phase2.SUGAR)["stock_qty"], "14.000")
        self.assertEqual(self.product(test_phase2.TEA)["stock_qty"], "12.000")
        dashboard = self.response("GET", "/dashboard")
        self.assertEqual([dashboard[key] for key in ["outstanding_dues", "sales_revenue", "credit_sales", "cash_received", "cogs", "gross_profit"]],
                         ["430.00", "180.00", "180.00", "0.00", "124.00", "56.00"])
        repayment = self.voice(REPAYMENT)
        self.assertEqual(self.counts(), counts)
        self.assertEqual(self.confirm(repayment)["balance"], "80.00")
        dashboard = self.response("GET", "/dashboard")
        self.assertEqual([dashboard[key] for key in ["outstanding_dues", "cash_received", "repayments", "sales_revenue"]],
                         ["330.00", "100.00", "100.00", "180.00"])
        self.assertEqual(self.ledger()["total"], 2)
        self.assertEqual(self.ledger(test_phase2.MEERA)["balance"], "250.00")

    def test_session_correction_conflict_limits_and_manual_fallback(self):
        baseline = self.counts()
        draft = self.voice("Ramesh ko 2 kilo chawal 120 rupaye udhaar diya.")
        path = f"/drafts/{draft['draft_id']}"
        with TestClient(app) as other:
            self.assertEqual(other.get(f"/api/v1{path}").status_code, 404)
        edited = self.correct(draft, "items.0.quantity", "3 kilo")["draft"]
        self.assertEqual(edited["payload"] | {"items": None}, draft["payload"] | {"items": None})
        self.assertEqual(edited["calculated_total"], "180.00")
        self.assertFalse(edited["can_confirm"])
        self.assertIn("differs", edited["warnings"][0])
        self.confirm(draft, expected=409)
        self.confirm(edited, expected=422)
        for count in (1, 2):
            reply = self.correct(edited, "amount", "yes or no")
            self.assertFalse(reply["applied"])
            self.assertEqual(reply["draft"]["payload"], edited["payload"])
            edited = reply["draft"]
            self.assertEqual(edited["correction_counts"]["amount"], count)
        self.correct(edited, "amount", "180 rupees", 409)
        fallback = self.response("PATCH", path, data={"version": edited["version"], "amount": "180.00"})
        self.assertTrue(fallback["can_confirm"])
        self.assertEqual(self.response("POST", path + "/cancel")["status"], "cancelled")
        self.confirm(fallback, expected=409)
        self.assertEqual(self.counts(), baseline)

    def test_candidate_selection_and_missing_payment_stay_pending(self):
        with Session(self.db) as session, session.begin():
            original = session.get(Customer, test_phase2.RAMESH)
            session.add(Customer(shop_id=original.shop_id, name="Ramesh", normalized_name="ramesh"))
        draft = self.voice()
        self.assertEqual(len(draft["voice_context"]["issues"][0]["candidates"]), 2)
        self.assertFalse(draft["can_confirm"])
        self.confirm(draft, expected=409)
        ready = self.response("PATCH", f"/drafts/{draft['draft_id']}",
                              data={"version": draft["version"], "customer_id": test_phase2.RAMESH})
        self.assertTrue(ready["can_confirm"])
        unknown = self.voice("Sold two kilo rice.")
        self.assertFalse(unknown["can_confirm"])
        reply = self.correct(unknown, "payment_method", "यू पी आई")
        self.assertTrue(reply["draft"]["can_confirm"])
        with Session(self.db) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Draft)), 2)
