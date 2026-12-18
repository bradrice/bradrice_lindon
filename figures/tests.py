import datetime
import shutil
import tempfile
from decimal import Decimal

from django.test import TestCase
from django.test import override_settings
from wagtail.images import get_image_model
from wagtail.images.tests.utils import get_test_image_file
from wagtail.models import Page
from wagtail.models import Site

from figures.models import FigureDetail
from figures.models import FigureIndex
from figures.models import MyPageGalleryImage
from figures.models import Show
from figures.models import ShowPage


_MEDIA_ROOT = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=_MEDIA_ROOT)
class FigureDetailRenderTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA_ROOT, ignore_errors=True)

    @classmethod
    def setUpTestData(cls):
        root = Page.get_first_root_node()
        cls.index = root.add_child(
            instance=FigureIndex(title="Artwork", slug="artwork")
        )
        Site.objects.update_or_create(
            is_default_site=True,
            defaults={"hostname": "localhost", "root_page": cls.index},
        )
        cls.image = get_image_model().objects.create(
            title="Test image", file=get_test_image_file()
        )

    def _figure(self, **fields):
        fields.setdefault("title", "Blue Heron")
        fields.setdefault("slug", "blue-heron")
        fields.setdefault("image", self.image)
        figure = self.index.add_child(instance=FigureDetail(**fields))
        figure.save_revision().publish()
        return figure

    def _get(self, figure):
        response = self.client.get(figure.url)
        self.assertEqual(response.status_code, 200)
        return response

    def test_renders_title_and_back_link(self):
        response = self._get(self._figure())
        self.assertContains(response, "<h1>Blue Heron</h1>", html=True)
        self.assertContains(response, f'href="{self.index.url}"')
        self.assertTemplateUsed(response, "figures/figure_detail.html")

    def test_blank_subtitle_renders_no_empty_heading(self):
        response = self._get(self._figure(subtitle=""))
        self.assertNotContains(response, "<h2></h2>")

    def test_subtitle_renders_as_heading(self):
        response = self._get(self._figure(subtitle="Oil on panel"))
        self.assertContains(response, "<h2>Oil on panel</h2>", html=True)

    def test_social_meta_uses_absolute_urls(self):
        figure = self._figure()
        response = self._get(figure)
        self.assertEqual(
            response.context["weburl"], f"http://testserver{figure.url}"
        )
        image_url = response.context["image_url"]
        self.assertTrue(image_url.startswith("http://testserver/"))
        self.assertContains(response, f'content="{image_url}"', count=2)

    def test_for_sale_shows_price_and_posts_only_product_id(self):
        figure = self._figure(for_sale=True, price=Decimal("1250.00"))
        response = self._get(figure)
        self.assertContains(response, "Price: $1,250.00")
        self.assertContains(
            response,
            f'<input type="hidden" name="product_id" value="{figure.pk}"/>',
        )
        # The price must come from the database, never a client-editable input.
        self.assertNotContains(response, 'name="price"')
        self.assertNotContains(response, "not for sale")

    def test_sold_shows_badge_and_no_purchase_or_not_for_sale(self):
        response = self._get(self._figure(for_sale=True, sold=True))
        self.assertContains(response, "badge bg-danger")
        self.assertNotContains(response, "Purchase")
        self.assertNotContains(response, "not for sale")

    def test_not_for_sale(self):
        response = self._get(self._figure())
        self.assertContains(response, "This piece is not for sale.")
        self.assertNotContains(response, "Purchase")
        self.assertNotContains(response, "badge bg-danger")

    def test_dimensions_in_inches_and_cm(self):
        response = self._get(self._figure(width=10, height=20))
        self.assertContains(
            response,
            "Dimensions: 10.00&quot; (25.40 cm) width x "
            "20.00&quot; (50.80 cm) height",
        )

    def test_dimensions_hidden_unless_both_set(self):
        response = self._get(self._figure(width=10))
        self.assertNotContains(response, "Dimensions:")

    def test_date_painted_shows_month_and_year_only(self):
        response = self._get(
            self._figure(date_painted=datetime.date(2024, 3, 17))
        )
        self.assertContains(response, "Painted: March 2024")
        self.assertNotContains(response, "March 17")

    def test_date_painted_hidden_when_blank(self):
        response = self._get(self._figure())
        self.assertNotContains(response, "Painted:")

    def test_gallery_images_render_additional_views(self):
        figure = self._figure()
        MyPageGalleryImage.objects.create(page=figure, image=self.image)
        response = self._get(figure)
        self.assertContains(response, "Additional views")
        self.assertEqual(len(response.context["gallery_images"]), 1)

    def test_no_gallery_heading_without_gallery_images(self):
        response = self._get(self._figure())
        self.assertNotContains(response, "Additional views")

    def test_template_comments_do_not_leak(self):
        response = self._get(self._figure())
        self.assertNotContains(response, "{#")
        self.assertNotContains(response, "{% comment")


