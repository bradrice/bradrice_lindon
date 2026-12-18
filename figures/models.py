import os

from django import forms
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.db import models
from dotenv import load_dotenv
from modelcluster.fields import ParentalKey, ParentalManyToManyField
from wagtail import blocks
from wagtail.admin.panels import FieldPanel, InlinePanel
from wagtail.fields import RichTextField
from wagtail.images import get_image_model
from wagtail.images.blocks import ImageChooserBlock
from wagtail.images.models import Image
from wagtail.models import Orderable, Page
from wagtail.snippets.models import register_snippet

load_dotenv() # Load environment variables from .env


class FigureIndex(Page):
  # Al list of all the iconic figures in the database
    subpage_types = ['figures.FigureDetail']
    subtitle = models.CharField(max_length=255, blank=True)
    body = RichTextField(blank=True)

    content_panels = Page.content_panels + [
        FieldPanel("subtitle"),
        FieldPanel("body"),
    ]

    # def post(self, request):
    #     if request.method == "POST":
    #         print("POST request received")
    #         media_type = request.POST.get("media_type")
    #         print (media_type)
    #         pass

    def get_context(self, request):
        context = super().get_context(request)
        if request.method == "GET" and 'media_type' in request.GET:
            current_media_type = request.GET.get('media_type')
            saved_choice = current_media_type
            request.session['selected_media'] = current_media_type
            request.session.save()
        else:
            saved_choice = request.session.get('selected_media', 'All')

        if request.method == "GET" and 'series_choice' in request.GET:
            current_series_type = request.GET.get('series_choice')
            series_choice = current_series_type
            request.session['series_choice'] = current_series_type
            request.session.save()
        else:
            series_choice = request.session.get('series_choice', 'All')

        # Applied here, on the base queryset, so it holds for every view of the
        # gallery -- the media and series filters below both narrow this, and
        # the paginator counts it, so a hidden piece cannot reappear through a
        # filter combination or shift the page numbering.
        #
        # artist="" keeps the gallery to Brad's own work: a guest artist's
        # piece is shown only on the ShowPage it belongs to, without relying
        # on the editor remembering to tick hide_from_index as well.
        all_figures = (FigureDetail.objects.live()
                       .descendant_of(self)
                       .filter(hide_from_index=False, artist=""))
        all_figures = all_figures.order_by('weight', '-first_published_at')
        # media_array = all_figures.values_list('media_type', flat=True).distinct().order_by('media_type')
        media_array = MediaSnippet.objects.all().distinct().order_by('name')
        context['media_array'] = media_array
        series_array = SeriesName.objects.all().distinct().order_by('text')
        print("Series Array", series_array)
        context['series_array'] = series_array
        if saved_choice and saved_choice != 'All':
            print("Filtering by media:", saved_choice)
            figures = all_figures.filter(media_type__name=saved_choice)
            print(figures)
        else:
            print("No media filter applied")
            figures = all_figures

        if series_choice and series_choice != 'All':
            # Single query across the series relation (was a per-figure loop
            # that ran one query per figure — untenable at hundreds of images).
            figures = figures.filter(
                series_type__snippet__text=series_choice
            ).distinct()

        # paginate based on current_media_type
        paginator = Paginator(figures, 9)
        page = request.GET.get('page')
        try:
            # If the page exists and the ?page=x is an int
            figures = paginator.page(page)
        except PageNotAnInteger:
            # If the ?page=x is not an int; show the first page
            figures = paginator.page(1)
        except EmptyPage:
            # If the ?page=x is out of range (too high most likely)
            # Then return the last page
            figures = paginator.page(paginator.num_pages)
        context['saved_choice'] = saved_choice
        context['figures'] = figures
        return context


