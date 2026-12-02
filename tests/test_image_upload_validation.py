import io
import json
from pathlib import Path

import pytest
from PIL import Image

import app as app_module
import image_validation


def make_image(image_format="PNG", size=(2, 2), frames=1):
    images = [Image.new("RGB", size, (10 + index, 20, 30)) for index in range(frames)]
    output = io.BytesIO()
    images[0].save(
        output,
        format=image_format,
        save_all=frames > 1,
        append_images=images[1:],
        duration=100,
        loop=0,
    )
    return output.getvalue()


@pytest.fixture()
def upload_client(monkeypatch, tmp_path):
    upload_folder = tmp_path / "uploads"
    quotes_file = tmp_path / "Quotes.json"
    monkeypatch.setattr(app_module, "QUOTES_FILE", str(quotes_file))
    app_module.app.config.update(TESTING=True, UPLOAD_FOLDER=str(upload_folder))
    return app_module.app.test_client(), upload_folder, quotes_file


@pytest.mark.parametrize(
    ("image_format", "extension", "frames"),
    [
        ("PNG", "png", 1),
        ("JPEG", "jpg", 1),
        ("WEBP", "webp", 1),
        ("GIF", "gif", 2),
    ],
)
def test_accepts_supported_images(upload_client, image_format, extension, frames):
    client, upload_folder, quotes_file = upload_client
    response = client.post(
        "/quotesubmit",
        data={
            "fname": "Ada",
            "lname": "Lovelace",
            "email": "ada@example.com",
            "photo": (io.BytesIO(make_image(image_format, frames=frames)), f"quote.{extension}"),
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 302
    entry = json.loads(quotes_file.read_text(encoding="utf-8"))[0]
    stored_name = Path(entry["photo_url"]).name
    assert stored_name != f"quote.{extension}"
    assert len(Path(stored_name).stem) == 32

    stored_path = upload_folder / stored_name
    assert stored_path.is_file()
    with Image.open(stored_path) as stored_image:
        assert stored_image.format == image_format
        assert getattr(stored_image, "n_frames", 1) == frames


@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("quote.png", b"this is not an image"),
        ("quote.bmp", make_image("BMP")),
    ],
)
def test_rejects_invalid_or_unsupported_uploads(upload_client, filename, payload):
    client, upload_folder, quotes_file = upload_client
    response = client.post(
        "/quotesubmit",
        data={"photo": (io.BytesIO(payload), filename)},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert list(upload_folder.iterdir()) == []
    assert not quotes_file.exists()


def test_rejects_content_that_does_not_match_filename(upload_client):
    client, upload_folder, quotes_file = upload_client
    response = client.post(
        "/quotesubmit",
        data={"photo": (io.BytesIO(make_image("JPEG")), "quote.png")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert list(upload_folder.iterdir()) == []
    assert not quotes_file.exists()


def test_rejects_oversized_upload(upload_client):
    client, upload_folder, quotes_file = upload_client
    payload = b"x" * (image_validation.MAX_IMAGE_SIZE + 1)
    response = client.post(
        "/quotesubmit",
        data={"photo": (io.BytesIO(payload), "quote.png")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert list(upload_folder.iterdir()) == []
    assert not quotes_file.exists()


def test_rejects_excessive_pixel_count(upload_client, monkeypatch):
    client, upload_folder, quotes_file = upload_client
    monkeypatch.setattr(image_validation, "MAX_IMAGE_PIXELS", 3)
    response = client.post(
        "/quotesubmit",
        data={"photo": (io.BytesIO(make_image("PNG", size=(2, 2))), "quote.png")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert list(upload_folder.iterdir()) == []
    assert not quotes_file.exists()


def test_rejects_excessive_animation_frames(upload_client, monkeypatch):
    client, upload_folder, quotes_file = upload_client
    monkeypatch.setattr(image_validation, "MAX_IMAGE_FRAMES", 1)
    response = client.post(
        "/quotesubmit",
        data={"photo": (io.BytesIO(make_image("GIF", frames=2)), "quote.gif")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert list(upload_folder.iterdir()) == []
    assert not quotes_file.exists()


def test_quote_submission_without_photo_is_preserved(upload_client):
    client, upload_folder, quotes_file = upload_client
    response = client.post(
        "/quotesubmit",
        data={"fname": "Ada", "lname": "Lovelace", "email": "ada@example.com"},
    )

    assert response.status_code == 302
    entry = json.loads(quotes_file.read_text(encoding="utf-8"))[0]
    assert entry["photo_url"] is None
    assert not upload_folder.exists()


def test_atomic_save_removes_temporary_file_on_failure(tmp_path, monkeypatch):
    def fail_replace(source, target):
        raise OSError("simulated write failure")

    monkeypatch.setattr(image_validation.os, "replace", fail_replace)
    with pytest.raises(OSError):
        image_validation.save_upload_atomically(b"image", str(tmp_path), "random.png")

    assert list(tmp_path.iterdir()) == []
