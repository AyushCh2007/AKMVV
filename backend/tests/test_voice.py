import os
from datetime import datetime, timedelta
from math import pi, sin
from struct import pack
import wave
from decimal import Decimal
from io import BytesIO
from unittest import IsolatedAsyncioTestCase, TestCase, skipUnless
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

import test_phase2
from app.core.business_errors import BusinessError
from app.core.health import WHISPER_MEDIUM
from app.main import app
from app.models import Customer, Draft, Product, Shop, Transaction
from app.schemas.voice import VoiceConfig
from app.voice import speaches
from app.voice.lexicon import number, tokens
from app.voice.matching import suggestions
from app.voice.parser import parse, parse_repayment_follow_up
from app.voice.quality import usable_transcript
from app.voice.query import parse_query

SALE = "Ramesh ko 2 kilo chawal aur 1 kilo chini diya, total 180 rupaye udhaar mein."
PHYSICAL_SALE = "रमेश को 2 किलो राइस और 1 किलो सुगर दिया, टोटल 180 रूपीस उधार में"
REPAYMENT = "Ramesh ne 100 rupaye cash diye."
FOLLOW_UP = "Usne abhi 100 rupaye diye."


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

    def test_query_grammar_in_three_languages(self):
        for text, kind, name in (
            ("How much rice is left?", "stock", ["rice"]),
            ("How much sugar do I have?", "stock", ["sugar"]),
            ("Kitna chawal bacha hai?", "stock", ["chawal"]),
            ("कितनी चीनी बची है?", "stock", ["चीनी"]),
            ("कितने चीनी बची हुई हैं", "stock", ["चीनी"]),
            ("कितना चावल बचा हुआ है?", "stock", ["चावल"]),
            ("How much does Ramesh owe?", "balance", ["ramesh"]),
            ("Ramesh ka kitna udhaar baaki hai?", "balance", ["ramesh"]),
            ("रमेश का कितना उधार बाकी है?", "balance", ["रमेश"]),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_query(text), (kind, name))

    def test_queries_reject_unsupported_scope_and_cannot_be_parsed_as_sales(self):
        for transcript in (
            "How much profit did I earn?", "How much rice and sugar is left?",
            "How much rice was left yesterday?", "How much does Ramesh owe from last week?",
            "How much rice is left how much sugar do I have?", "Show 2 kg of rice in stock",
            "2 kg rice stock", "कितना 2 किलो चावल और चीनी बचा है",
            "कितनी चीनी और चावल बची हुई हैं?",
        ):
            with self.subTest(transcript=transcript):
                with self.assertRaises(BusinessError) as unsupported:
                    parse_query(transcript)
                self.assertEqual(unsupported.exception.code, "unsupported_voice_query")
                with self.assertRaises(BusinessError) as blocked:
                    parse(transcript, self.products, self.customers)
                self.assertEqual(blocked.exception.code, "voice_question_requires_query")
        with self.assertRaises(BusinessError):
            parse_query(SALE)
        self.assertEqual(parse(SALE, self.products, self.customers)[0].type, "sale")
        with self.assertRaises(BusinessError) as ambiguous:
            parse("2 kg rice in cash?", self.products, self.customers)
        self.assertEqual(ambiguous.exception.code, "voice_question_requires_query")

    def test_exact_name_and_alias_take_precedence_over_nearby_records(self):
        similar_product = Product(id=uuid4(), name="Rices", unit="kg", selling_price=Decimal("70"))
        similar_customer = Customer(id=uuid4(), name="Rames")
        draft, context = parse("Sold 2 kg of chawal to Ramesh for 120 rupees on credit.",
                               [similar_product, *self.products], [similar_customer, *self.customers])
        self.assertEqual((draft.items[0].product_id, draft.customer_id), (self.products[0].id, self.customers[0].id))
        self.assertEqual(context.issues, [])

    def test_minor_spelling_edits_across_existing_multilingual_aliases(self):
        meera = Customer(id=uuid4(), name="Meera Joshi")
        for product, customer, expected_customer in (
            ("rcie", "Rames", self.customers[0]),
            ("ricce", "Rmaesh", self.customers[0]),
            ("chwal", "Meera Josh", meera),
            ("चावळ", "नमेश", self.customers[0]),
        ):
            with self.subTest(product=product, customer=customer):
                draft, context = parse(f"Sold 2 kg of {product} to {customer} for 120 rupees on credit.",
                                       self.products, [*self.customers, meera])
                self.assertIsNone(draft.items[0].product_id)
                self.assertIsNone(draft.customer_id)
                self.assertEqual((draft.items[0].quantity, draft.amount, draft.payment_method), (Decimal(2), Decimal(120), "credit"))
                self.assertEqual({issue.field: [choice.id for choice in issue.candidates] for issue in context.issues},
                                 {"customer_id": [expected_customer.id], "items.0.product_id": [self.products[0].id]})
        draft, context = parse("Sold rcie for 120 rupees in cash.", self.products, self.customers)
        self.assertIsNone(draft.items[0].unit)
        self.assertEqual(context.issues[0].candidates[0].name, "Rice")

    def test_similar_names_rank_by_distance_then_name_and_id_with_a_cap(self):
        records = [Customer(id=UUID(int=i + 1), name=name) for i, name in enumerate(
            ("Aamesh", "Ramesh", "Ramesh", "Bamesh", "Camesh", "Damesh", "Eamesh", "Zbmesh"),
        )]
        mixed = records[::-1]
        result = suggestions([["zamesh"]], mixed, {})
        self.assertEqual([row.name for row in result], ["Aamesh", "Bamesh", "Camesh", "Damesh", "Eamesh"])
        tied = suggestions([["ramesi"]], [records[2], records[1]], {})
        self.assertEqual([row.id.int for row in tied], [2, 3])
        shorter = Product(id=uuid4(), name="Rice Bags", unit="kg", selling_price=Decimal("65"))
        farther = Product(id=uuid4(), name="Rice Bangs", unit="kg", selling_price=Decimal("60"))
        result = suggestions([["rcie", "bags"]], [farther, shorter], {})
        self.assertEqual(result, [shorter, farther])

    def test_short_meaningless_and_distant_mentions_have_no_suggestions(self):
        for name in ("r", "ric", "0000", "iiii", "qzxw", "the wrong item with way too many words"):
            with self.subTest(name=name):
                self.assertEqual(suggestions([tokens(name)], self.products, {}), [])
        draft, context = parse("Sold 2 kg of ric to zzzo for total 120 or 150 rupees on credit.", self.products, self.customers)
        self.assertIsNone(draft.amount)
        self.assertFalse(any(issue.candidates for issue in context.issues))

    def test_exact_alias_collision_does_not_include_fuzzy_options(self):
        exact = Product(id=uuid4(), name="चावल", unit="kg", selling_price=Decimal("50"))
        fuzzy = Product(id=uuid4(), name="चावळ", unit="kg", selling_price=Decimal("50"))
        draft, context = parse("Sold 2 kg of चावल in cash.", [fuzzy, exact, *self.products], self.customers)
        self.assertIsNone(draft.items[0].product_id)
        self.assertEqual([candidate.id for candidate in context.issues[0].candidates], [self.products[0].id, exact.id])

    def test_contextual_repayment_in_three_languages(self):
        for transcript, payment in (
            ("He just paid 100 rupees.", None),
            ("उसने अभी १०० रुपये दिए।", None),
            (FOLLOW_UP, None),
            ("She just repaid one hundred rupees by UPI.", "upi"),
            ("उसने अभी सौ रुपये नकद दिए।", "cash"),
            ("Usne abhi 100 rupaye cash diye.", "cash"),
        ):
            with self.subTest(transcript=transcript):
                customer_id = self.customers[0].id
                draft, context = parse_repayment_follow_up(transcript, customer_id)
                self.assertEqual((draft.type, draft.customer_id, draft.amount, draft.payment_method),
                                 ("repayment", customer_id, Decimal("100"), payment))
                self.assertEqual([issue.field for issue in context.issues], [] if payment else ["payment_method"])

    def test_contextual_repayment_rejects_names_and_unclear_intents(self):
        for transcript in ("Meera Joshi paid 100 rupees", "He paid 100 rupees to Meera", "He paid विक्रम 100 rupees",
                           "He paid 100 rupees 李", "He paid - 100 rupees", "He did not pay 100 rupees", "He paid 100 rupees?",
                           "yes or no", "He sold 2 kg of rice", "He paid 100 rupees and bought tea"):
            with self.subTest(transcript=transcript), self.assertRaisesRegex(BusinessError, "selected customer"):
                parse_repayment_follow_up(transcript, self.customers[0].id)

    def test_contextual_repayment_leaves_ambiguous_fields_unset(self):
        for transcript in ("He paid 100 or 150 rupees by cash or UPI.",
                           "He paid 100 rupees or 150 rupees.", "उसने १०० या १५० रुपये दिए।",
                           "Usne abhi 100 150 rupaye diye.", "He paid -100 rupees.", "He paid."):
            with self.subTest(transcript=transcript):
                draft, context = parse_repayment_follow_up(transcript, self.customers[0].id)
                self.assertIsNone(draft.amount)
                self.assertIsNone(draft.payment_method)
                self.assertEqual([issue.field for issue in context.issues], ["amount", "payment_method"])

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
    parallel_confirm = test_phase2.PhaseTwoTest.parallel_confirm
    reverse = test_phase2.PhaseTwoTest.reverse
    post = test_phase2.PhaseTwoTest.post
    draft = test_phase2.PhaseTwoTest.draft

    def voice(self, transcript=SALE):
        return self.response("POST", "/voice/parse", 201, {"transcript": transcript})

    def query(self, transcript, expected=200, **options):
        return self.response("POST", "/voice/query", expected, {"transcript": transcript, **options})

    def write_counts(self):
        with Session(self.db) as session:
            count = session.scalar(select(func.count()).select_from(Draft))
        return self.counts() + (count,)

    def test_queries_return_exact_alias_values_and_zero_without_writes_or_cookies(self):
        before = self.write_counts()
        rice = {"status": "answered", "kind": "stock", "entity": {"id": test_phase2.RICE, "name": "Rice"},
                "quantity": "25.000", "unit": "kg"}
        self.assertEqual(self.query("How much rice is left?"), rice)
        self.assertEqual(self.query("Kitna chawal bacha hai?"), rice)
        sugar = self.query("कितनी चीनी बची है?")
        self.assertEqual((sugar["entity"]["id"], sugar["quantity"], sugar["unit"]), (test_phase2.SUGAR, "15.000", "kg"))
        self.assertEqual(self.query("कितने चीनी बची हुई हैं"), sugar)
        self.assertEqual(self.query("How much sugar do I have?"), sugar)
        for text in ("How much does Ramesh owe?", "Ramesh ka kitna udhaar baaki hai?", "रमेश का कितना उधार बाकी है?"):
            self.assertEqual(self.query(text), {"status": "answered", "kind": "balance",
                "entity": {"id": test_phase2.RAMESH, "name": "Ramesh"}, "balance": "0.00"})
        self.assertEqual(self.write_counts(), before)
        self.assertFalse(self.client.cookies)
        with Session(self.db) as session, session.begin():
            shop = session.get(Product, test_phase2.RICE).shop_id
            session.add(Product(shop_id=shop, name="Ginger", normalized_name="ginger", category="Produce",
                                unit="g", selling_price=Decimal("1.00")))
        before = self.write_counts()
        empty = self.query("How much ginger is left?")
        self.assertEqual((empty["quantity"], empty["unit"]), ("0.000", "g"))
        self.assertEqual(self.write_counts(), before)

    def test_query_candidates_are_explicit_fuzzy_and_alias_collisions(self):
        with Session(self.db) as session, session.begin():
            rice = session.get(Product, test_phase2.RICE)
            collision = Product(id=uuid4(), shop_id=rice.shop_id, name="चावल", normalized_name="चावल",
                                category="Staples", unit="g", selling_price=Decimal("1.00"))
            session.add(collision)
            collision_id = str(collision.id)
        before = self.write_counts()
        question = "Kitna chawal bacha hai?"
        ambiguous = self.query("कितना चावल बचा है?")
        self.assertEqual(ambiguous["status"], "clarification")
        self.assertEqual({item["id"] for item in ambiguous["issue"]["candidates"]}, {test_phase2.RICE, collision_id})
        selected = self.query("कितना चावल बचा है?", candidate_id=collision_id)
        self.assertEqual((selected["entity"]["id"], selected["quantity"], selected["unit"]), (collision_id, "0.000", "g"))
        self.assertEqual(self.query(question)["entity"]["id"], test_phase2.RICE)
        for text, expected_id in (("How much rcie is left?", test_phase2.RICE),
                                  ("How much does Rmaesh owe?", test_phase2.RAMESH)):
            candidates = self.query(text)
            self.assertEqual(candidates["status"], "clarification")
            self.assertEqual([row["id"] for row in candidates["issue"]["candidates"]], [expected_id])
            self.assertEqual(self.query(text, candidate_id=expected_id)["entity"]["id"], expected_id)
        self.assertEqual(self.write_counts(), before)

    def test_unknown_archived_and_cross_shop_query_candidates_are_rejected(self):
        with Session(self.db) as session, session.begin():
            own = session.get(Customer, test_phase2.RAMESH)
            other = Shop(id=uuid4(), name="Other shop")
            session.add(other)
            session.flush()
            elsewhere = Customer(id=uuid4(), name="Rmaesh", normalized_name="rmaesh", shop_id=other.id)
            private = Product(id=uuid4(), name="Rcie", normalized_name="rcie", shop_id=other.id,
                              category="Staples", unit="kg", selling_price=Decimal("2.00"))
            session.add_all([elsewhere, private, Customer(name="Mira", normalized_name="mira",
                                                          shop_id=own.shop_id, active=False)])
            elsewhere_id, private_id = str(elsewhere.id), str(private.id)
        baseline = self.write_counts()
        for text, excluded in (("How much does Rmaesh owe?", elsewhere_id), ("How much rcie is left?", private_id)):
            offer = self.query(text)
            self.assertEqual(offer["status"], "clarification")
            self.assertNotIn(excluded, [x["id"] for x in offer["issue"]["candidates"]])
            self.assertEqual(self.query(text, 409, candidate_id=excluded)["error"]["code"], "candidate_unavailable")
        self.query("How much does Mira owe?", 404)
        self.query("How much unicorn dust is left?", 404)
        self.response("PATCH", f"/products/{test_phase2.RICE}", data={"active": False})
        self.response("PATCH", f"/customers/{test_phase2.RAMESH}", data={"active": False})
        self.query("How much rice is left?", 404)
        self.query("How much does Ramesh owe?", 404)
        self.query("How much rcie is left?", 409, candidate_id=test_phase2.RICE)
        self.query("How much does Rmaesh owe?", 409, candidate_id=test_phase2.RAMESH)
        self.assertEqual(self.write_counts(), baseline)

    def test_queries_are_read_only_and_both_routes_reject_mixed_intent(self):
        before = self.write_counts()
        seen = []

        def inspect(connection, cursor, statement, params, context, many):
            if statement.startswith("SELECT") and "FROM products" in statement and not seen:
                cursor.execute("SHOW transaction_read_only")
                seen.append(cursor.fetchone()[0])

        event.listen(self.db, "before_cursor_execute", inspect)
        try:
            self.query("How much rice is left?")
        finally:
            event.remove(self.db, "before_cursor_execute", inspect)
        self.assertEqual(seen, ["on"])
        mixed = "How much 2 kg of rice is left after I sold it?"
        self.query(mixed, 422)
        self.assertEqual(self.response("POST", "/voice/parse", 422, {"transcript": mixed})["error"]["code"],
                         "voice_question_requires_query")
        self.assertEqual(self.query(SALE, 422)["error"]["code"], "unsupported_voice_query")
        self.assertEqual(self.write_counts(), before)
        source = self.voice()
        self.confirm(source)
        before = self.write_counts()
        self.follow_up(source, "How much does Ramesh owe?", 422)
        self.assertEqual(self.write_counts(), before)
        self.assertEqual(self.follow_up(source)["payload"]["customer_id"], test_phase2.RAMESH)

    def test_queries_read_fresh_values_after_posting_and_reversals(self):
        def expect(quantity, balance):
            before = self.write_counts()
            self.assertEqual(self.query("How much rice is left?")["quantity"], quantity)
            self.assertEqual(self.query("How much does Ramesh owe?")["balance"], balance)
            self.assertEqual(self.write_counts(), before)

        expect("25.000", "0.00")
        sale = self.post("sale", payment_method="credit", customer_id=test_phase2.RAMESH,
                         items=[test_phase2.line(quantity="0.500")])
        expect("24.500", "30.00")
        purchase = self.post("purchase", items=[test_phase2.line(quantity="0.125", price="40")])
        expect("24.625", "30.00")
        repayment = self.post("repayment", payment_method="cash", customer_id=test_phase2.RAMESH, amount="12.34")
        expect("24.625", "17.66")
        self.reverse(purchase)
        expect("24.500", "17.66")
        self.reverse(repayment)
        expect("24.500", "30.00")
        self.reverse(sale)
        expect("25.000", "0.00")

    def correct(self, draft, field, transcript, expected=200):
        return self.response("POST", f"/drafts/{draft['draft_id']}/correct", expected,
                             {"version": draft["version"], "field": field, "transcript": transcript})

    def choose(self, draft, field, candidate_id, expected=200):
        return self.response("POST", f"/drafts/{draft['draft_id']}/correct", expected,
                             {"version": draft["version"], "field": field, "candidate_id": candidate_id})

    def test_fuzzy_selection_is_versioned_and_preserves_other_sale_fields(self):
        baseline = self.counts()
        draft = self.voice("Sold 2 kg of rcie and 1 kg of sugar to Rames for 180 rupees on credit.")
        initial = draft["payload"]
        self.assertIsNone(initial["items"][0]["product_id"])
        self.assertIsNone(initial["customer_id"])
        self.assertEqual([issue["candidates"][0]["name"] for issue in draft["voice_context"]["issues"]], ["Ramesh", "Rice"])
        self.confirm(draft, expected=409)
        picked = self.choose(draft, "items.0.product_id", test_phase2.RICE)["draft"]
        self.assertEqual(picked["payload"]["items"][0], initial["items"][0] | {
            "product_id": test_phase2.RICE, "unit_price": "60.00",
        })
        self.assertEqual(picked["payload"]["items"][1], initial["items"][1])
        self.assertEqual(picked["payload"]["amount"], "180.00")
        self.assertFalse(picked["can_confirm"])
        self.choose(draft, "customer_id", test_phase2.RAMESH, 409)
        ready = self.choose(picked, "customer_id", test_phase2.RAMESH)["draft"]
        self.assertEqual(ready["payload"], picked["payload"] | {"customer_id": test_phase2.RAMESH})
        self.assertEqual(ready["correction_counts"], {})
        self.assertTrue(ready["can_confirm"])
        self.assertEqual(self.counts(), baseline)
        self.response("POST", f"/drafts/{ready['draft_id']}/cancel")
        self.confirm(ready, expected=409)
        self.assertEqual(self.counts(), baseline)

    def test_suggestions_and_selection_exclude_archived_and_other_shop_records(self):
        with Session(self.db) as session, session.begin():
            seed = session.get(Customer, test_phase2.RAMESH)
            other = Shop(id=uuid4(), name="Other shop")
            session.add(other)
            session.flush()
            hidden_customer = Customer(id=uuid4(), shop_id=other.id, name="Rames", normalized_name="rames")
            hidden_product = Product(id=uuid4(), shop_id=other.id, name="Rcie", normalized_name="rcie",
                                     unit="kg", category="Staples", selling_price=Decimal(60))
            session.add_all([
                hidden_customer, hidden_product,
                Customer(shop_id=seed.shop_id, name="Rames", normalized_name="rames", active=False),
                Product(shop_id=seed.shop_id, name="Rcie", normalized_name="rcie", unit="kg",
                        category="Staples", selling_price=Decimal(60), active=False),
            ])
            outside_customer, outside_product = str(hidden_customer.id), str(hidden_product.id)
        baseline = self.counts()
        draft = self.voice("Sold 2 kg of rcie to Rames for 120 rupees on credit.")
        self.assertEqual({issue["field"]: [x["id"] for x in issue["candidates"]] for issue in draft["voice_context"]["issues"]},
                         {"customer_id": [test_phase2.RAMESH], "items.0.product_id": [test_phase2.RICE]})
        self.assertEqual(self.choose(draft, "customer_id", outside_customer, 409)["error"]["code"], "candidate_unavailable")
        self.assertEqual(self.choose(draft, "items.0.product_id", outside_product, 409)["error"]["code"], "candidate_unavailable")
        self.response("PATCH", f"/customers/{test_phase2.RAMESH}", data={"active": False})
        self.response("PATCH", f"/products/{test_phase2.RICE}", data={"active": False})
        self.choose(draft, "customer_id", test_phase2.RAMESH, 409)
        self.choose(draft, "items.0.product_id", test_phase2.RICE, 409)
        self.assertEqual(self.response("GET", f"/drafts/{draft['draft_id']}"), draft)
        self.assertEqual(self.counts(), baseline)

    def test_fuzzy_correction_keeps_selection_and_manual_fallback_after_two_failures(self):
        draft = self.voice("Sold 2 kg of mystery to Mystery for 120 rupees on credit.")
        baseline = self.counts()
        first = self.correct(draft, "items.0.product_id", "rcie")
        self.assertFalse(first["applied"])
        self.assertEqual(first["draft"]["payload"], draft["payload"])
        self.assertEqual(first["draft"]["correction_counts"], {"items.0.product_id": 1})
        second = self.correct(first["draft"], "items.0.product_id", "ricce")["draft"]
        self.assertEqual(second["correction_counts"], {"items.0.product_id": 2})
        self.correct(second, "items.0.product_id", "rice", 409)
        self.correct(second, "items.00.product_id", "rice", 422)
        picked = self.choose(second, "items.0.product_id", test_phase2.RICE)["draft"]
        self.assertEqual(picked["correction_counts"], second["correction_counts"])
        fixed = self.response("PATCH", f"/drafts/{picked['draft_id']}", data={
            "version": picked["version"], "customer_id": test_phase2.RAMESH,
        })
        self.assertTrue(fixed["can_confirm"])
        self.assertEqual(fixed["payload"]["amount"], "120.00")
        self.assertEqual(self.counts(), baseline)

    def test_contextual_customer_is_never_replaced_by_fuzzy_correction(self):
        source = self.voice()
        self.confirm(source)
        baseline = self.counts()
        self.follow_up(source, "Mera Joshi paid 100 rupees.", 422)
        draft = self.follow_up(source, "He paid 100 rupees in cash.")
        self.assertEqual(draft["payload"]["customer_id"], test_phase2.RAMESH)
        self.assertTrue(draft["can_confirm"])
        corrected = self.correct(draft, "customer_id", "Mera Joshi")
        self.assertFalse(corrected["applied"])
        self.assertEqual(corrected["draft"]["payload"]["customer_id"], test_phase2.RAMESH)
        self.assertEqual(corrected["draft"]["voice_context"]["issues"][0]["candidates"][0]["name"], "Meera Joshi")
        self.assertFalse(corrected["draft"]["can_confirm"])
        self.assertEqual(self.counts(), baseline)

    def follow_up(self, source, transcript=FOLLOW_UP, expected=201):
        return self.response("POST", "/voice/parse", expected,
                             {"transcript": transcript, "source_draft_id": source["draft_id"]})

    def test_contextual_repayment_requires_review_and_posts_once(self):
        source = self.voice()
        self.confirm(source)
        before = self.counts()
        self.assertEqual(self.response("GET", f"/voice/repayment-context/{source['draft_id']}")["customer_name"], "Ramesh")
        draft = self.follow_up(source)
        self.assertEqual((draft["payload"]["customer_id"], draft["payload"]["amount"]), (test_phase2.RAMESH, "100.00"))
        self.assertFalse(draft["can_confirm"])
        self.confirm(draft, expected=409)
        for attempts in (1, 2):
            rejected = self.correct(draft, "payment_method", "cash or UPI")
            self.assertFalse(rejected["applied"])
            self.assertEqual(rejected["draft"]["payload"], draft["payload"])
            draft = rejected["draft"]
            self.assertEqual(draft["correction_counts"]["payment_method"], attempts)
        self.correct(draft, "payment_method", "cash", 409)
        ready = self.response("PATCH", f"/drafts/{draft['draft_id']}", data={
            "version": draft["version"], "payment_method": "cash",
        })
        self.confirm(draft, expected=409)
        self.assertEqual(self.counts(), before)
        self.assertEqual(self.ledger()["balance"], "180.00")
        posted = self.confirm(ready, "follow-up-lost-response")
        self.assertEqual(self.confirm(ready, "follow-up-lost-response"), posted)
        self.confirm(ready, expected=409)
        self.assertEqual(posted["stock_updates"], [])
        self.assertEqual(posted["balance"], "80.00")
        self.assertEqual(self.ledger()["balance"], "80.00")
        self.assertEqual(self.counts(), (before[0] + 1, before[1], before[2], before[3] + 1))
        self.assertEqual(self.product()["stock_qty"], "23.000")
        self.assertEqual(self.product(test_phase2.SUGAR)["stock_qty"], "14.000")

    def test_contextual_repayment_rejects_ineligible_and_unscoped_sources(self):
        source = self.voice()
        self.follow_up(source, expected=404)
        self.response("POST", f"/drafts/{source['draft_id']}/cancel")
        self.follow_up(source, expected=404)
        self.follow_up({"draft_id": str(uuid4())}, expected=404)
        self.response("POST", "/voice/parse", 422, {"transcript": FOLLOW_UP})
        cash = self.voice("Sold 1 kg of rice for 60 rupees in cash.")
        self.confirm(cash)
        self.follow_up(cash, expected=404)
        manual = self.response("POST", "/drafts", 201, {
            "type": "sale", "payment_method": "credit", "customer_id": test_phase2.RAMESH, "items": [test_phase2.line()],
        })
        self.confirm(manual)
        self.follow_up(manual, expected=404)
        source = self.voice()
        sale = self.confirm(source)
        path = f"/api/v1/voice/repayment-context/{source['draft_id']}"
        with TestClient(app) as other:
            self.assertEqual(other.get(path).status_code, 404)
            other.post("/api/v1/drafts", json={"type": "expense"}).raise_for_status()
            self.assertEqual(other.get(path).status_code, 404)
            self.assertEqual(other.post("/api/v1/voice/parse", json={
                "transcript": FOLLOW_UP, "source_draft_id": source["draft_id"],
            }).status_code, 404)
        with Session(self.db) as session:
            count = session.scalar(select(func.count()).select_from(Draft))
        before = self.counts()
        self.follow_up(source, "Meera Joshi paid 100 rupees.", 422)
        self.follow_up(source, "He just paid 100 rupees to Meera Joshi.", 422)
        # Rebind the service's shop only in this test. The cookie and real committed source stay the same.
        with patch("app.services.voice.DEMO_SHOP_ID", uuid4()):
            self.follow_up(source, expected=404)
        self.response("PATCH", f"/customers/{test_phase2.RAMESH}", data={"active": False})
        self.follow_up(source, expected=404)
        self.response("PATCH", f"/customers/{test_phase2.RAMESH}", data={"active": True})
        self.assertEqual(self.counts(), before)
        with Session(self.db) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Draft)), count)
        self.reverse(sale)
        before = self.counts()
        self.follow_up(source, expected=404)
        self.response("GET", path.removeprefix("/api/v1"), 404)
        self.assertEqual(self.counts(), before)

    def test_contextual_repayment_expires_at_thirty_minutes_from_posting(self):
        source = self.voice()
        posted = self.confirm(source)
        path = f"/voice/repayment-context/{source['draft_id']}"
        with Session(self.db) as session:
            when = session.get(Transaction, UUID(posted["transaction_id"])).created_at
        boundary = when + timedelta(minutes=30)
        with patch("app.services.voice.datetime") as clock:
            clock.now.return_value = boundary - timedelta(microseconds=1)
            self.assertEqual(datetime.fromisoformat(self.response("GET", path)["expires_at"]), boundary)
            self.follow_up(source)
            clock.now.return_value = boundary
            self.assertEqual(self.response("GET", path, 409)["error"]["code"], "repayment_context_expired")
            self.assertEqual(self.follow_up(source, expected=409)["error"]["code"], "repayment_context_expired")

    def test_contextual_repayment_cancel_and_concurrent_overpayment(self):
        source = self.voice()
        self.confirm(source)
        before = self.counts()
        cancelled = self.follow_up(source, "He paid 100 rupees in cash.")
        self.response("POST", f"/drafts/{cancelled['draft_id']}/cancel")
        self.confirm(cancelled, expected=409)
        one = self.follow_up(source, "He paid 100 rupees in cash.")
        two = self.follow_up(source, "Usne abhi 100 rupaye UPI se diye.")
        self.assertTrue(one["can_confirm"] and two["can_confirm"])
        self.assertEqual(self.counts(), before)
        outcomes = sorted(self.parallel_confirm((one, "context-one"), (two, "context-two")))
        self.assertEqual([status for status, _ in outcomes], [200, 409])
        self.assertEqual(outcomes[1][1]["error"]["code"], "overpayment")
        self.assertEqual(self.ledger()["balance"], "80.00")
        self.assertEqual(self.counts(), (before[0] + 1, before[1], before[2], before[3] + 1))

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
