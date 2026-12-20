"""One private, normalized enrolment photograph per learner."""
from io import BytesIO

from django.core.exceptions import ValidationError
from django.db import transaction
from PIL import Image, ImageOps

from core.models import Learner
from .models import EnrolmentFile


def prepare_photo(upload):
    if not upload or upload.size > 2_000_000:
        raise ValidationError("Choose a JPEG or PNG up to 2 MB.")
    try:
        with Image.open(upload, formats=("JPEG", "PNG")) as source:
            if source.width * source.height > 20_000_000 or getattr(source, "is_animated", False):
                raise ValidationError("Use a single photo up to 20 megapixels.")
            image = ImageOps.exif_transpose(source)
            if image.width < 140 or image.height < 180:
                raise ValidationError("Choose a photo at least 140 × 180 pixels.")
            portrait = ImageOps.fit(image, (280, 360), method=Image.Resampling.LANCZOS)
            # Start with a clean canvas so camera location and other metadata never persist.
            canvas = Image.new("RGB", portrait.size, "white")
            rgba = portrait.convert("RGBA")
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            output = BytesIO()
            canvas.save(output, "JPEG", quality=88, optimize=True)
            return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValidationError("Choose a readable JPEG or PNG photo.") from exc


@transaction.atomic
def save_photo(learner, data):
    locked = Learner.objects.select_for_update().get(pk=learner.pk)
    has_active_other = (
        locked.course_exit == Learner.Exit.COMPLETED
        and locked.enrolments.filter(is_primary=False, course_exit="").exists()
    )
    if locked.course_exit and not has_active_other:
        raise ValidationError("This course has ended. No photo can be saved.")
    EnrolmentFile.objects.update_or_create(
        learner=locked, kind=EnrolmentFile.Kind.PHOTO,
        defaults={"content": data, "mime": "image/jpeg"},
    )


@transaction.atomic
def end_course(learner_id, reason, *, keep_photo=False):
    learner = Learner.objects.select_for_update().get(pk=learner_id)
    if not learner.course_exit or reason == Learner.Exit.WITHDRAWN:
        learner.course_exit = reason
        learner.save(update_fields=["course_exit"])
    if not keep_photo:
        EnrolmentFile.objects.filter(learner=learner, kind=EnrolmentFile.Kind.PHOTO).delete()
