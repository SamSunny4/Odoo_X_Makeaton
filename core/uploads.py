import re

from django.core.exceptions import BadRequest
from django.core.files.uploadhandler import MemoryFileUploadHandler


class RejectUploads(MemoryFileUploadHandler):
    """Allow one bounded in-memory upload on each approved form."""

    def new_file(self, *args, **kwargs):
        path = self.request.path_info
        field = kwargs.get("field_name") or (args[0] if args else None)
        registration = path == "/register/" and field == "photo" and not self.request.user.is_authenticated
        proof = (re.fullmatch(r"/academy/files/[0-9]+/", path) and field == "proof"
                 and self.request.user.is_authenticated)
        if (not (registration or proof) or not self.activated or getattr(self, "accepted", False)):
            raise BadRequest("File uploads are disabled.")
        self.accepted = True
        super().new_file(*args, **kwargs)

    def receive_data_chunk(self, raw_data, start):
        if start + len(raw_data) > 2_000_000:
            raise BadRequest("File too large.")
        return super().receive_data_chunk(raw_data, start)
