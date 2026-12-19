from django.core.exceptions import BadRequest
from django.core.files.uploadhandler import FileUploadHandler


class RejectUploads(FileUploadHandler):
    """Reject file parts before Django can create a temporary file."""

    def new_file(self, *args, **kwargs):
        raise BadRequest("File uploads are disabled.")
