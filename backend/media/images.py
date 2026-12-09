"""Get an image or sticker ready for the vision model.

WhatsApp images are JPEG; stickers are WebP (static or animated). The vision model gets
small, plain JPEG pictures, which also keeps requests cheap. Everything is checked first:
size, real image format, and pixel count.
"""

import base64
import io

from PIL import Image, ImageSequence, UnidentifiedImageError

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}
MAX_PIXELS = 25_000_000
MAX_SIDE = 1024
MAX_FRAMES = 3  # an animated sticker is shown as up to three frames


class MediaError(Exception):
    """The picture or audio cannot be used. The message is safe to log."""


def prepare_images(
    data: bytes,
    max_bytes: int,
    max_side: int = MAX_SIDE,
    max_frames: int = MAX_FRAMES,
) -> tuple[list[str], bool]:
    """Returns (data URLs of JPEG pictures, was_animated). Raises MediaError."""
    if not data:
        raise MediaError("empty image")
    if len(data) > max_bytes:
        raise MediaError("image is too large")
    try:
        image = Image.open(io.BytesIO(data))  # frames are decoded one by one, below
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as err:
        raise MediaError("not a readable image") from err
    if image.format not in ALLOWED_FORMATS:
        raise MediaError(f"unsupported image type ({image.format})")
    if image.width * image.height > MAX_PIXELS:
        raise MediaError("image has too many pixels")

    animated = bool(getattr(image, "is_animated", False)) and image.n_frames > 1
    if animated:
        wanted = sorted(
            {
                round(i * (image.n_frames - 1) / (max_frames - 1))
                for i in range(max_frames)
            }
        )
        frames = [
            frame.copy()
            for index, frame in enumerate(ImageSequence.Iterator(image))
            if index in wanted
        ]
    else:
        frames = [image]

    urls = []
    for frame in frames:
        try:
            rgba = frame.convert("RGBA")
        except (OSError, ValueError) as err:
            raise MediaError("could not read the image frames") from err
        background = Image.new(
            "RGB", rgba.size, "white"
        )  # transparent stickers become white
        background.paste(rgba, mask=rgba.split()[3])
        background.thumbnail((max_side, max_side))
        buffer = io.BytesIO()
        background.save(buffer, format="JPEG", quality=85)
        urls.append(
            "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
        )
    return urls, animated