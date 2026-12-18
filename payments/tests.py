import shutil
import tempfile
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.test import override_settings
from wagtail.images import get_image_model
from wagtail.images.tests.utils import get_test_image_file
from wagtail.models import Page

from figures.models import FigureDetail
from figures.models import FigureIndex


CHECKOUT_URL = "/payments/create-checkout-session/"


@mock.patch("payments.views.stripe.checkout.Session.create")
class CreateCheckoutSessionInvalidProductTests(TestCase):
    """Bad artwork ids must 404 without reaching Stripe.

    A 5xx here makes Django email the admins, and scanners post junk to this
    endpoint routinely.
    """

    def _post(self, **data):
        with self.assertLogs("payments.views", level="WARNING"):
            return self.client.post(CHECKOUT_URL, data)

    def test_injection_probe_id_is_404(self, create):
        response = self._post(product_id="46'tMPdSa<'\">)PprpRI")
        self.assertEqual(response.status_code, 404)
        create.assert_not_called()

    def test_unknown_numeric_id_is_404(self, create):
        response = self._post(product_id="999999")
        self.assertEqual(response.status_code, 404)
        create.assert_not_called()

    def test_missing_id_is_404(self, create):
        response = self._post()
        self.assertEqual(response.status_code, 404)
        create.assert_not_called()


_MEDIA_ROOT = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=_MEDIA_ROOT)
@mock.patch("payments.views.stripe.checkout.Session.create")
class CreateCheckoutSessionArtistTests(TestCase):
    """A guest artist's sale must say whose piece it was in Stripe."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA_ROOT, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        image = get_image_model().objects.create(
            title="Test image", file=get_test_image_file()
        )
        index = Page.get_first_root_node().add_child(
            instance=FigureIndex(title="Artwork", slug="artwork")
        )
        cls.piece = index.add_child(instance=FigureDetail(
            title="Ivy", slug="ivy", artist="Diana", for_sale=True, image=image,
            price=Decimal("250.00"),
        ))

    def test_artist_is_in_product_name_and_metadata(self, create):
        create.return_value = mock.Mock(url="https://checkout.example/x")
        response = self.client.post(CHECKOUT_URL, {"product_id": self.piece.pk})
        self.assertEqual(response.status_code, 302)
        kwargs = create.call_args.kwargs
        line = kwargs["line_items"][0]["price_data"]
        self.assertEqual(line["product_data"]["name"], "Ivy by Diana")
        self.assertEqual(line["unit_amount"], 25000)
        self.assertEqual(kwargs["metadata"]["artist"], "Diana")
        self.assertEqual(kwargs["payment_intent_data"]["metadata"]["artist"], "Diana")