class GalleryAtRootTests(TestCase):
    """The site is rooted at Home; "/" shows the gallery in Home's place."""

    @classmethod
    def setUpTestData(cls):
        root = Page.get_first_root_node()
        cls.home = root.add_child(instance=Page(title="Home", slug="site-home"))
        cls.index = cls.home.add_child(
            instance=FigureIndex(title="Artwork", slug="artwork")
        )
        cls.about = cls.home.add_child(
            instance=Page(title="About Me", slug="about-me")
        )
        Site.objects.update_or_create(
            is_default_site=True,
            defaults={"hostname": "localhost", "root_page": cls.home},
        )

    def test_root_serves_the_gallery(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "figures/figure_index.html")
        self.assertEqual(response.context["page"].specific, self.index)

    def test_pages_beside_the_gallery_keep_their_urls(self):
        self.assertEqual(self.about.url, "/about-me/")
        self.assertEqual(self.index.url, "/artwork/")

    def test_falls_back_to_home_without_a_live_gallery(self):
        self.index.unpublish()
        response = self.client.get("/")
        self.assertEqual(response.context["page"].specific, self.home)


@override_settings(MEDIA_ROOT=_MEDIA_ROOT)
class ShowPageTests(TestCase):
    """A show lists every artist's pieces; Artwork lists only Brad's."""

    @classmethod
    def setUpTestData(cls):
        root = Page.get_first_root_node()
        cls.home = root.add_child(instance=Page(title="Home", slug="site-home"))
        cls.index = cls.home.add_child(
            instance=FigureIndex(title="Artwork", slug="artwork")
        )
        Site.objects.update_or_create(
            is_default_site=True,
            defaults={"hostname": "localhost", "root_page": cls.home},
        )
        cls.image = get_image_model().objects.create(
            title="Test image", file=get_test_image_file()
        )
        cls.plant_life = Show.objects.create(name="Plant Life")
        cls.show_page = cls.home.add_child(
            instance=ShowPage(title="Plant Life", slug="plant-life",
                              show=cls.plant_life)
        )
        cls.mine = cls._figure("Fern", artist="", shows=[cls.plant_life])
        cls.dianas = cls._figure("Ivy", artist="Diana", shows=[cls.plant_life],
                                 for_sale=True, price=Decimal("250.00"))
        cls.unrelated = cls._figure("Heron", artist="", shows=[])

    @classmethod
    def _figure(cls, title, artist, shows, **fields):
        figure = cls.index.add_child(instance=FigureDetail(
            title=title, slug=title.lower(), image=cls.image, artist=artist,
            **fields,
        ))
        figure.shows.set(shows)
        figure.save_revision().publish()
        return FigureDetail.objects.get(pk=figure.pk)

    def _titles(self, response):
        return {f.title for f in response.context["figures"]}

    def test_show_page_lists_every_artist_in_the_show(self):
        response = self.client.get(self.show_page.url)
        self.assertEqual(self._titles(response), {"Fern", "Ivy"})
        self.assertContains(response, "Diana")
        self.assertContains(response, "$250.00")

    def test_artwork_gallery_leaves_out_guest_artists(self):
        response = self.client.get(self.index.url)
        self.assertEqual(self._titles(response), {"Fern", "Heron"})

    def test_guest_piece_credits_artist_and_returns_to_show(self):
        response = self.client.get(self.dianas.url)
        self.assertContains(response, "By Diana")
        self.assertContains(response, 'name="product_id"')
        self.assertContains(
            response,
            f'<a href="{self.show_page.url}" class="btn btn-secondary">'
            "Back to Gallery</a>",
            html=True,
        )

    def test_own_piece_in_show_links_show_and_returns_to_artwork(self):
        response = self.client.get(self.mine.url)
        self.assertContains(response, f'href="{self.show_page.url}"')
        self.assertNotContains(response, "By ")
        self.assertContains(
            response,
            f'<a href="{self.index.url}" class="btn btn-secondary">'
            "Back to Gallery</a>",
            html=True,
        )


class CatalogIdFieldTests(TestCase):
    def test_sits_right_below_subtitle_in_the_editor(self):
        names = [getattr(p, "field_name", None) for p in FigureDetail.content_panels]
        self.assertEqual(names[names.index("subtitle") + 1], "catalog_id")

    def test_is_optional(self):
        self.assertTrue(FigureDetail._meta.get_field("catalog_id").blank)