class FigureDetail(Page):
    parent_page_types = ['FigureIndex']
    subtitle = models.CharField(max_length=255, blank=True)
    # The piece's identifier in the image catalog (D-20, B-38), when known.
    # Kept apart from the title so a piece can get its real name without
    # losing the link back to its catalog record.
    catalog_id = models.CharField(
        "Catalog ID",
        max_length=32,
        blank=True,
        help_text="The piece's ID in the image catalog, e.g. D-20. "
                  "Leave blank if it has none.",
    )
    weight = models.IntegerField(
        default=100000,
        help_text="Sort priority — lower floats to the front. Leave at the "
                  "default and the image sorts with the newest; set a low "
                  "number (e.g. 10, 20, 30) to pin it toward the top.",
    )
    body = RichTextField(blank=True)
    price = models.DecimalField(blank=True, default="0.00", max_digits=10, decimal_places=2)
    width = models.FloatField(blank=True, help_text="Width in inches", null=True)
    height = models.FloatField(blank=True,  help_text="Height in inches", null=True)
    # Stored as a full date -- the day is kept even though the page shows only
    # month and year, so the precision is there if it is ever wanted and the
    # series sorts chronologically. Optional: older pieces may have no known
    # date, and blank hides the line rather than showing a placeholder.
    date_painted = models.DateField(
        null=True,
        blank=True,
        help_text="When the piece was painted. Only the month and year are "
                  "shown on the page. Leave blank if unknown.",
    )
    for_sale = models.BooleanField(default=False)
    sold = models.BooleanField(default=False)
    # Keeps a piece out of the gallery listing without unpublishing it, so a
    # direct link still works -- useful for print editions and anything else
    # that should not be browsed alongside the originals. The page stays live,
    # so it can still appear in site search and the sitemap; unpublish instead
    # if it needs to be genuinely non-public.
    hide_from_index = models.BooleanField(
        default=False,
        help_text="Keep this piece off the Artwork gallery. It stays "
                  "published and reachable by direct link.",
    )
    # Blank means the piece is Brad's. Anything else marks it as another
    # artist's work, shown in a show but never in the Artwork gallery.
    artist = models.CharField(
        max_length=255,
        blank=True,
        help_text="Leave blank for your own work. Pieces by another artist "
                  "never appear in the Artwork gallery, only on the show "
                  "pages they are in.",
    )
    # Many-to-many so a piece can carry over from one show to the next.
    shows = ParentalManyToManyField(
        'Show',
        blank=True,
        related_name='figures',
        help_text="The shows this piece is in. Each show's page lists it.",
    )
    # A figure with no image renders an empty page -- the srcset tag and the
    # social-share rendition both no-op -- so the admin requires one. null
    # stays True because SET_NULL needs it, and because pages created before
    # this must remain loadable; blank=False is what the editor enforces.
    image = models.ForeignKey(
        get_image_model(),
        null=True,
        blank=False,
        on_delete=models.SET_NULL,
        related_name='+'
    )

    content_panels = Page.content_panels + [
        FieldPanel('subtitle'),
        FieldPanel('catalog_id'),
        FieldPanel('weight'),
        FieldPanel('body'),
        FieldPanel('image'),
        FieldPanel('price'),
        FieldPanel('width'),
        FieldPanel('height'),
        FieldPanel('date_painted'),
        FieldPanel('for_sale'),
        FieldPanel('sold'),
        FieldPanel('hide_from_index'),
        FieldPanel('artist'),
        FieldPanel('shows', widget=forms.CheckboxSelectMultiple),
        InlinePanel('gallery_images', label='Gallery Images'),
        FieldPanel('media_type'),
        InlinePanel('series_type', label='Series Types'),

    ]
    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        context['gallery_images'] = self.gallery_images.all()
        image_url = Image.get_rendition(self.image, 'fill-1200x630').url if self.image else None
        context['image_url'] = domain_url = request.build_absolute_uri(image_url) if image_url else None
        context['weburl'] = request.build_absolute_uri(request.path)
        context['show_pages'] = ShowPage.objects.live().filter(
            show__in=self.shows.all()
        ).order_by('title')
        return context

    @property
    def gallery_url(self):
        """Where "Back to Gallery" goes.

        A guest artist's piece is not in the Artwork gallery, so sending
        visitors there would strand them; they go back to the show instead.
        """
        if self.artist:
            show_page = ShowPage.objects.live().filter(
                show__in=self.shows.all()
            ).order_by('title').first()
            if show_page:
                return show_page.url
        return self.get_parent().url

    class Meta:
        # Lower 'weight' first (pinned images); everything else ties at the
        # default weight and falls back to newest-first.
        ordering = ['weight', '-first_published_at']

    def __str__(self):
        return self.title

    media_type = models.ForeignKey(
          'MediaSnippet',
          null=True,
          blank=True,
          on_delete=models.SET_NULL,
          related_name='+'
      )

