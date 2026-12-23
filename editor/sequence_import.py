"""Prepare local videos and stills for the existing source-clip sequence."""
from pathlib import Path
import subprocess

from .image_project import prepare_image
from .imported_media import PHOTO_EXTENSIONS, VIDEO_EXTENSIONS
from .media import probe_media
from .sequence import SourceClip

# The sequence reader already supports these additional FFmpeg containers.
SEQUENCE_VIDEO_EXTENSIONS = VIDEO_EXTENSIONS | {'.avi', '.m4v'}
SEQUENCE_MEDIA_EXTENSIONS = SEQUENCE_VIDEO_EXTENSIONS | PHOTO_EXTENSIONS
IMAGE_CLIP_SECONDS = 5.0

def _patterns(extensions):
    # Include uppercase suffixes for case-sensitive native file dialogs.
    return ' '.join(sorted('*' + ext for item in extensions for ext in (item, item.upper())))

CLIP_FILE_TYPES = (
    ('Videos and images', _patterns(SEQUENCE_MEDIA_EXTENSIONS)),
    ('Videos', _patterns(SEQUENCE_VIDEO_EXTENSIONS)),
    ('Images', _patterns(PHOTO_EXTENSIONS)),
    ('All files', '*.*'),
)

def import_sequence_clips(backend, paths, image_folder):
    """Return valid clips in selection order and filename-specific errors.

    Repeated video paths create distinct clip instances. Still images are
    prepared into persistent local project sources using the existing image
    project path, so saved edits can reopen after the editor is closed.
    """
    clips, errors = [], []
    for path in paths:
        file = Path(path).expanduser()
        try:
            ext = file.suffix.lower()
            if not file.is_file():
                raise ValueError('File is missing or unreadable.')
            source = (prepare_image(backend, file, IMAGE_CLIP_SECONDS, image_folder)
                      if ext in PHOTO_EXTENSIONS else file)
            clips.append(SourceClip.from_media(probe_media(backend.ffprobe, source), still=True if ext in PHOTO_EXTENSIONS else None))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            errors.append(f'{file.name}: unsupported or unreadable media. {exc}')
    return tuple(clips), tuple(errors)
