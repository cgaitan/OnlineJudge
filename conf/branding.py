"""
Branding uploads (task 0012): the super admin uploads the logo for the light theme, the logo for
the dark theme and the favicon. They are stored in DATA_DIR/public/branding, which nginx serves
under /public (the same place as avatars), and the path is kept in the system options.

Only raster images are accepted: PNG, JPEG and WebP, up to 512 KB. The first bytes must be the
signature of the format, because the extension alone is not trusted. SVG is refused on purpose:
an SVG can carry script, and it would run on the platform's own origin.
"""
import os

from django.conf import settings

from options.options import SysOptions
from utils.shortcuts import rand_str

MAX_BYTES = 512 * 1024
HEAD_BYTES = 16

# kind sent by the client -> system option that holds the public path
KINDS = {
    "logo_light": "brand_logo_light",
    "logo_dark": "brand_logo_dark",
    "favicon": "brand_favicon",
}

SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".webp": (b"RIFF",),
}


class BrandingError(Exception):
    pass


def check_image(name, size, head):
    """Return the extension of an accepted image; raise BrandingError with the reason otherwise."""
    ext = os.path.splitext(name or "")[1].lower()
    if ext not in SIGNATURES:
        raise BrandingError("Unsupported file format: use PNG, JPG or WebP")
    if size > MAX_BYTES:
        raise BrandingError("The image is too large (maximum 512 KB)")
    if not any(head.startswith(sig) for sig in SIGNATURES[ext]):
        raise BrandingError("The file content does not match its extension")
    if ext == ".webp" and head[8:12] != b"WEBP":
        raise BrandingError("The file content does not match its extension")
    return ext


def read_head(uploaded):
    head = uploaded.read(HEAD_BYTES)
    uploaded.seek(0)
    return head


def remove_file(public_path):
    """Delete the file behind a path stored in the options, only if it is one of ours."""
    prefix = settings.BRANDING_URI_PREFIX + "/"
    if not public_path or not public_path.startswith(prefix):
        return
    full = os.path.join(settings.BRANDING_UPLOAD_DIR, os.path.basename(public_path))
    if os.path.isfile(full):
        os.remove(full)


def save_image(kind, uploaded):
    """Store the image for ``kind`` and point the option at it. Returns the public path."""
    option = KINDS[kind]
    ext = check_image(uploaded.name, uploaded.size, read_head(uploaded))
    os.makedirs(settings.BRANDING_UPLOAD_DIR, exist_ok=True)
    name = rand_str(12) + ext  # the client's file name is never used on disk
    with open(os.path.join(settings.BRANDING_UPLOAD_DIR, name), "wb") as f:
        for chunk in uploaded:
            f.write(chunk)
    previous = getattr(SysOptions, option)
    path = f"{settings.BRANDING_URI_PREFIX}/{name}"
    setattr(SysOptions, option, path)
    remove_file(previous)
    return path


def reset_image(kind):
    option = KINDS[kind]
    remove_file(getattr(SysOptions, option))
    setattr(SysOptions, option, "")