class MyPageGalleryImage(models.Model):
    page = ParentalKey(FigureDetail, on_delete=models.CASCADE, related_name='gallery_images')
    image = models.ForeignKey(
        get_image_model(), on_delete=models.CASCADE, related_name='+'
    )
    caption = models.CharField(blank=True, max_length=250)

    panels = [
        FieldPanel('image'),
        FieldPanel('caption'),
    ]

@register_snippet
class SeriesName(models.Model):
    text = models.CharField(max_length=255)

    panels = [
        FieldPanel("text"),
    ]

    def __str__(self):
        return self.text

    class Meta:
        verbose_name = "Series Name"
        verbose_name_plural = "Series Names"

class MyPageSnippetOrderable(Orderable):
    page = ParentalKey(
        'FigureDetail',  # Replace 'MyPage' with the name of your main page/model
        on_delete=models.CASCADE,
        related_name='series_type' # This related_name is crucial for InlinePanel
    )
    snippet = models.ForeignKey(
        'SeriesName',
        on_delete=models.CASCADE,
        related_name='+' # Use '+' to avoid reverse accessor clashes
    )

    panels = [
        FieldPanel('snippet'), # Use SnippetChooserPanel for selecting snippets
    ]

@register_snippet
class MediaSnippet(models.Model):
    name = models.CharField(max_length=255, null=True, blank=True)

    panels = [
        FieldPanel('name'),
    ]

    def __str__(self):
        return self.name if self.name else "Unnamed Media"

    class Meta:
        verbose_name = "Media Snippet"
        verbose_name_plural = "Media Snippets"


@register_snippet
class Show(models.Model):
    """An exhibition that pieces are grouped into, e.g. "Plant Life"."""
    name = models.CharField(max_length=255, unique=True)

    panels = [
        FieldPanel("name"),
    ]

    def __str__(self):
        return self.name

    class Meta:
        ordering = ["name"]


class ShowPage(Page):
    """Lists every live piece in one show, by any artist, for purchase.

    Unlike the Artwork gallery this includes guest artists' pieces and
    pieces hidden from the gallery: being tagged with the show is an
    explicit request to appear here.
    """
    subpage_types = []
    subtitle = models.CharField(max_length=255, blank=True)
    body = RichTextField(blank=True)
    show = models.ForeignKey(
        Show,
        null=True,
        blank=False,
        on_delete=models.SET_NULL,
        related_name='+',
        help_text="The pieces tagged with this show are listed on the page.",
    )

    content_panels = Page.content_panels + [
        FieldPanel("subtitle"),
        FieldPanel("show"),
        FieldPanel("body"),
    ]

    class Meta:
        verbose_name = "Show page"

    def get_context(self, request, *args, **kwargs):
        context = super().get_context(request, *args, **kwargs)
        if self.show_id:
            figures = (FigureDetail.objects.live()
                       .filter(shows=self.show_id)
                       .order_by('weight', '-first_published_at'))
        else:
            figures = FigureDetail.objects.none()
        context['figures'] = figures
        return context
