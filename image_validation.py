from io import BytesIO
import os
import tempfile
import warnings

from PIL import Image, UnidentifiedImageError

MAX_IMAGE_SIZE = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
MAX_IMAGE_FRAMES = 100

_FORMAT_EXTENSIONS = {
    "PNG": {"png"},
    "JPEG": {"jpg", "jpeg"},
    "WEBP": {"webp"},
    "GIF": {"gif"},
}
_SUPPORTED_EXTENSIONS = set().union(*_FORMAT_EXTENSIONS.values())


class ImageValidationError(ValueError):
    pass


def validate_image_data(data: bytes, filename: str) -> str:
    if not data:
        raise ImageValidationError("The uploaded image is empty.")
    if len(data) > MAX_IMAGE_SIZE:
        raise ImageValidationError("The uploaded image exceeds the 8 MiB size limit.")

    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in _SUPPORTED_EXTENSIONS:
        raise ImageValidationError("Unsupported image file type.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                image_format = image.format
                if image_format not in _FORMAT_EXTENSIONS:
                    raise ImageValidationError("Unsupported image format.")
                if extension not in _FORMAT_EXTENSIONS[image_format]:
                    raise ImageValidationError("Image content does not match its filename extension.")

                frame_count = getattr(image, "n_frames", 1)
                if frame_count > MAX_IMAGE_FRAMES:
                    raise ImageValidationError("The uploaded image contains too many frames.")

                total_pixels = 0
                for frame_index in range(frame_count):
                    image.seek(frame_index)
                    width, height = image.size
                    frame_pixels = width * height
                    if width <= 0 or height <= 0 or total_pixels + frame_pixels > MAX_IMAGE_PIXELS:
                        raise ImageValidationError("The uploaded image exceeds the pixel processing limit.")
                    total_pixels += frame_pixels

                image.seek(0)
                image.verify()

            with Image.open(BytesIO(data)) as image:
                for frame_index in range(getattr(image, "n_frames", 1)):
                    image.seek(frame_index)
                    image.load()
    except ImageValidationError:
        raise
    except (
        EOFError,
        OSError,
        SyntaxError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        UnidentifiedImageError,
    ) as exc:
        raise ImageValidationError("The uploaded file is not a valid supported image.") from exc

    return extension


def save_upload_atomically(data: bytes, upload_folder: str, filename: str) -> str:
    os.makedirs(upload_folder, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(prefix=".upload-", dir=upload_folder)
    final_path = os.path.join(upload_folder, filename)

    try:
        with os.fdopen(file_descriptor, "wb") as temporary_file:
            temporary_file.write(data)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())

        os.replace(temporary_path, final_path)
        temporary_path = ""
        return final_path
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)
